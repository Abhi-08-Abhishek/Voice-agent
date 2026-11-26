from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationDomainError
from app.db.base import utcnow
from app.db.models.agent import Agent, AgentVersion
from app.db.models.call import CallSession
from app.db.models.crm import Campaign
from app.repositories.agent_repo import AgentRepository
from app.repositories.identity_repo import IdentityRepository
from app.repositories.provider_repo import ProviderRepository
from app.schemas.agent import AgentCreate, AgentUpdate, AgentVersionConfig
from app.services.auth_service import slugify


class AgentService:
    """Manages database-driven voice agents and immutable configuration versions."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = AgentRepository(session)
        self._provider_repo = ProviderRepository(session)
        self._identity_repo = IdentityRepository(session)

    async def _validate_provider_refs(
        self, organization_id: uuid.UUID, config: AgentVersionConfig
    ) -> None:
        """Ensure any referenced provider IDs belong to the caller's organization and match capabilities."""
        checks = [
            (config.stt_provider_id, "stt"),
            (config.tts_provider_id, "tts"),
            (config.llm_provider_id, "llm"),
        ]
        supported_capabilities = {
            "stt": {"stt", "sarvam", "deepgram", "groq", "cartesia", "openai"},
            "tts": {"tts", "cartesia", "sarvam", "elevenlabs", "groq", "google", "openai"},
            "llm": {"llm", "realtime", "openai", "groq", "google", "sarvam"},
        }
        for provider_id, expected_category in checks:
            if provider_id is None:
                continue
            provider = await self._provider_repo.get_provider(organization_id, provider_id)
            if not provider:
                raise ValidationDomainError(
                    f"Referenced {expected_category} provider configuration was not found"
                )
            is_valid = (
                provider.category == expected_category
                or provider.provider_key in supported_capabilities.get(expected_category, set())
                or (expected_category == "llm" and provider.category == "realtime")
            )
            if not is_valid:
                raise ValidationDomainError(
                    f"Provider '{provider.name}' ({provider.provider_key}) does not support '{expected_category}'"
                )

    def _build_version(
        self,
        *,
        agent_id: uuid.UUID,
        organization_id: uuid.UUID,
        version_number: int,
        config: AgentVersionConfig,
    ) -> AgentVersion:
        return AgentVersion(
            agent_id=agent_id,
            organization_id=organization_id,
            version_number=version_number,
            engine_mode=config.engine_mode,
            system_instructions=config.system_instructions,
            sales_objective=config.sales_objective,
            greeting_message=config.greeting_message,
            conversation_rules_json=config.conversation_rules_json,
            supported_languages=config.supported_languages,
            stt_provider_id=config.stt_provider_id,
            stt_provider_key=config.stt_provider_key,
            stt_model=config.stt_model,
            tts_provider_id=config.tts_provider_id,
            tts_provider_key=config.tts_provider_key,
            tts_model=config.tts_model,
            voice_id=config.voice_id,
            speaking_speed=config.speaking_speed,
            llm_provider_id=config.llm_provider_id,
            llm_provider_key=config.llm_provider_key,
            llm_model=config.llm_model,
            temperature=config.temperature,
            workflow_stages_json=[s.model_dump() for s in config.workflow_stages_json],
            qualification_schema_json=[q.model_dump() for q in config.qualification_schema_json],
            handoff_rules_json=config.handoff_rules_json,
            call_timeout_seconds=config.call_timeout_seconds,
            max_duration_seconds=config.max_duration_seconds,
            fallback_behavior_json=config.fallback_behavior_json,
            is_published=True,
        )

    async def list_agents(
        self,
        organization_id: uuid.UUID,
        *,
        status: str | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Agent], int, int]:
        return await self._repo.list_agents(
            organization_id, status=status, search=search, page=page, page_size=page_size
        )

    async def get_agent(
        self, organization_id: uuid.UUID, agent_id: uuid.UUID
    ) -> Agent:
        agent = await self._repo.get_agent(organization_id, agent_id, with_active_version=True)
        if not agent:
            raise NotFoundError("Voice agent not found")
        return agent

    async def create_agent(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: AgentCreate,
    ) -> Agent:
        await self._validate_provider_refs(organization_id, payload.config)

        base_slug = slugify(payload.name)
        slug = base_slug
        if await self._repo.get_agent_by_slug(organization_id, slug):
            slug = f"{base_slug}-{uuid.uuid4().hex[:6]}"

        agent = Agent(
            organization_id=organization_id,
            name=payload.name.strip(),
            slug=slug,
            description=payload.description,
            status=payload.status,
        )
        self._repo.add_agent(agent)
        await self._session.flush()

        version = self._build_version(
            agent_id=agent.id,
            organization_id=organization_id,
            version_number=1,
            config=payload.config,
        )
        self._repo.add_version(version)
        await self._session.flush()

        agent.active_version_id = version.id
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="agent.create",
            resource_type="agent",
            resource_id=str(agent.id),
            metadata={"version": 1, "engine_mode": version.engine_mode},
        )
        await self._session.commit()
        return await self.get_agent(organization_id, agent.id)

    async def update_agent(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        agent_id: uuid.UUID,
        payload: AgentUpdate,
    ) -> Agent:
        agent = await self._repo.get_agent(organization_id, agent_id, with_active_version=False)
        if not agent:
            raise NotFoundError("Voice agent not found")

        if payload.name is not None:
            agent.name = payload.name.strip()
        if payload.description is not None:
            agent.description = payload.description
        if payload.status is not None:
            agent.status = payload.status

        new_version_num: int | None = None
        if payload.config is not None:
            await self._validate_provider_refs(organization_id, payload.config)
            new_version_num = await self._repo.get_next_version_number(agent.id)
            version = self._build_version(
                agent_id=agent.id,
                organization_id=organization_id,
                version_number=new_version_num,
                config=payload.config,
            )
            self._repo.add_version(version)
            await self._session.flush()
            agent.active_version_id = version.id

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="agent.update",
            resource_type="agent",
            resource_id=str(agent.id),
            metadata={"new_version": new_version_num},
        )
        await self._session.commit()
        return await self.get_agent(organization_id, agent.id)

    async def list_versions(
        self, organization_id: uuid.UUID, agent_id: uuid.UUID
    ) -> list[AgentVersion]:
        agent = await self._repo.get_agent(organization_id, agent_id, with_active_version=False)
        if not agent:
            raise NotFoundError("Voice agent not found")
        return await self._repo.list_versions(organization_id, agent_id)

    async def publish_version(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        agent_id: uuid.UUID,
        version_id: uuid.UUID,
    ) -> Agent:
        agent = await self._repo.get_agent(organization_id, agent_id, with_active_version=False)
        if not agent:
            raise NotFoundError("Voice agent not found")
        version = await self._repo.get_version(organization_id, agent_id, version_id)
        if not version:
            raise NotFoundError("Agent version not found")

        agent.active_version_id = version.id
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="agent.publish_version",
            resource_type="agent",
            resource_id=str(agent.id),
            metadata={"version_id": str(version.id), "version_number": version.version_number},
        )
        await self._session.commit()
        return await self.get_agent(organization_id, agent.id)

    async def delete_version(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        agent_id: uuid.UUID,
        version_id: uuid.UUID,
    ) -> AgentVersion:
        agent = await self._repo.get_agent(organization_id, agent_id, with_active_version=False)
        if not agent:
            raise NotFoundError("Voice agent not found")

        if agent.active_version_id == version_id:
            raise ValidationDomainError(
                "Cannot delete the active agent version. Activate another version first."
            )

        version = await self._repo.get_version(organization_id, agent_id, version_id)
        if not version:
            raise NotFoundError("Agent version not found")

        # Check if used by any running or scheduled campaign
        campaign_stmt = select(Campaign).where(
            Campaign.agent_version_id == version_id,
            Campaign.organization_id == organization_id,
        )
        campaigns = list((await self._session.execute(campaign_stmt)).scalars().all())
        for camp in campaigns:
            if camp.status in ("running", "scheduled", "paused"):
                raise ValidationDomainError(
                    f"Cannot delete version v{version.version_number} because active campaign '{camp.name}' is using it."
                )
            camp.agent_version_id = agent.active_version_id

        # Safely re-link any historical call sessions referencing this version to the agent's active version
        if agent.active_version_id:
            call_stmt = (
                update(CallSession)
                .where(
                    CallSession.agent_version_id == version_id,
                    CallSession.organization_id == organization_id,
                )
                .values(agent_version_id=agent.active_version_id)
            )
            await self._session.execute(call_stmt)

        await self._session.delete(version)

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="agent.delete_version",
            resource_type="agent",
            resource_id=str(agent.id),
            metadata={"version_id": str(version.id), "version_number": version.version_number},
        )
        await self._session.commit()
        return version

    async def delete_agent(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        agent_id: uuid.UUID,
    ) -> None:
        agent = await self._repo.get_agent(organization_id, agent_id, with_active_version=False)
        if not agent:
            raise NotFoundError("Voice agent not found")

        agent.deleted_at = utcnow()
        agent.status = "archived"
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="agent.delete",
            resource_type="agent",
            resource_id=str(agent.id),
        )
        await self._session.commit()

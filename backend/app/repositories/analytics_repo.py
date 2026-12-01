from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Integer, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent, AgentVersion
from app.db.models.call import (
    CallOutcome,
    CallQualification,
    CallSession,
    CallUsageMetric,
)
from app.db.models.crm import Campaign, CampaignLead, Lead, SuppressionEntry
from app.repositories.call_repo import CallRepository


class AnalyticsRepository:
    """Tenant-scoped SQL aggregations with strict measured vs estimated separation."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_call_overview(self, organization_id: uuid.UUID) -> dict[str, Any]:
        stmt = select(
            func.count(CallSession.id),
            func.coalesce(
                func.sum(
                    case((CallSession.status.in_(CallRepository.ACTIVE_STATUSES), 1), else_=0)
                ),
                0,
            ),
            func.coalesce(func.sum(case((CallSession.status == "completed", 1), else_=0)), 0),
            func.coalesce(func.sum(case((CallSession.status == "failed", 1), else_=0)), 0),
            func.coalesce(func.sum(case((CallSession.status == "no_answer", 1), else_=0)), 0),
            func.coalesce(func.sum(case((CallSession.status == "busy", 1), else_=0)), 0),
            func.coalesce(func.sum(case((CallSession.status == "transferred", 1), else_=0)), 0),
            func.coalesce(func.avg(CallSession.duration_seconds), 0.0),
        ).where(CallSession.organization_id == organization_id)
        row = (await self._session.execute(stmt)).one()

        qual_count = int(
            (
                await self._session.execute(
                    select(func.count(CallQualification.id)).where(
                        CallQualification.organization_id == organization_id,
                        CallQualification.is_qualified.is_(True),
                    )
                )
            ).scalar_one()
        )
        opt_out_count = int(
            (
                await self._session.execute(
                    select(func.count(CallOutcome.id)).where(
                        CallOutcome.organization_id == organization_id,
                        CallOutcome.outcome_type == "opted_out",
                    )
                )
            ).scalar_one()
        )
        outcomes_rows = (
            await self._session.execute(
                select(CallOutcome.outcome_type, func.count(CallOutcome.id))
                .where(CallOutcome.organization_id == organization_id)
                .group_by(CallOutcome.outcome_type)
                .order_by(func.count(CallOutcome.id).desc())
            )
        ).all()

        usage_stmt = select(
            func.count(CallUsageMetric.id),
            func.coalesce(func.sum(CallUsageMetric.stt_seconds), 0.0),
            func.coalesce(func.sum(CallUsageMetric.llm_input_tokens), 0),
            func.coalesce(func.sum(CallUsageMetric.llm_output_tokens), 0),
            func.coalesce(func.sum(CallUsageMetric.tts_characters), 0),
            func.coalesce(func.sum(CallUsageMetric.sip_minutes), 0.0),
            func.avg(CallUsageMetric.p50_turn_latency_ms),
            func.avg(CallUsageMetric.p95_turn_latency_ms),
            func.coalesce(
                func.sum(
                    case(
                        (
                            CallUsageMetric.cost_is_estimated.is_(False),
                            CallUsageMetric.measured_cost_usd,
                        ),
                        else_=0.0,
                    )
                ),
                0.0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            CallUsageMetric.cost_is_estimated.is_(True),
                            CallUsageMetric.measured_cost_usd,
                        ),
                        else_=0.0,
                    )
                ),
                0.0,
            ),
            func.count(CallUsageMetric.id).filter(CallUsageMetric.measured_cost_usd.is_(None)),
        ).where(CallUsageMetric.organization_id == organization_id)
        u_row = (await self._session.execute(usage_stmt)).one()

        active_campaigns = int(
            (
                await self._session.execute(
                    select(func.count(Campaign.id)).where(
                        Campaign.organization_id == organization_id,
                        Campaign.status == "running",
                    )
                )
            ).scalar_one()
        )
        total_campaigns = int(
            (
                await self._session.execute(
                    select(func.count(Campaign.id)).where(
                        Campaign.organization_id == organization_id,
                    )
                )
            ).scalar_one()
        )
        total_leads = int(
            (
                await self._session.execute(
                    select(func.count(Lead.id)).where(
                        Lead.organization_id == organization_id,
                        Lead.deleted_at.is_(None),
                    )
                )
            ).scalar_one()
        )
        suppressed_numbers = int(
            (
                await self._session.execute(
                    select(func.count(SuppressionEntry.id)).where(
                        SuppressionEntry.organization_id == organization_id,
                    )
                )
            ).scalar_one()
        )

        total_calls = int(row[0] or 0)
        actual_cost = round(float(u_row[8] or 0.0), 6)
        estimated_cost = round(float(u_row[9] or 0.0), 6)
        return {
            "total_calls": total_calls,
            "active_calls": int(row[1] or 0),
            "completed_calls": int(row[2] or 0),
            "failed_calls": int(row[3] or 0),
            "no_answer_calls": int(row[4] or 0),
            "busy_calls": int(row[5] or 0),
            "transferred_calls": int(row[6] or 0),
            "avg_duration_seconds": round(float(row[7] or 0.0), 2),
            "qualified_calls": qual_count,
            "qualification_rate": (
                round((qual_count / total_calls) * 100.0, 2) if total_calls else 0.0
            ),
            "opted_out_calls": opt_out_count,
            "usage_records_count": int(u_row[0] or 0),
            "measured_total_stt_seconds": round(float(u_row[1] or 0.0), 2),
            "measured_total_llm_input_tokens": int(u_row[2] or 0),
            "measured_total_llm_output_tokens": int(u_row[3] or 0),
            "measured_total_tts_characters": int(u_row[4] or 0),
            "measured_total_sip_minutes": round(float(u_row[5] or 0.0), 4),
            "avg_p50_turn_latency_ms": round(float(u_row[6]), 1) if u_row[6] is not None else None,
            "avg_p95_turn_latency_ms": round(float(u_row[7]), 1) if u_row[7] is not None else None,
            "actual_measured_cost_usd": actual_cost,
            "estimated_cost_usd": estimated_cost,
            "calls_without_cost": int(u_row[10]),
            "combined_cost_usd": round(actual_cost + estimated_cost, 6),
            "active_campaigns": active_campaigns,
            "total_campaigns": total_campaigns,
            "total_leads": total_leads,
            "suppressed_numbers": suppressed_numbers,
            "outcomes": [(str(o_type), int(cnt)) for o_type, cnt in outcomes_rows],
        }

    async def get_campaign_analytics(self, organization_id: uuid.UUID) -> list[dict[str, Any]]:
        campaigns = (
            (
                await self._session.execute(
                    select(Campaign)
                    .where(Campaign.organization_id == organization_id)
                    .order_by(Campaign.created_at.desc())
                )
            )
            .scalars()
            .all()
        )

        results: list[dict[str, Any]] = []
        for camp in campaigns:
            state_rows = (
                await self._session.execute(
                    select(CampaignLead.state, func.count(CampaignLead.id))
                    .where(
                        CampaignLead.organization_id == organization_id,
                        CampaignLead.campaign_id == camp.id,
                    )
                    .group_by(CampaignLead.state)
                )
            ).all()
            state_map = {str(s): int(c) for s, c in state_rows}

            call_agg = (
                await self._session.execute(
                    select(
                        func.count(CallSession.id),
                        func.coalesce(func.avg(CallSession.duration_seconds), 0.0),
                        func.coalesce(func.sum(cast(CallQualification.is_qualified, Integer)), 0),
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        CallUsageMetric.cost_is_estimated.is_(False),
                                        CallUsageMetric.measured_cost_usd,
                                    ),
                                    else_=0.0,
                                )
                            ),
                            0.0,
                        ),
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        CallUsageMetric.cost_is_estimated.is_(True),
                                        CallUsageMetric.measured_cost_usd,
                                    ),
                                    else_=0.0,
                                )
                            ),
                            0.0,
                        ),
                    )
                    .select_from(CallSession)
                    .outerjoin(
                        CallQualification, CallQualification.call_session_id == CallSession.id
                    )
                    .outerjoin(CallUsageMetric, CallUsageMetric.call_session_id == CallSession.id)
                    .where(
                        CallSession.organization_id == organization_id,
                        CallSession.campaign_id == camp.id,
                    )
                )
            ).one()

            results.append(
                {
                    "campaign_id": camp.id,
                    "campaign_name": camp.name,
                    "status": camp.status,
                    "campaign_type": camp.campaign_type,
                    "total_enrolled": sum(state_map.values()),
                    "completed_leads": state_map.get("completed", 0),
                    "dialing_leads": state_map.get("dialing", 0),
                    "retry_scheduled_leads": state_map.get("retry_scheduled", 0),
                    "failed_leads": state_map.get("failed", 0),
                    "opted_out_leads": state_map.get("opted_out", 0),
                    "voicemail_amd_leads": state_map.get("voicemail_amd", 0),
                    "total_calls": int(call_agg[0] or 0),
                    "avg_duration_seconds": round(float(call_agg[1] or 0.0), 2),
                    "qualified_calls": int(call_agg[2] or 0),
                    "actual_measured_cost_usd": round(float(call_agg[3] or 0.0), 6),
                    "estimated_cost_usd": round(float(call_agg[4] or 0.0), 6),
                }
            )
        return results

    async def get_agent_analytics(self, organization_id: uuid.UUID) -> list[dict[str, Any]]:
        rows = (
            await self._session.execute(
                select(
                    Agent.id,
                    Agent.name,
                    func.coalesce(AgentVersion.engine_mode, "cascaded"),
                    func.count(CallSession.id),
                    func.coalesce(
                        func.sum(case((CallSession.status == "completed", 1), else_=0)), 0
                    ),
                    func.coalesce(
                        func.sum(case((CallQualification.is_qualified.is_(True), 1), else_=0)),
                        0,
                    ),
                    func.coalesce(func.avg(CallSession.duration_seconds), 0.0),
                    func.avg(CallUsageMetric.p50_turn_latency_ms),
                    func.avg(CallUsageMetric.p95_turn_latency_ms),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    CallUsageMetric.cost_is_estimated.is_(False),
                                    CallUsageMetric.measured_cost_usd,
                                ),
                                else_=0.0,
                            )
                        ),
                        0.0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    CallUsageMetric.cost_is_estimated.is_(True),
                                    CallUsageMetric.measured_cost_usd,
                                ),
                                else_=0.0,
                            )
                        ),
                        0.0,
                    ),
                )
                .select_from(Agent)
                .outerjoin(AgentVersion, AgentVersion.id == Agent.active_version_id)
                .outerjoin(CallSession, CallSession.agent_id == Agent.id)
                .outerjoin(CallQualification, CallQualification.call_session_id == CallSession.id)
                .outerjoin(CallUsageMetric, CallUsageMetric.call_session_id == CallSession.id)
                .where(
                    Agent.organization_id == organization_id,
                    Agent.deleted_at.is_(None),
                )
                .group_by(Agent.id, Agent.name, AgentVersion.engine_mode)
                .order_by(func.count(CallSession.id).desc(), Agent.name.asc())
            )
        ).all()

        items: list[dict[str, Any]] = []
        for r in rows:
            total_calls = int(r[3] or 0)
            qualified_calls = int(r[5] or 0)
            items.append(
                {
                    "agent_id": r[0],
                    "agent_name": str(r[1]),
                    "engine_mode": str(r[2]),
                    "total_calls": total_calls,
                    "completed_calls": int(r[4] or 0),
                    "qualified_calls": qualified_calls,
                    "qualification_rate": round((qualified_calls / total_calls) * 100.0, 2)
                    if total_calls
                    else 0.0,
                    "avg_duration_seconds": round(float(r[6] or 0.0), 2),
                    "avg_p50_turn_latency_ms": round(float(r[7]), 1) if r[7] is not None else None,
                    "avg_p95_turn_latency_ms": round(float(r[8]), 1) if r[8] is not None else None,
                    "actual_measured_cost_usd": round(float(r[9] or 0.0), 6),
                    "estimated_cost_usd": round(float(r[10] or 0.0), 6),
                }
            )
        return items

    async def get_provider_analytics(self, organization_id: uuid.UUID) -> list[dict[str, Any]]:
        usage_rows = (
            (
                await self._session.execute(
                    select(CallUsageMetric).where(
                        CallUsageMetric.organization_id == organization_id
                    )
                )
            )
            .scalars()
            .all()
        )

        buckets: dict[tuple[str, str, str | None], dict[str, Any]] = {}

        def _acc(role: str, key: str | None, model: str | None, metric: CallUsageMetric) -> None:
            if not key:
                return
            k = (role, key, model)
            if k not in buckets:
                buckets[k] = {
                    "provider_role": role,
                    "provider_key": key,
                    "model_name": model,
                    "call_count": 0,
                    "measured_stt_seconds": 0.0,
                    "measured_llm_input_tokens": 0,
                    "measured_llm_output_tokens": 0,
                    "measured_tts_characters": 0,
                    "measured_sip_minutes": 0.0,
                    "actual_measured_cost_usd": 0.0,
                    "estimated_cost_usd": 0.0,
                }
            b = buckets[k]
            b["call_count"] += 1
            if metric.cost_is_estimated:
                b["estimated_cost_usd"] += float(metric.measured_cost_usd or 0.0)
            else:
                b["actual_measured_cost_usd"] += float(metric.measured_cost_usd or 0.0)
            if role == "stt":
                b["measured_stt_seconds"] += float(metric.stt_seconds or 0.0)
            elif role == "llm":
                b["measured_llm_input_tokens"] += int(metric.llm_input_tokens or 0)
                b["measured_llm_output_tokens"] += int(metric.llm_output_tokens or 0)
            elif role == "tts":
                b["measured_tts_characters"] += int(metric.tts_characters or 0)
            elif role == "sip":
                b["measured_sip_minutes"] += float(metric.sip_minutes or 0.0)

        for m in usage_rows:
            _acc("stt", m.stt_provider, None, m)
            _acc("llm", m.llm_provider, m.llm_model, m)
            _acc("tts", m.tts_provider, None, m)
            if float(m.sip_minutes or 0.0) > 0:
                _acc("sip", "twilio_sip", None, m)

        return sorted(buckets.values(), key=lambda x: (x["provider_role"], -x["call_count"]))

    async def get_qa_scorecards(self, organization_id: uuid.UUID) -> dict[str, Any]:
        """Aggregate real LLM-as-a-Judge QA scorecards grouped overall, by version, and per call."""
        rows = (
            await self._session.execute(
                select(
                    CallOutcome,
                    CallSession.agent_id,
                    CallSession.agent_version_id,
                    CallSession.direction,
                    Agent.name,
                    AgentVersion.version_number,
                )
                .join(CallSession, CallSession.id == CallOutcome.call_session_id)
                .join(Agent, Agent.id == CallSession.agent_id)
                .join(AgentVersion, AgentVersion.id == CallSession.agent_version_id)
                .where(
                    CallOutcome.organization_id == organization_id,
                    CallOutcome.qa_evaluated_at.is_not(None),
                    CallOutcome.qa_score.is_not(None),
                )
                .order_by(CallOutcome.qa_evaluated_at.desc())
                .limit(200)
            )
        ).all()

        if not rows:
            return {
                "evaluated_calls": 0,
                "avg_overall_score": None,
                "avg_compliance_score": None,
                "avg_grounding_score": None,
                "avg_objection_score": None,
                "avg_closing_score": None,
                "compliance_pass_rate": None,
                "versions": [],
                "calls": [],
            }

        def _avg(vals: list[int]) -> float | None:
            return round(sum(vals) / len(vals), 1) if vals else None

        all_overall: list[int] = []
        all_comp: list[int] = []
        all_ground: list[int] = []
        all_obj: list[int] = []
        all_close: list[int] = []
        ver_buckets: dict[uuid.UUID, dict[str, Any]] = {}
        call_items: list[dict[str, Any]] = []

        for outcome, agent_id, version_id, direction, agent_name, ver_num in rows:
            rubric = outcome.qa_rubric_json if isinstance(outcome.qa_rubric_json, dict) else {}
            overall = int(outcome.qa_score or 0)
            comp = rubric.get("compliance_score")
            ground = rubric.get("grounding_score")
            obj = rubric.get("objection_score")
            close = rubric.get("closing_score")

            all_overall.append(overall)
            if isinstance(comp, (int, float)):
                all_comp.append(int(comp))
            if isinstance(ground, (int, float)):
                all_ground.append(int(ground))
            if isinstance(obj, (int, float)):
                all_obj.append(int(obj))
            if isinstance(close, (int, float)):
                all_close.append(int(close))

            vb = ver_buckets.setdefault(
                version_id,
                {
                    "agent_id": agent_id,
                    "agent_name": agent_name,
                    "agent_version_id": version_id,
                    "version_number": int(ver_num),
                    "overall": [],
                    "comp": [],
                    "ground": [],
                    "obj": [],
                    "close": [],
                },
            )
            vb["overall"].append(overall)
            if isinstance(comp, (int, float)):
                vb["comp"].append(int(comp))
            if isinstance(ground, (int, float)):
                vb["ground"].append(int(ground))
            if isinstance(obj, (int, float)):
                vb["obj"].append(int(obj))
            if isinstance(close, (int, float)):
                vb["close"].append(int(close))

            if len(call_items) < 25:
                flagged = [str(x) for x in (rubric.get("flagged_issues") or []) if str(x).strip()]
                call_items.append(
                    {
                        "call_session_id": outcome.call_session_id,
                        "agent_id": agent_id,
                        "agent_name": agent_name,
                        "agent_version_id": version_id,
                        "version_number": int(ver_num),
                        "direction": direction,
                        "overall_score": overall,
                        "compliance_score": int(comp) if isinstance(comp, (int, float)) else None,
                        "grounding_score": int(ground)
                        if isinstance(ground, (int, float))
                        else None,
                        "objection_score": int(obj) if isinstance(obj, (int, float)) else None,
                        "closing_score": int(close) if isinstance(close, (int, float)) else None,
                        "sentiment": outcome.sentiment,
                        "flagged_issues": flagged,
                        "summary": outcome.summary,
                        "evaluated_at": outcome.qa_evaluated_at.isoformat()
                        if outcome.qa_evaluated_at
                        else "",
                    }
                )

        versions = [
            {
                "agent_id": v["agent_id"],
                "agent_name": v["agent_name"],
                "agent_version_id": v["agent_version_id"],
                "version_number": v["version_number"],
                "evaluated_calls": len(v["overall"]),
                "avg_overall_score": _avg(v["overall"]),
                "avg_compliance_score": _avg(v["comp"]),
                "avg_grounding_score": _avg(v["ground"]),
                "avg_objection_score": _avg(v["obj"]),
                "avg_closing_score": _avg(v["close"]),
                "compliance_pass_rate": (
                    round((sum(1 for c in v["comp"] if c >= 80) / len(v["comp"])) * 100.0, 1)
                    if v["comp"]
                    else None
                ),
            }
            for v in sorted(
                ver_buckets.values(),
                key=lambda item: (item["agent_name"], -item["version_number"]),
            )
        ]

        return {
            "evaluated_calls": len(all_overall),
            "avg_overall_score": _avg(all_overall),
            "avg_compliance_score": _avg(all_comp),
            "avg_grounding_score": _avg(all_ground),
            "avg_objection_score": _avg(all_obj),
            "avg_closing_score": _avg(all_close),
            "compliance_pass_rate": (
                round((sum(1 for c in all_comp if c >= 80) / len(all_comp)) * 100.0, 1)
                if all_comp
                else None
            ),
            "versions": versions,
            "calls": call_items,
        }

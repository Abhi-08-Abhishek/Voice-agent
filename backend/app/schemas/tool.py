from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ApprovalPolicy = Literal["auto", "confirm_verbal", "require_human", "disabled"]


class McpDiscoveredToolOut(BaseModel):
    name: str
    description: str | None = None
    input_schema: dict[str, Any] = Field(default_factory=dict)


class McpDiscoveryResponse(BaseModel):
    provider_id: uuid.UUID
    provider_name: str
    provider_key: str
    transport: str
    tools: list[McpDiscoveredToolOut]


class AgentToolPermissionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_config_id: uuid.UUID | None = None
    tool_name: str = Field(min_length=1, max_length=120)
    approval_policy: ApprovalPolicy = "auto"
    allowed_args_schema_json: dict[str, Any] = Field(default_factory=dict)
    timeout_ms: int = Field(default=5000, ge=500, le=60000)
    is_enabled: bool = True


class AgentToolPermissionsUpdate(BaseModel):
    tools: list[AgentToolPermissionItem] = Field(default_factory=list)


class AgentToolPermissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    agent_id: uuid.UUID
    organization_id: uuid.UUID
    provider_config_id: uuid.UUID | None
    tool_name: str
    approval_policy: str
    allowed_args_schema_json: dict[str, Any]
    timeout_ms: int
    is_enabled: bool
    created_at: datetime
    updated_at: datetime


class ToolApprovalDecision(BaseModel):
    approve: bool


class ToolApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    call_session_id: uuid.UUID
    tool_name: str
    provider_type: str
    arguments_json: dict[str, Any]
    result_json: dict[str, Any]
    status: str
    executed_at: datetime

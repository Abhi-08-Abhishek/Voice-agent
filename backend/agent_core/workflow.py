from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from agent_core.constants import SalesStage


@dataclass
class SalesConversationState:
    """Tracks live stage progression, collected qualification fields, and opt-out status."""

    current_stage: SalesStage = SalesStage.INTRODUCTION
    workflow_stages: list[dict[str, Any]] = field(default_factory=list)
    qualification_schema: list[dict[str, Any]] = field(default_factory=list)
    collected_answers: dict[str, Any] = field(default_factory=dict)
    objections_raised: list[str] = field(default_factory=list)
    opted_out: bool = False
    handoff_requested: bool = False
    handoff_confirmed: bool = False
    visited_stages: set[SalesStage] = field(default_factory=set)

    def transition_to(self, next_stage: SalesStage) -> SalesStage:
        self.visited_stages.add(self.current_stage)
        stages = [item["stage"] for item in self.workflow_stages]
        if (
            stages
            and next_stage not in stages
            and next_stage
            not in {SalesStage.CLOSING, SalesStage.HUMAN_HANDOFF, SalesStage.COMPLETED}
        ):
            raise ValueError("This stage is not enabled in the configured workflow")
        if next_stage in stages and next_stage not in {
            SalesStage.CLOSING,
            SalesStage.HUMAN_HANDOFF,
            SalesStage.COMPLETED,
        }:
            missing = [
                item["stage"]
                for item in self.workflow_stages[: stages.index(next_stage)]
                if item.get("required") and item["stage"] not in self.visited_stages
            ]
            if missing:
                raise ValueError("Complete required stages first: " + ", ".join(missing))
        self.current_stage = next_stage
        return self.current_stage

    def record_qualification_answer(self, key: str, value: Any) -> None:
        definition = next((item for item in self.qualification_schema if item["key"] == key), None)
        if definition is None:
            raise ValueError(f"Unknown qualification field: {key}")
        kind = definition.get("field_type", "text")
        if kind == "boolean":
            if isinstance(value, str):
                normalized = value.strip().lower()
                if normalized not in {"yes", "no", "true", "false"}:
                    raise ValueError("A boolean qualification answer is required")
                value = normalized in {"yes", "true"}
            if not isinstance(value, bool):
                raise ValueError("A boolean qualification answer is required")
        elif kind == "number":
            if isinstance(value, bool):
                raise ValueError("A numeric answer is required")
            value = float(value)
            if not math.isfinite(value):
                raise ValueError("A finite numeric qualification answer is required")
        elif kind == "enum" and value not in definition.get("options", []):
            raise ValueError("Choose one of the configured qualification options")
        elif kind == "text" and (not isinstance(value, str) or not value.strip()):
            raise ValueError("A nonempty qualification answer is required")
        self.collected_answers[key] = value

    def remaining_qualification_questions(self) -> list[dict[str, Any]]:
        return [
            field
            for field in self.qualification_schema
            if field.get("key") not in self.collected_answers
        ]

    def qualification_score(self) -> tuple[bool, int]:
        required = [q for q in self.qualification_schema if q.get("required", True)]
        if not required:
            return False, 0
        answered_req = sum(1 for q in required if q.get("key") in self.collected_answers)
        score = int((answered_req / len(required)) * 100)
        return answered_req == len(required), score

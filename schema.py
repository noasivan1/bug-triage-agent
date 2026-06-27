# Pydantic model for the LLM output.
# We hand this to Gemini as the response schema so the reply is guaranteed
# to be valid JSON with exactly these fields.

from typing import Literal

from pydantic import BaseModel, Field


class BugClassification(BaseModel):
    severity: Literal["critical", "high", "medium", "low"] = Field(
        description="impact of the bug on users or the system"
    )
    urgency: Literal["high", "medium", "low"] = Field(
        description="time pressure: how quickly this needs attention"
    )
    component: Literal["auth", "billing", "database", "frontend", "api", "checkout"] = Field(
        description="known system component affected by the bug"
    )
    is_reproducible: bool = Field(
        description="true if there's enough detail to reproduce it"
    )
    missing_info: list[str] = Field(
        default_factory=list,
        description=(
            "info that's needed but not in the report "
            "(steps, version, logs, environment...). empty list if nothing is missing"
        ),
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="model confidence in this classification, from 0.0 to 1.0",
    )
    rationale: str = Field(
        description="short explanation for the chosen severity, urgency, component and route"
    )
    summary: str = Field(
        description="one short sentence describing the bug"
    )

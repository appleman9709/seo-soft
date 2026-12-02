"""Shared defaults for typed request schemas; resource schemas follow in T01+."""

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """Reject extra fields and implicit coercion at input boundaries."""

    model_config = ConfigDict(extra="forbid", strict=True)

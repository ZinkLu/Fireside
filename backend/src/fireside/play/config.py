from pydantic import BaseModel, Field


class PlayConfig(BaseModel):
    max_tool_calls: int = Field(24, ge=1, le=100)

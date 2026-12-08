from pydantic import BaseModel, Field


class PlayConfig(BaseModel):
    max_tool_calls: int = Field(24, ge=1, le=100)
    #: The backstage Director's tool calls per run: it reads with discipline and writes nothing but the brief.
    director_max_tool_calls: int = Field(12, ge=1, le=100)
    #: Hard cap on consecutive AI turns (GM beats and seat turns) in one kick, at every table; rolls and channel
    #: judgments are not turns. A table where nobody human plays a character also stops after one GM beat.
    max_ai_steps: int = Field(6, ge=1, le=20)
    #: Main-stage events after which the backstage Director refreshes its brief.
    director_period_events: int = Field(40, ge=5, le=1000)

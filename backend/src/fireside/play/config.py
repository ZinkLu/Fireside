from pydantic import BaseModel, Field


class PlayConfig(BaseModel):
    max_tool_calls: int = Field(24, ge=1, le=100)
    #: Hard cap on consecutive AI turns (seats and GM) in one kick. A kick also runs at most one GM beat, plus the
    #: beat that adjudicates rolls the worker resolved for AI seats; rolls and channel judgments are not turns.
    max_ai_steps: int = Field(6, ge=1, le=20)
    #: Main-stage events after which the backstage Director refreshes its brief.
    director_period_events: int = Field(40, ge=5, le=1000)

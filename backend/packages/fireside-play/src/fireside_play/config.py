from pydantic import BaseModel, Field


class PlayConfig(BaseModel):
    #: Tool calls one AI turn (a Narrator beat or a seat turn) may make. The default is deliberately generous so a beat
    #: that reads, rolls and calculates still reaches its handoff; handoff counts like any other call. The run's model
    #: requests stay capped at this budget plus three, and its time at llm.timeout_s.
    max_tool_calls: int = Field(64, ge=1, le=200)
    #: The backstage Director's tool calls per run: it reads with discipline and writes nothing but the brief.
    director_max_tool_calls: int = Field(12, ge=1, le=100)
    #: Hard cap on consecutive AI turns (GM beats and seat turns) in one kick, at every table; rolls and channel
    #: Judge rulings are not turns. A table where nobody human plays a character also stops after one Narrator beat.
    max_ai_steps: int = Field(6, ge=1, le=20)
    #: Main-stage events after which the backstage Director refreshes its brief.
    director_period_events: int = Field(40, ge=5, le=1000)

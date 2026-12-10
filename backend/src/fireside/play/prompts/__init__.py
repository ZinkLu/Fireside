from collections.abc import Mapping
from importlib.resources import files
from typing import Final, Literal


def _read(name: str) -> str:
    return files(__package__).joinpath(name).read_text("utf-8").strip()


#: The kernel the front-stage GM and the backstage Director share: their roles and which instruction block prevails;
#: the hard invariants of the output language, grounding and the two tiers of the cast; and the operational protocols
#: of reading the sources and of the two forms that cite conditional material.
GM_SHARED = _read("gm_shared.md")
#: What only the front-stage GM does: its own hard invariants, operational protocols and presentation contract.
GM_FRONT = _read("gm_front.md")
#: What only the backstage Director does: orchestrate the story tree, read, cite and write the brief.
DIRECTOR = _read("director.md")
#: M1-GM, the front-stage GM's engine kernel: the shared kernel, then its own part.
GM_BASE = f"{GM_SHARED}\n\n{GM_FRONT}"
#: M1-Director, the backstage Director's engine kernel: the shared kernel, then its own part.
DIRECTOR_BASE = f"{GM_SHARED}\n\n{DIRECTOR}"
#: The voice of a game that names no GM persona: five traits the front stage and the Director share, as every custom
#: persona is shared. It is fixed for a release, so a game's persona never changes during play.
DEFAULT_GM_PERSONA = _read("gm_persona.md")
#: How the front stage adjudicates, by the rules a game binds: a rulebook whose core chapters it holds, a rulebook
#: that marks no core chapter, or none at all.
RuleMode = Literal["core", "browse", "freeform"]
#: The rule mode's own adjudication, which closes the front-stage engine kernel of a game in that mode.
RULE_MODES: Final[Mapping[RuleMode, str]] = {
    "core": _read("rule_mode_core.md"),
    "browse": _read("rule_mode_browse.md"),
    "freeform": _read("rule_mode_freeform.md"),
}
#: An AI seat's base stays apart from the GM's kernel: a seat shares none of its mechanics.
SEAT_BASE = _read("seat.md")
#: What an AI seat's character is at the table, by seat role: a companion of the human players or an independent NPC.
SEAT_POSTURES: Final[Mapping[str, str]] = {"player": _read("seat_player.md"), "npc": _read("seat_npc.md")}
CHANNEL_JUDGE_BASE = _read("channel_judge.md")
#: Follows the judge's base when a decision model flagged the turn for an intervention and the judge reviews it.
CHANNEL_JUDGE_REVIEW = _read("channel_judge_review.md")
#: The task of a voice fork, sent in its short tail after the GM's unchanged prefix.
VOICE_TASK = _read("voice.md")
#: What a summary of the GM's conversation keeps; its private records follow the summary verbatim.
GM_COMPACTION_FOCUS = _read("compact_gm.md")
#: What a summary of a seated character's conversation keeps; its private records follow the summary verbatim.
SEAT_COMPACTION_FOCUS = _read("compact_seat.md")

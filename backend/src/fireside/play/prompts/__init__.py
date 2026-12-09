from importlib.resources import files

GM_BASE = files(__package__).joinpath("gm.md").read_text("utf-8").strip()
DIRECTOR_BASE = files(__package__).joinpath("director.md").read_text("utf-8").strip()
SEAT_BASE = files(__package__).joinpath("seat.md").read_text("utf-8").strip()
CHANNEL_JUDGE_BASE = files(__package__).joinpath("channel_judge.md").read_text("utf-8").strip()
#: The task of a voice fork, sent in its short tail after the GM's unchanged prefix.
VOICE_TASK = files(__package__).joinpath("voice.md").read_text("utf-8").strip()

from importlib.resources import files

GM_BASE = files(__package__).joinpath("gm.md").read_text("utf-8").strip()
GM_PREP_BASE = files(__package__).joinpath("gm_prep.md").read_text("utf-8").strip()
SEAT_BASE = files(__package__).joinpath("seat.md").read_text("utf-8").strip()

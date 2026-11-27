from __future__ import annotations

import sys
from pathlib import Path

_HERE = str(Path(__file__).parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
async def _dispose_envs():
    from media_helpers import CREATED_ENVS

    yield
    while CREATED_ENVS:
        await CREATED_ENVS.pop().db.dispose()

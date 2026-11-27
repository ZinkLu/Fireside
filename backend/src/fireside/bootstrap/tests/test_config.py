"""Configuration defaults that the composition root resolves for every host."""

from pathlib import Path

import fireside.server
from fireside.bootstrap.config import BUNDLED_STATIC_DIR, ServerConfig


def test_static_directory_defaults_to_the_bundle_inside_the_server_package():
    assert BUNDLED_STATIC_DIR == Path(fireside.server.__file__).parent / "static"
    assert ServerConfig().static_path == BUNDLED_STATIC_DIR
    assert ServerConfig(static_dir="/srv/fireside-web").static_path == Path("/srv/fireside-web")

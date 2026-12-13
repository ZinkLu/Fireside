"""Configuration defaults that the composition root resolves for every host."""

from pathlib import Path

import fireside_server
from fireside_bootstrap.config import ServerConfig
from fireside_server.app import static_path


def test_static_directory_defaults_to_the_bundle_inside_the_server_package():
    assert static_path(ServerConfig()) == Path(fireside_server.__file__).parent / "static"
    assert static_path(ServerConfig(static_dir="/srv/fireside-web")) == Path("/srv/fireside-web")

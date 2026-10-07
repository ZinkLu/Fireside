"""Install local release wheels and verify the installed single-process application."""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


def smoke(wheels: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="fireside-installed-") as directory:
        root = Path(directory)
        environment = root / "venv"
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "FIRESIDE_MODEL": "test"}
        env.pop("PYTHONPATH", None)
        subprocess.run(["uv", "venv", str(environment)], check=True, env=env)
        python = environment / "bin/python"
        subprocess.run(
            ["uv", "pip", "install", "--python", str(python), "--find-links", str(wheels), "fireside==0.2.0"],
            check=True, env=env,
        )
        probe = subprocess.check_output(
            [str(python), "-c", "import fireside_server; print(fireside_server.__file__)"],
            cwd=root, env=env, text=True,
        ).strip()
        if not Path(probe).is_relative_to(environment):
            raise RuntimeError(f"Release smoke test imported source outside installed environment: {probe}")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        with (root / "server.log").open("w+") as log:
            server = subprocess.Popen(
                [str(environment / "bin/fireside"), "--home", str(root / "home"), "serve", "--port", str(port)],
                cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 30
                while True:
                    try:
                        with urllib.request.urlopen(f"{base}/api/v1/health", timeout=1) as response:
                            assert response.status == 200
                        break
                    except (OSError, urllib.error.URLError):
                        if server.poll() is not None or time.monotonic() >= deadline:
                            log.seek(0)
                            raise RuntimeError(f"Installed server did not start:\n{log.read()}") from None
                        time.sleep(0.1)
                with urllib.request.urlopen(base) as response:
                    html = response.read().decode()
                    assert "text/html" in response.headers.get("Content-Type", "")
                    assert '<div id="root">' in html
                asset = re.search(r'src="(/assets/[^\"]+\.js)"', html)
                assert asset is not None, "Built JavaScript asset missing"
                with urllib.request.urlopen(base + asset.group(1)) as response:
                    assert response.status == 200 and len(response.read()) > 100
                with urllib.request.urlopen(f"{base}/api/v1/settings/providers") as response:
                    providers = json.load(response)["providers"]
                    assert any(p["name"] == "openrouter" and "media" in p["kinds"] for p in providers)
                with urllib.request.urlopen(f"{base}/api/v1/media/models") as response:
                    models = json.load(response)
                    assert any(
                        model["id"] == "openrouter:recraft/recraft-v4.1-flash"
                        and model["provider"] == "openrouter"
                        for model in models
                    ), "Installed release is missing the OpenRouter image model"
                request = urllib.request.Request(f"{base}/api/v1/samples/gray-harbor/install?fresh=true", method="POST")
                with urllib.request.urlopen(request) as response:
                    sample = json.load(response)
                    assert response.status == 201
                for route in (f"/channels/{sample['channel_id']}", f"/channels/{sample['channel_id']}/lines", "/settings"):
                    with urllib.request.urlopen(base + route) as response:
                        assert response.read().decode() == html, f"SPA refresh failed at {route}"
                print(
                    "Installed wheels: CLI startup, health, OpenRouter provider/model, "
                    "sample installation, web assets and SPA refresh passed"
                )
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    smoke(parser.parse_args().wheels.resolve())

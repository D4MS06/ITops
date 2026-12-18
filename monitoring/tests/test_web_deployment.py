"""Validate the web entry point used by the Debian systemd service."""

import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

import pytest
from packaging.requirements import Requirement

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("version", ["3.11.2", "3.11.4", "3.11.5", "3.12.0"])
def test_snmp_dependency_selection(version):
    env = {"python_full_version": version, "python_version": version.rsplit(".", 1)[0]}
    selected = []
    for filename in ("requirements.txt", "requirements-projet.txt"):
        lines = (PROJECT_ROOT / filename).read_text(encoding="utf-8").splitlines()
        requirements = [Requirement(line) for line in lines if line.lower().startswith("pysnmp")]
        (active,) = [req for req in requirements if req.marker is None or req.marker.evaluate(env)]
        selected.append(str(active.specifier))
    expected = "==7.1.32" if version in ("3.11.2", "3.11.4") else "==7.1.37"
    assert selected == [expected, expected]


def test_web_runtime_files():
    for path in (
        "main.py",
        "requirements.txt",
        "monitoring/assets/app.ico",
        "monitoring/web/index.html",
        "monitoring/web/portal.html",
        "monitoring/web/shared_collectors.js",
        "monitoring/web/app.js",
        "monitoring/web/app.css",
        "scripts/linux/runtime_dependencies.sh",
        "scripts/linux/upgrade_itops.sh",
    ):
        assert (PROJECT_ROOT / path).is_file(), path


@pytest.mark.skipif(
    os.getenv("ITOPS_TEST_MARIADB") != "1", reason="requires isolated MariaDB"
)
def test_web_service_starts(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(
        os.environ,
        NMP_DATA_DIR=str(tmp_path),
        NMP_SECRETS_DIR=str(tmp_path / "vault"),
        NMP_HEBERGEMENT_CONFIG=str(tmp_path / "hosting.json"),
        LOCALAPPDATA=str(tmp_path),
        NMP_DEV_LOCAL_AUTO_SETUP="0",
    )
    env.pop("NMP_SECRETS_MASTER_KEY", None)
    process = subprocess.Popen(
        [
            sys.executable,
            "main.py",
            "--mode",
            "server",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=PROJECT_ROOT,
        env=env,
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            assert process.poll() is None, (
                "Le serveur web a quitté avant le contrôle de santé."
            )
            try:
                with urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                    assert response.status == 200
                    break
            except (URLError, TimeoutError):
                time.sleep(0.25)
        else:
            pytest.fail("Le service ITops ne répond pas.")
        with urlopen(
            f"http://127.0.0.1:{port}/web/shared_collectors.js", timeout=3
        ) as response:
            assert b"NMPCollectors" in response.read()
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

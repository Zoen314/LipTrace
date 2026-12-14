import os
import subprocess
import sys
from contextlib import contextmanager
from urllib.parse import urlsplit

import pytest

from liptrace.assets import CORE, DEMOS, MODELS, ROOT, has_local_model


@pytest.fixture(scope="session", autouse=True)
def private_profile(tmp_path_factory):
    """Test processes must never load a real key or the user's spending ledger."""
    profile = tmp_path_factory.mktemp("test-profile")
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("DEEPSEEK_API_KEY", raising=False)
        patch.setenv("LOCALAPPDATA", str(profile))
        yield profile


@contextmanager
def server_session(script, profile):
    """Use a private test profile and a real loopback socket, without a real key."""
    args = [sys.executable, "-B", "-X", "utf8", script, "--no-browser"]
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("DEEPSEEK_")}
    env["LOCALAPPDATA"] = str(profile)
    process = subprocess.Popen(
        args,
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        encoding="utf-8",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        url = process.stdout.readline().strip()
        assert urlsplit(url).hostname == "127.0.0.1"
        yield url
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(15)
        process.stdout.close()


@pytest.fixture(scope="session")
def service(private_profile):
    with server_session("app.py", private_profile) as url:
        yield url


@pytest.fixture
def fixture_service(tmp_path):
    """The only HTTP transport in this separate test server is a local fixture."""
    with server_session("tests/fixture_server.py", tmp_path) as url:
        yield url


@pytest.fixture(scope="session")
def installed():
    if not all((MODELS / name).is_file() for name in CORE) or not all(
        (DEMOS / (lang + ".mp4")).is_file() for lang in ("zh", "en")
    ):
        pytest.skip("Run setup once to enable offline model tests")
    return DEMOS


@pytest.fixture(scope="session")
def offline_model(installed):
    if not has_local_model():
        pytest.skip("Optional local Qwen files are not installed. Use setup --local to include them.")
    return installed

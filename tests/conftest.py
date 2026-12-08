"""Every test run gets its own settings folder, so your real settings and library are never touched.

Nothing here reads the computer it runs on either: no old settings to bring over, no HakuNeko folder to
suggest. Each test starts from the same settings, with no jobs and no folders opened up by an earlier test.
"""
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DATA = tempfile.mkdtemp(prefix="kanzen-test-data-")
os.environ["KANZEN_DATA"] = DATA
# A temp folder of the tests' own, for this process and everything it starts: the app clears out its old
# work folders from the temp folder when it starts, and a test run must not do that to the real one.
os.environ.setdefault("PYTEST_DEBUG_TEMPROOT", tempfile.gettempdir())      # pytest's own tmp_path folders stay where they were
TMP = tempfile.mkdtemp(prefix="kanzen-test-tmp-")
os.environ["TEMP"] = os.environ["TMP"] = os.environ["TMPDIR"] = TMP
tempfile.tempdir = TMP

import pytest  # noqa: E402

from kanzen import library, server, sources, updater  # noqa: E402

library.LEGACY_SETTINGS = Path(DATA) / "no-settings-from-an-older-version.json"
library.hakuneko_dir = lambda: None
library.default_library = lambda: str(Path(DATA) / "Default Library")


def pytest_configure(config):
    config.addinivalue_line("markers", "registry: writes a throwaway key under HKEY_CURRENT_USER/Software and removes "
                            "it again (leave these out with -m \"not registry\")")


@pytest.hookimpl(trylast=True)          # after everything else has finished, the server's own shutdown included
def pytest_sessionfinish(session, exitstatus):
    from kanzen import kcc
    kcc.kill_all()
    for _ in range(20):                 # a converter that was just stopped lets go of its files a moment later
        shutil.rmtree(DATA, ignore_errors=True)
        shutil.rmtree(TMP, ignore_errors=True)
        if not os.path.exists(DATA) and not os.path.exists(TMP):
            break
        time.sleep(0.25)


@pytest.fixture(scope="session")
def app(tmp_path_factory):
    """The real local server on a free port (separate from any running copy), with an empty library."""
    from test_server import call
    lib = tmp_path_factory.mktemp("library")
    status, url = server.start(0)
    assert status == "started"
    call(url, "settings", {"library": str(lib), "advanced": True, "sites": list(sources.SOURCES)})
    yield url, lib
    server.stop()


@pytest.fixture(autouse=True)
def clean_slate():
    """No test sees what another left behind: the settings file, finished jobs, folders opened for Show / Open."""
    settings_file = library.SETTINGS_FILE
    before = settings_file.read_bytes() if settings_file.is_file() else None
    for kept in (server.OPEN_ROOTS, server.OPEN_PATHS, server.PICKED):
        kept.clear()
    server.JOBS[:] = [j for j in server.JOBS if j.status in ("running", "queued")]
    updater._handed_over = 0.0          # no test starts with "an update is being installed"
    yield
    for j in server.JOBS:
        if j.status in ("running", "queued"):
            j.cancelled = True
    if before is None:
        settings_file.unlink(missing_ok=True)
    elif not settings_file.is_file() or settings_file.read_bytes() != before:
        settings_file.write_bytes(before)

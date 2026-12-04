"""Coming from the app's old name (MangaPipeline, used by earlier private versions): settings are copied over once, and the
installer script removes the old install. Everything here runs against throwaway folders."""
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from kanzen import paths

ROOT = Path(__file__).resolve().parent.parent


def old_folder(tmp_path):
    old = tmp_path / "MangaPipeline"
    (old / "covers-cache").mkdir(parents=True)
    (old / "webview" / "EBWebView").mkdir(parents=True)
    (old / "settings.json").write_text('{"library": "D:/Manga", "theme": "dark"}', encoding="utf-8")
    (old / "reading.json").write_text('{"Blue Box": {"chapter": "Chapter 3", "page": 4}}', encoding="utf-8")
    (old / "covers-cache" / "abc.img").write_bytes(b"cover")
    (old / "webview" / "EBWebView" / "Local State").write_text("{}", encoding="utf-8")
    (old / "running-8765.json").write_text('{"token": "secret"}', encoding="utf-8")     # belongs to the old app only
    (old / "last-update.log").write_text("log", encoding="utf-8")
    return old


def snapshot(folder):
    return {str(f.relative_to(folder)): f.read_bytes() for f in sorted(folder.rglob("*")) if f.is_file()}


def test_old_settings_are_copied_once_and_the_old_folder_is_left_alone(tmp_path):
    old, new = old_folder(tmp_path), tmp_path / "Kanzen"
    before = snapshot(old)
    assert set(paths.bring_old_data(new, old)) == {"settings.json", "reading.json", "covers-cache", "webview"}
    assert json.loads((new / "settings.json").read_text(encoding="utf-8"))["library"] == "D:/Manga"
    assert json.loads((new / "reading.json").read_text(encoding="utf-8"))["Blue Box"]["page"] == 4
    assert (new / "covers-cache" / "abc.img").read_bytes() == b"cover"
    assert (new / "webview" / "EBWebView" / "Local State").is_file()
    assert not (new / "running-8765.json").exists() and not (new / "last-update.log").exists()
    assert snapshot(old) == before                                        # copied, not moved
    assert not list(new.glob("*.copying"))
    # the second start: the new folder has its own settings now, so nothing is copied again
    (new / "settings.json").write_text('{"library": "E:/Other"}', encoding="utf-8")
    (old / "reading.json").write_text("{}", encoding="utf-8")
    assert paths.bring_old_data(new, old) == []
    assert "E:/Other" in (new / "settings.json").read_text(encoding="utf-8")
    assert "Blue Box" in (new / "reading.json").read_text(encoding="utf-8")


def test_copy_works_when_the_installer_already_made_the_new_folder(tmp_path):
    """install_windows.ps1 puts uninstall.ps1 in the new settings folder before the app has ever started."""
    old, new = old_folder(tmp_path), tmp_path / "Kanzen"
    new.mkdir()
    (new / "uninstall.ps1").write_text("# kept", encoding="utf-8")
    assert "settings.json" in paths.bring_old_data(new, old)
    assert (new / "uninstall.ps1").read_text(encoding="utf-8") == "# kept"


def test_nothing_in_the_new_folder_is_replaced_and_a_cut_short_copy_is_finished(tmp_path):
    old, new = old_folder(tmp_path), tmp_path / "Kanzen"
    new.mkdir()
    (new / "reading.json").write_text('{"mine": 1}', encoding="utf-8")       # already there: stays
    (new / "covers-cache.copying").mkdir()                                    # left by a copy that was cut short
    (new / "covers-cache.copying" / "half.img").write_bytes(b"half")
    done = paths.bring_old_data(new, old)
    assert "reading.json" not in done and "covers-cache" in done and "settings.json" in done
    assert (new / "reading.json").read_text(encoding="utf-8") == '{"mine": 1}'
    assert [f.name for f in (new / "covers-cache").iterdir()] == ["abc.img"]


def test_no_old_folder_means_a_normal_first_start(tmp_path):
    new = tmp_path / "Kanzen"
    assert paths.bring_old_data(new, tmp_path / "MangaPipeline") == []
    assert not new.exists()


def test_a_piece_that_cannot_be_copied_does_not_stop_the_rest(tmp_path, monkeypatch):
    import shutil
    old, new = old_folder(tmp_path), tmp_path / "Kanzen"
    real = shutil.copytree

    def copytree(src, dst, *a, **k):
        if Path(src).name == "webview":                 # the old app is still open: its window storage is locked
            Path(dst).mkdir(parents=True)
            raise shutil.Error("locked")
        return real(src, dst, *a, **k)
    monkeypatch.setattr(shutil, "copytree", copytree)
    done = paths.bring_old_data(new, old)
    assert "webview" not in done and "settings.json" in done and "covers-cache" in done
    assert not (new / "webview").exists() and not list(new.glob("*.copying"))


def test_the_app_looks_for_the_old_folder_next_to_its_own(tmp_path):
    """In a separate process with a made-up APPDATA: starting the app copies the old settings in."""
    if sys.platform != "win32":
        pytest.skip("uses APPDATA")
    old = old_folder(tmp_path)
    env = {k: v for k, v in os.environ.items() if k != "KANZEN_DATA"}
    env.update(APPDATA=str(tmp_path), PYTHONPATH=str(ROOT))
    code = "from kanzen import paths, library; print(paths.DATA_DIR); print(library.load_settings()['library'])"
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True).stdout.split("\n")
    assert Path(out[0]) == tmp_path / "Kanzen" and out[1] == "D:/Manga"
    assert (old / "settings.json").is_file() and (tmp_path / "Kanzen" / "reading.json").is_file()


# ---------------------------------------------------------------- the installer script
@pytest.fixture
def machine(tmp_path):
    """A pretend computer: program, Start menu, desktop and settings folders, and a throwaway registry key."""
    if sys.platform != "win32":
        pytest.skip("Windows installer script")
    import winreg
    m = {k: tmp_path / k for k in ("Programs", "StartMenu", "Desktop", "Roaming", "Local")}
    for d in m.values():
        d.mkdir()
    m["sub"] = f"Software\\KanzenInstallTest-{uuid.uuid4().hex}"
    winreg.CreateKey(winreg.HKEY_CURRENT_USER, m["sub"]).Close()
    build = tmp_path / "dist" / "Kanzen"
    build.mkdir(parents=True)
    (build / "Kanzen.exe").write_bytes(b"MZ")
    (build / "build.json").write_text('{"version": "9.9.9", "build": "20260101000000"}', encoding="utf-8")
    m["build"] = build

    def run(*extra):
        env = dict(os.environ, APPDATA=str(m["Roaming"]), LOCALAPPDATA=str(m["Local"]))
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "packaging" / "install_windows.ps1"),
               "-Source", str(build), "-ProgramsDir", str(m["Programs"]), "-StartMenuDir", str(m["StartMenu"]),
               "-DesktopDir", str(m["Desktop"]), "-UninstallKeys", "HKCU:\\" + m["sub"], *extra]
        return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
    m["run"] = run

    def has_key(name):
        try:
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, m["sub"] + "\\" + name).Close()
            return True
        except OSError:
            return False
    m["has_key"] = has_key
    yield m
    for name in ("Kanzen", "MangaPipeline"):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, m["sub"] + "\\" + name)
        except OSError:
            pass
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, m["sub"])


@pytest.mark.registry
def test_installing_removes_the_old_install_and_keeps_its_settings(machine):
    import winreg
    m = machine
    old_app = m["Programs"] / "MangaPipeline"
    (old_app / "_internal").mkdir(parents=True)
    (old_app / "MangaPipeline.exe").write_bytes(b"MZ")
    (m["StartMenu"] / "MangaPipeline.lnk").write_bytes(b"lnk")
    (m["Desktop"] / "MangaPipeline.lnk").write_bytes(b"lnk")
    (m["Desktop"] / "Something else.lnk").write_bytes(b"lnk")
    winreg.CreateKey(winreg.HKEY_CURRENT_USER, m["sub"] + "\\MangaPipeline").Close()
    old_data = m["Roaming"] / "MangaPipeline"
    old_data.mkdir()
    (old_data / "settings.json").write_text("{}", encoding="utf-8")

    r = m["run"]("-Desktop")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not old_app.exists() and not m["has_key"]("MangaPipeline")
    assert not (m["StartMenu"] / "MangaPipeline.lnk").exists() and not (m["Desktop"] / "MangaPipeline.lnk").exists()
    assert (m["Desktop"] / "Something else.lnk").exists()
    assert (old_data / "settings.json").is_file()                          # settings are the app's to copy, not ours to delete
    assert (m["Programs"] / "Kanzen" / "Kanzen.exe").is_file()
    assert (m["StartMenu"] / "Kanzen.lnk").is_file() and (m["Desktop"] / "Kanzen.lnk").is_file()
    assert m["has_key"]("Kanzen") and (m["Roaming"] / "Kanzen" / "uninstall.ps1").is_file()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, m["sub"] + "\\Kanzen") as k:
        assert winreg.QueryValueEx(k, "DisplayName")[0] == "Kanzen" and winreg.QueryValueEx(k, "DisplayVersion")[0] == "9.9.9"

    r = m["run"]("-Uninstall")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not (m["Programs"] / "Kanzen").exists() and not m["has_key"]("Kanzen")
    assert not (m["StartMenu"] / "Kanzen.lnk").exists() and not (m["Desktop"] / "Kanzen.lnk").exists()


@pytest.mark.registry
def test_installing_on_a_computer_without_the_old_app(machine):
    m = machine
    r = m["run"]()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "old" not in r.stdout.lower()
    assert (m["Programs"] / "Kanzen" / "Kanzen.exe").is_file() and not (m["Desktop"] / "Kanzen.lnk").exists()


@pytest.mark.registry
def test_no_build_means_nothing_is_touched(machine):
    m = machine
    old_app = m["Programs"] / "MangaPipeline"
    old_app.mkdir()
    (m["build"] / "Kanzen.exe").unlink()
    r = m["run"]()
    assert r.returncode != 0 and old_app.exists()                           # the old app stays until there is a new one

"""Verify the source updater against small synthetic 2.0.1 installations."""

import json
import zipfile
from pathlib import Path

import pytest

from tools import update_chat


@pytest.fixture
def installed(tmp_path):
    root = tmp_path / "installed"
    data = root / update_chat.DATA
    guard = data / "plugins/dafeiyu_guard/main.py"
    guard.parent.mkdir(parents=True)
    guard.write_text("OWNER = '710002'\nSELF = '710001'\n", encoding="utf8")
    (root / "VERSION").write_text("2.0.1\n", encoding="utf8")
    for name in ("dafeiyu_tasks", "dafeiyu_reply_prefs", "dafeiyu_privacy", "cmd_config", "dafeiyu_voice"):
        (data / f"{name}.json").write_text(json.dumps({"fixture": name}), encoding="utf8")
    (data / "dafeiyu_character.md").write_text("自定义人设", encoding="utf8")
    (data / "data_v4.db").write_bytes(b"fixture")
    (root / "scripts").mkdir()
    (root / "scripts/status.pyw").write_text("# local window", encoding="utf8")
    return root


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_preview_is_read_only_and_update_retains_local_state(installed):
    before = snapshot(installed)
    changes = update_chat.plan(installed)
    assert snapshot(installed) == before
    assert update_chat.DATA / "plugins/dafeiyu_style/tasks.py" in changes
    assert update_chat.DATA / "plugins/dafeiyu_qq_tools/main.py" in changes
    assert all(p.suffix in (".py", ".pyw", ".yaml") for p in changes)
    archive = update_chat.install(installed, changes)
    assert update_chat.plan(installed) == {}
    for path, original in before.items():
        if path not in changes:
            assert (installed / path).read_bytes() == original
    with zipfile.ZipFile(archive) as zf:
        assert set(zf.namelist()) == {"scripts/status.pyw", "new-files.txt"}
        assert zf.read("scripts/status.pyw") == b"# local window"
        assert "dafeiyu_style/tasks.py" in zf.read("new-files.txt").decode()
    plugins = installed / update_chat.DATA / "plugins"
    assert "710002" in (plugins / "dafeiyu_style/main.py").read_text(encoding="utf8")
    assert "710001" in (plugins / "dafeiyu_quota/main.py").read_text(encoding="utf8")
    assert all(b"1000000001" not in item and b"1000000000" not in item
               for path, item in changes.items() if path.name != "setup.py")
    assert b'BOT_PLACEHOLDER = "1000000000"' in (installed / "scripts/setup.py").read_bytes()


def test_write_failure_restores_existing_and_new_files(installed, monkeypatch):
    before = snapshot(installed)
    real_write = update_chat._write

    def fail_once(path, content):
        if path.name == "backup.py":
            raise PermissionError("in use")
        real_write(path, content)

    changes = {Path("scripts/status.pyw"): b"# new", Path("scripts/extra.py"): b"", Path("scripts/backup.py"): b""}
    monkeypatch.setattr(update_chat, "_write", fail_once)
    with pytest.raises(PermissionError):
        update_chat.install(installed, changes)
    assert {p: b for p, b in snapshot(installed).items() if "backups" not in p.parts} == before


@pytest.mark.parametrize("value", ["", "2.0.0", "3.0.0"])
def test_unsupported_package_is_untouched(installed, value):
    (installed / "VERSION").write_text(value, encoding="utf8")
    before = snapshot(installed)
    with pytest.raises(ValueError):
        update_chat.plan(installed)
    assert snapshot(installed) == before


def test_invalid_identity_or_redirected_path_cannot_start_update(installed):
    guard = installed / update_chat.DATA / "plugins/dafeiyu_guard/main.py"
    guard.write_text("OWNER = '710002'\nSELF = '710002'\n", encoding="utf8")
    with pytest.raises(ValueError):
        update_chat.plan(installed)
    with pytest.raises(ValueError):
        update_chat._destination(installed, Path("../outside"))
    assert not (installed / "runtime/backups").exists()


def test_partially_configured_package_is_rejected(installed):
    config = installed / update_chat.DATA / "cmd_config.json"
    config.write_text('{"admins_id":["710003"]}', encoding="utf8")
    before = snapshot(installed)
    with pytest.raises(ValueError, match="不一致"):
        update_chat.plan(installed)
    assert before == snapshot(installed)

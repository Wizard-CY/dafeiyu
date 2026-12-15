"""Build only a miniature synthetic package and inspect its contents."""

import hashlib
import json
import zipfile

import pytest

from tools import build_release, update_chat


def test_staging_excludes_personal_state_and_unlisted_files(tmp_path, monkeypatch):
    package = tmp_path / "clean-package"
    repo = tmp_path / "source"
    data = package / "runtime/AstrBot-4.29.3/data"
    data.mkdir(parents=True)
    for name in ("dafeiyu_tasks.json", "dafeiyu_reply_prefs.json", "dafeiyu_privacy.json",
                 "dafeiyu_sticker_tags.json", "dafeiyu_group_guard_started.json", "dafeiyu_tasks.json.lock",
                 "dafeiyu_private_outbox.json", "dafeiyu_group_memory_1.md", "data_v4.db"):
        (data / name).write_text("private", encoding="utf8")
    (data / "cmd_config.json").write_text("{}", encoding="utf8")
    (data / "dafeiyu_voice.json").write_text('{"enable":true}', encoding="utf8")
    (data / "dafeiyu_quota_config.json").write_text('{"per_user":{"private":7}}', encoding="utf8")
    (data / "stickers").mkdir()
    (data / "stickers/ok.png").write_bytes(b"fixture")
    (data / "stickers/catalog.json").write_text('[{"file":"ok.png"},{"file":"missing.gif"}]', encoding="utf8")
    for folder in (data / "collected_stickers", data / "plugin_data", repo / "assets", package / "data/music_library"):
        folder.mkdir(parents=True)
        (folder / "private.txt").write_bytes(b"private")
    (repo / "assets/persona.md").write_text("public persona", encoding="utf8")
    (repo / "plugins").mkdir()
    (repo / "plugins/dafeiyu_state.py").write_text("# public", encoding="utf8")
    monkeypatch.setattr(build_release, "ROOT", repo)
    output = tmp_path / "stage"
    target = build_release.build(package, output, False, False, False, True)
    assert (target / "data/music_library").is_dir()
    with zipfile.ZipFile(output / build_release.ZIP_NAME) as archive:
        assert archive.testzip() is None
        assert all("private" not in name and b"private" not in archive.read(name) for name in archive.namelist())
        assert archive.read(f"{target.name}/runtime/AstrBot-4.29.3/data/dafeiyu_character.md") == b"public persona"
        assert json.loads(archive.read(f"{target.name}/runtime/AstrBot-4.29.3/data/cmd_config.json")) == {
            "disable_metrics": True,
        }
        base = f"{target.name}/runtime/AstrBot-4.29.3/data"
        assert json.loads(archive.read(f"{base}/dafeiyu_voice.json"))["enable"] is False
        assert json.loads(archive.read(f"{base}/dafeiyu_quota_config.json"))["per_user"] == {}
        assert json.loads(archive.read(f"{base}/stickers/catalog.json")) == [{"file": "ok.png"}]
        assert f"{target.name}/data/music_library/" in archive.namelist()
    digest = hashlib.sha256((output / build_release.ZIP_NAME).read_bytes()).hexdigest()
    assert (output / (build_release.ZIP_NAME + ".sha256")).read_text().strip() == f"{digest}  {build_release.ZIP_NAME}"


@pytest.mark.parametrize("bad", [
    {"admins_id": ["fixture"]},
    {"platform": [{"ws_reverse_token": "fixture"}]},
    {"dashboard": {"totp": {"secret": "fixture"}}},
    {"provider_sources": [{"key": ["fixture"]}]},
])
def test_release_rejects_configured_instances(tmp_path, bad):
    (tmp_path / "cmd_config.json").write_text(json.dumps(bad), encoding="utf8")
    with pytest.raises(SystemExit):
        build_release.check_no_secrets(tmp_path)


def test_small_update_contains_the_full_payload_and_no_runtime(tmp_path):
    target = build_release.build_update(tmp_path)
    path = tmp_path / build_release.UPDATE_NAME
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        files = {name.removeprefix(target.name + "/") for name in archive.namelist()}
        assert all(file.as_posix() in files for file in update_chat.payload().values())
        assert {"更新大肥鱼.cmd", "升级说明.txt", "tools/update_chat.py", "LICENSE"} <= files
        assert not any(file.startswith(("runtime/", "backend/")) for file in files)
    assert path.with_name(path.name + ".sha256").read_text().split()[0] == hashlib.sha256(path.read_bytes()).hexdigest()

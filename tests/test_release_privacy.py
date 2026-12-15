"""Build only a miniature synthetic package and inspect its contents."""

import zipfile

from tools import build_release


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
        assert archive.read(f"{target.name}/runtime/AstrBot-4.29.3/data/cmd_config.json") == b"{}"

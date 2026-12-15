"""Update a stopped DaFeiYu 2.0.1 installation to 2.1.0 without replacing user state."""

import argparse
import json
import os
import re
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET_VERSION = "2.1.0"
DATA = Path("runtime/AstrBot-4.29.3/data")
PLUGINS = {
    "group": ("emotion.py", "helper.py"),
    "music": (),
    "qq_tools": (),
    "quota": (),
    "search": (),
    "stickers": ("tags.py",),
    "style": ("calendar_tools.py", "dialogue.py", "pocket.py", "tasks.py"),
    "voice": (),
}
ACCOUNT = re.compile(r"(?<!\d)100000000[01](?!\d)")
SCRIPTS = ("backup.py", "status.pyw", "setup.py", "start.ps1", "diagnose.ps1", "start.cmd", "setup.cmd")
DOCS = ("README.md", "CHANGELOG.md", "CONTRIBUTING.md", "NOTICE.md", "docs/CHAT.md",
        "docs/CONFIGURATION.md", "docs/INSTALL.md", "docs/PRIVACY.md", "docs/TROUBLESHOOTING.md", "docs/UPGRADE.md")


def payload() -> dict[Path, Path]:
    """Map installation paths to distributable source paths; write VERSION last."""
    files = {DATA / "dafeiyu_state.py": Path("plugins/dafeiyu_state.py")}
    for name, extras in PLUGINS.items():
        for filename in ("main.py", "metadata.yaml", *extras):
            relative = Path("plugins") / ("dafeiyu_" + name) / filename
            files[DATA / relative] = relative
    for filename in SCRIPTS:
        relative = Path("scripts") / filename
        files[relative] = relative
    for filename in (*DOCS, "大肥鱼.cmd", "VERSION"):
        files[Path(filename)] = Path(filename)
    return files


def _destination(root: Path, relative: Path) -> Path:
    """Reject redirected files and Windows junctions in the update path."""
    path = root / relative
    if not path.is_relative_to(root) or path.resolve() != path:
        raise ValueError(f"目标不是普通安装路径，已停止更新：{relative}")
    return path


def plan(root: Path) -> dict[Path, bytes]:
    """Render the source allowlist using the installation's own two identities."""
    root = root.resolve()
    if (ROOT / "VERSION").read_text(encoding="utf-8-sig").strip() != TARGET_VERSION:
        raise ValueError("升级工具与载荷版本不同，请重新解压同一份升级包。")
    if _destination(root, Path("VERSION")).read_text(encoding="utf-8-sig").strip() not in ("2.0.1", TARGET_VERSION):
        raise ValueError("本工具用于 2.0.1 升级至 2.1.0。请指定有 VERSION 和 scripts 的目录。")
    guard = _destination(root, DATA / "plugins/dafeiyu_guard/main.py")
    accounts = dict(re.findall(
        r"""^(OWNER|SELF)\s*=\s*['"]([0-9]{5,12})['"]\s*$""",
        guard.read_text(encoding="utf-8-sig"), re.M,
    ))
    if len(accounts) != 2 or accounts["SELF"] == accounts["OWNER"]:
        raise ValueError("无法区分机器人和主人账号，未改动安装目录。")
    config = _destination(root, DATA / "cmd_config.json")
    if config.is_file():
        settings = json.loads(config.read_text(encoding="utf-8-sig"))
        admins = settings.get("admins_id") if isinstance(settings, dict) else None
        if admins and (not isinstance(admins, list) or accounts["OWNER"] not in map(str, admins)):
            raise ValueError("面板管理员和插件主人不一致。请核对首次配置和安装路径，未改动任何文件。")
    mapping = {"1000000000": accounts["SELF"], "1000000001": accounts["OWNER"]}
    changes = {}
    for relative, source in payload().items():
        target = _destination(root, relative)
        content = (ROOT / source).read_bytes()
        # Only render account placeholders in runtime code. Preserve the BOM
        # for Windows PowerShell 5.1 and leave examples and setup templates intact.
        if relative != Path("scripts/setup.py") and relative.suffix in (".py", ".pyw", ".ps1"):
            content = ACCOUNT.sub(lambda m: mapping[m[0]], content.decode("utf-8")).encode("utf-8")
        if target.suffix in (".py", ".pyw"):
            compile(content, str(relative), "exec")
        if not target.is_file() or target.read_bytes().replace(b"\r\n", b"\n") != content.replace(b"\r\n", b"\n"):
            changes[relative] = content
    return changes


def _write(path: Path, content: bytes) -> None:
    """Replace one file on the same volume, without leaving partial code."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp") as temp:
        staging = Path(temp.name)
        try:
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
        except OSError:
            temp.close()
            staging.unlink(missing_ok=True)
            raise
    try:
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def install(root: Path, changes: dict[Path, bytes]) -> Path:
    """Back up only the replaced code and roll back an interrupted write."""
    root = root.resolve()
    backups = _destination(root, Path("runtime/backups"))
    backups.mkdir(parents=True, exist_ok=True)
    archive = backups / f"chat-before-{datetime.now():%Y%m%d-%H%M%S-%f}.zip"
    previous = {}
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as zf:
        for relative in changes:
            path = _destination(root, relative)
            if path.exists():
                previous[relative] = path.read_bytes()
                zf.writestr(relative.as_posix(), previous[relative])
        added = [rel.as_posix() for rel in changes if rel not in previous]
        zf.writestr("new-files.txt", "\n".join(added))
    print(f"已备份旧文件到 {archive}，其中可能含账号，请仅在本机保存。")
    written = []
    try:
        for relative, content in changes.items():
            path = _destination(root, relative)
            _write(path, content)
            written.append(relative)
            if path.read_bytes() != content:
                raise OSError(f"写入校验失败：{relative}")
    except (OSError, ValueError, KeyboardInterrupt):
        for relative in reversed(written):
            path = _destination(root, relative)
            if relative in previous:
                _write(path, previous[relative])
            elif path.read_bytes() == changes[relative]:
                path.unlink()
        raise
    return archive


def main() -> int:
    parser = argparse.ArgumentParser(description="大肥鱼 2.0.1 → 2.1.0，默认只预览")
    parser.add_argument("package", type=Path, help="2.0.1 解压后的目录")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="关闭聊天程序和托盘后执行更新")
    mode.add_argument("--interactive", action="store_true", help="先预览，再询问是否应用")
    args = parser.parse_args()
    try:
        changes = plan(args.package)
        if not changes:
            print("大肥鱼已是 2.1.0，文件与升级包一致。")
            return 0
        for relative in changes:
            print(relative)
        if args.interactive:
            print(f"已选目录 {args.package.resolve()}，共 {len(changes)} 个文件。")
            print("不改动聊天记录、账号配置、实际人设、语音设置和个人待办。")
            if input("确认已关闭聊天程序和托盘？输入 Y 开始升级，其他输入取消：").strip().upper() != "Y":
                print("已取消，未写入任何文件。")
                return 0
        elif not args.apply:
            print(f"预览完成，涉及 {len(changes)} 个文件，尚未写入。确认已停机后加 --apply 再运行。")
            return 0
        install(args.package, changes)
        print("已升级到 2.1.0。打开原目录中的「大肥鱼.cmd」，已配置的用户可直接选择启动。")
        return 0
    except (OSError, ValueError, SyntaxError, EOFError, zipfile.BadZipFile) as exc:
        print(f"更新未完成，{exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

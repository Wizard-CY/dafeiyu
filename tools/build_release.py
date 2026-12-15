#!/usr/bin/env python3
"""把仓库里的源码和一份完整运行目录组装成发布目录。

示例：
    python tools/build_release.py --runtime "D:/path/to/clean-package" --out dist --zip

它不会下载任何东西；运行时（Python、Node、ffmpeg、NapCat）必须由你提供。
默认不复制 QQ 安装包、listen_music 和任何聊天数据/凭据。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

if __package__:
    from . import update_chat
else:
    import update_chat

ROOT = Path(__file__).resolve().parent.parent
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
ZIP_NAME = f'dafeiyu-{VERSION}-full.zip'
UPDATE_NAME = f'dafeiyu-{VERSION}-update-from-2.0.1.zip'

COPY_ROOTS = ('assets', 'docs', 'LICENSES', 'scripts')
COPY_FILES = (
    'README.md', 'AUTHOR.txt', 'DISCLAIMER.md', 'LICENSE', 'NOTICE.md', 'VERSION',
    'CONTRIBUTING.md', 'SECURITY.md', 'CHANGELOG.md', '.gitignore', '大肥鱼.cmd',
)
IGNORE_NAMES = {
    '__pycache__', '.venv', 'backups', 'logs', 'cookie.json', 'browser_profile',
    'paths.local.ps1', 'data_v4.db', 'memory', 'profiles', 'friend_archive',
    'voice_cache', 'temp', 'dist', 'qr_login.png', 'RELEASING.md',
    'dafeiyu_tasks.json', 'dafeiyu_reply_prefs.json', 'dafeiyu_privacy.json',
    'dafeiyu_sticker_tags.json', 'dafeiyu_group_guard_started.json',
    'dafeiyu_private_outbox.json', 'dafeiyu_friends.json', 'dafeiyu_quota.json',
    'dafeiyu_group_memory.db', 'dafeiyu_group_memory.md', 'dafeiyu_groups.json',
    'dafeiyu_group_limits.json', 'dafeiyu_group_settings.json', 'dafeiyu_group_controls.json',
    'dafeiyu_group_counts.json', 'dafeiyu_memory.md', 'dafeiyu_pending_friends.json',
    'collected_stickers', 'plugin_data', 'qqnt.json.bak-20261109',
}
IGNORE_SUFFIXES = ('.pyc', '.pyo', '.log', '.tmp', '.part', '.partial', '.json.lock')
PUBLIC_ASSETS = (
    'README.md', 'icon.ico', 'persona.md', 'social-preview.png',
    'screenshots/chat.png', 'screenshots/status.png',
)
TEMPLATE_FILES = {
    'cmd_config.json', 'dashboard.zip', 'dafeiyu_voice.json', 'dafeiyu_quota_config.json',
    'dafeiyu_reconnect.json', 'diary_library', 'stickers', 't2i_templates',
    'mcp_server.json', 'skills.json',
}


def ignore(dirname: str, names: list[str]) -> set[str]:
    """shutil.copytree ignore callback."""
    skipped: set[str] = set()
    directory = Path(dirname)
    if directory.name == 'data' and directory.parent.name == 'AstrBot-4.29.3':
        # Plugin code comes from this checkout, never the build machine.
        skipped.update(set(names) - TEMPLATE_FILES)
    if directory.name == 'config' and directory.parent.name == 'napcat-shell':
        skipped.update(set(names) - {'onebot11.example.json'})
    for name in names:
        if name in IGNORE_NAMES:
            skipped.add(name)
        elif name.endswith(IGNORE_SUFFIXES):
            skipped.add(name)
        elif name.startswith(('data_v4.db', 'dafeiyu_group_memory')):
            skipped.add(name)
    return skipped


def copy_tree(src: Path, dst: Path) -> None:
    """Copy a directory, skipping runtime state and caches."""
    if not src.is_dir():
        return
    shutil.copytree(src, dst, ignore=ignore, dirs_exist_ok=True)


def copy_file(src: Path, dst: Path) -> None:
    """Copy a file if it exists."""
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def check_no_secrets(root: Path) -> None:
    """Abort if common credential patterns show up in configs."""
    problems: list[str] = []
    for path in sorted(root.rglob('*')):
        if not path.is_file() or path.suffix.lower() not in {'.json', '.yaml', '.yml', '.md'}:
            continue
        if 'runtime/python' in path.as_posix() or 'node_modules' in path.as_posix():
            continue
        try:
            text = path.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        if re.search(r'sk-[A-Za-z0-9]{16,}', text):
            problems.append(f'{path.relative_to(root)}: 疑似 API Key')
        if path.name == 'cmd_config.json':
            try:
                data = json.loads(text)
            except ValueError:
                problems.append(f'{path.relative_to(root)}: 无效配置')
                continue
            if data.get('admins_id'):
                problems.append(f'{path.relative_to(root)}: 已配置管理员')
            if any(p.get('ws_reverse_token') for p in data.get('platform') or []):
                problems.append(f'{path.relative_to(root)}: 已配置 OneBot token')
            dashboard = data.get('dashboard') or {}
            if (dashboard.get('totp') or {}).get('secret'):
                problems.append(f'{path.relative_to(root)}: 已配置动态口令')
            for key in ('password', 'pbkdf2_password', 'jwt_secret'):
                if dashboard.get(key):
                    problems.append(f'{path.relative_to(root)}: dashboard.{key} 非空')
            for source in data.get('provider_sources') or []:
                if source.get('key'):
                    problems.append(f'{path.relative_to(root)}: provider_sources 里有 Key')
    if problems:
        print('发现疑似密钥/密码，已停止：', file=sys.stderr)
        for item in problems:
            print('  ' + item, file=sys.stderr)
        raise SystemExit(2)


def initialize_public_data(data: Path) -> None:
    """Create empty local state, preserve packaged resources and trim stale entries."""
    data.mkdir(parents=True, exist_ok=True)
    templates = {
        'dafeiyu_groups.json': {},
        'dafeiyu_group_controls.json': {},
        'dafeiyu_group_limits.json': {'default_daily': 120, 'per_group': {}},
        'dafeiyu_group_settings.json': {
            'defaults': {'reply_desire': 100, 'sticker_rate': 100, 'voice_rate': 100},
            'per_group': {},
        },
        'dafeiyu_friend_whitelist.json': {'1000000001': {'name': '主人', 'at': ''}},
    }
    for name, field, value in (
        ('cmd_config.json', 'disable_metrics', True),
        ('dafeiyu_voice.json', 'enable', False),
        ('dafeiyu_quota_config.json', 'per_user', {}),
    ):
        path = data / name
        if path.is_file():
            obj = json.loads(path.read_text(encoding='utf-8-sig'))
            obj[field] = value
            templates[name] = obj
    catalog = data / 'stickers/catalog.json'
    if catalog.is_file():
        items = json.loads(catalog.read_text(encoding='utf-8-sig'))
        valid = [entry for entry in items
                 if isinstance(entry.get('file'), str)
                 and Path(entry['file']).name == entry['file']
                 and (catalog.parent / entry['file']).is_file()]
        if not valid and items:
            raise ValueError('找不到内置表情文件，已停止打包。')
        templates['stickers/catalog.json'] = valid
    for name, obj in templates.items():
        (data / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    (data / 'collected_stickers/大肥鱼表情包').mkdir(parents=True, exist_ok=True)


def archive_tree(target: Path, archive: Path) -> None:
    """Write the Windows bundle and a portable SHA-256 checksum."""
    partial = archive.with_suffix('.zip.partial')
    with zipfile.ZipFile(partial, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(target.rglob('*')):
            if path.is_file() or (path.is_dir() and not any(path.iterdir())):
                zf.write(path, Path(target.name) / path.relative_to(target))
    with partial.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    partial.replace(archive)
    archive.with_name(archive.name + '.sha256').write_text(
        f'{digest}  {archive.name}\n', encoding='ascii', newline='\n',
    )
    print(f'zip:    {archive}')
    print(f'sha256: {digest}')


def build_update(out: Path) -> Path:
    """Create a small code-only updater, with no bundled interpreter or account data."""
    if update_chat.TARGET_VERSION != VERSION:
        raise ValueError('升级工具和仓库版本不一致。')
    target = out / UPDATE_NAME.removesuffix('.zip')
    target.mkdir(parents=True, exist_ok=False)
    for item in (*update_chat.payload().values(), Path('LICENSE'), Path('SECURITY.md'), Path('tools/update_chat.py')):
        if not (ROOT / item).is_file():
            raise FileNotFoundError(item)
        copy_file(ROOT / item, target / item)
    copy_file(ROOT / 'tools/更新大肥鱼.cmd', target / '更新大肥鱼.cmd')
    (target / '升级说明.txt').write_text(
        '大肥鱼 2.0.1 → 2.1.0 离线升级包\r\n\r\n'
        '新用户请下载文件名含 full 的完整包。\r\n'
        '1. 先关闭旧版聊天程序和托盘窗口，备份需要的资料。\r\n'
        '2. 把本升级包解压到另一个文件夹，双击「更新大肥鱼.cmd」。\r\n'
        '3. 将旧版根目录拖到窗口，按回车预览。核对目录后输入 Y 执行更新。\r\n'
        '4. 打开旧目录里的「大肥鱼.cmd」，按 2 启动，无需重新配置。\r\n'
        '请勿把整个升级包直接覆盖到旧目录。回退方法见 docs\\CHAT.md。\r\n',
        encoding='utf-8-sig', newline='',
    )
    check_no_secrets(target)
    archive_tree(target, out / UPDATE_NAME)
    return target


def build(runtime: Path, out: Path, force: bool, with_qq: bool, with_listen_music: bool, make_zip: bool) -> Path:
    """Assemble the release directory and optionally zip it."""
    target = out / f'dafeiyu-{VERSION}'
    if target.exists():
        if not force:
            raise SystemExit(f'{target} 已存在；加 --force 才覆盖')
        shutil.rmtree(target)
    target.mkdir(parents=True)

    # 1) runtime and backend from the clean package
    copy_tree(runtime / 'runtime', target / 'runtime')
    copy_tree(runtime / 'backend', target / 'backend')
    initialize_public_data(target / 'runtime/AstrBot-4.29.3/data')
    # Keep a fresh library directory. Never distribute a maintainer's downloads.
    (target / 'data' / 'music_library').mkdir(parents=True, exist_ok=True)

    # 2) repo-owned files win over the runtime's copies
    for name in COPY_ROOTS:
        if name == 'assets':
            for item in PUBLIC_ASSETS:
                copy_file(ROOT / name / item, target / name / item)
        else:
            copy_tree(ROOT / name, target / name)
    copy_file(ROOT / 'assets' / 'persona.md', target / 'runtime' / 'AstrBot-4.29.3' / 'data' / 'dafeiyu_character.md')
    for name in COPY_FILES:
        copy_file(ROOT / name, target / name)

    # 3) plugin source
    plugins_dst = target / 'runtime' / 'AstrBot-4.29.3' / 'data' / 'plugins'
    plugins_dst.mkdir(parents=True, exist_ok=True)
    for plugin in sorted((ROOT / 'plugins').glob('dafeiyu_*')):
        if plugin.is_dir():
            shutil.copytree(plugin, plugins_dst / plugin.name, ignore=ignore, dirs_exist_ok=True)

    # 2.0.1 起默认不发 listen_music：上游未声明许可证；B 站兜底需自己装。
    listen_music = plugins_dst / 'astrbot_plugin_listen_music'
    if with_listen_music:
        copy_tree(runtime / 'runtime/AstrBot-4.29.3/data/plugins/astrbot_plugin_listen_music', listen_music)
    copy_file(ROOT / 'plugins' / 'dafeiyu_state.py',
              target / 'runtime' / 'AstrBot-4.29.3' / 'data' / 'dafeiyu_state.py')

    # 4) QQ installer: opt-in only, and never from the repo
    installer = target / 'runtime' / 'installer'
    if with_qq and (runtime / 'runtime' / 'installer').is_dir():
        copy_tree(runtime / 'runtime' / 'installer', installer)
    elif installer.exists():
        shutil.rmtree(installer)

    check_no_secrets(target)
    print(f'staged: {target}')
    if not (target / 'runtime' / 'AstrBot-4.29.3' / 'main.py').is_file():
        print('提醒：runtime/AstrBot-4.29.3 不完整，确认 --runtime 指向了完整包。')

    if make_zip:
        archive_tree(target, out / ZIP_NAME)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description='组装大肥鱼发布目录')
    parser.add_argument('--runtime', type=Path, required=True, help='干净的完整运行目录（含 runtime/、backend/）')
    parser.add_argument('--out', type=Path, default=ROOT / 'dist', help='输出目录')
    parser.add_argument('--force', action='store_true', help='目标已存在时覆盖')
    parser.add_argument('--with-qq-installer', action='store_true', help='把 QQ 9.9.36 安装包也打进去')
    parser.add_argument('--with-listen-music', action='store_true', help='把未声明许可证的 listen_music 也打进去（不建议）')
    parser.add_argument('--zip', action='store_true', help='同时生成 zip 和 sha256')
    parser.add_argument('--update', action='store_true', help='另生成 2.0.1 离线升级包和校验文件')
    args = parser.parse_args()

    runtime = args.runtime.resolve()
    if not runtime.is_dir():
        print(f'运行目录不存在：{runtime}', file=sys.stderr)
        return 1
    build(runtime, args.out.resolve(), args.force, args.with_qq_installer, args.with_listen_music, args.zip)
    if args.update:
        build_update(args.out.resolve())
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

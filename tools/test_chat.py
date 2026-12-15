"""Exercise the public plugins with isolated state and synthetic OneBot events."""

import os
import shutil
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
FRAMEWORK = ROOT / "runtime" / "AstrBot-4.29.3"
_CONNECT = socket.socket.connect


def _loopback_only(sock, address):
    """Windows implements the asyncio wake-up pipe using a local socket pair."""
    if not isinstance(address, tuple) or address[0] not in {"127.0.0.1", "::1"}:
        raise AssertionError("Unexpected network access")
    return _CONNECT(sock, address)


def main() -> int:
    """Run in a scratch package so an existing QQ installation is never imported."""
    if not (FRAMEWORK / "astrbot" / "__init__.py").is_file():
        raise SystemExit("请在完整源码仓库内运行。")
    with tempfile.TemporaryDirectory(prefix="dfy-public-chat-") as work:
        root = Path(work)
        data = root / "data"
        data.mkdir()
        (data / "__init__.py").touch()
        (data / "plugins").mkdir()
        for plugin in (ROOT / "plugins").glob("dafeiyu_*"):
            if plugin.is_dir():
                dest = data / "plugins" / plugin.name
                dest.mkdir()
                for source in plugin.glob("*.py"):
                    shutil.copyfile(source, dest / source.name)
        shutil.copyfile(ROOT / "plugins" / "dafeiyu_state.py", data / "dafeiyu_state.py")
        sys.path[:0] = [str(root), str(FRAMEWORK)]
        with (
            patch.dict(os.environ, {"ASTRBOT_ROOT": work, "ASTRBOT_DISABLE_METRICS": "1"}),
            patch.object(socket.socket, "connect", _loopback_only),
            patch("astrbot.core.platform.astr_message_event.Metric.upload", new_callable=AsyncMock),
        ):
            suite = unittest.defaultTestLoader.discover(str(ROOT / "tests" / "chat"), pattern="case_*.py")
            if not suite.countTestCases():
                raise SystemExit("未找到聊天用例。")
            result = unittest.TextTestRunner(verbosity=1).run(suite)
            return int(not result.wasSuccessful())


if __name__ == "__main__":
    raise SystemExit(main())

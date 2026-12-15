"""Check the Windows control center without touching QQ or the clipboard."""

import runpy
import shutil
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Windows tray control center")
def test_chat_buttons_and_small_cards(tmp_path, monkeypatch):
    tk = pytest.importorskip("tkinter")
    pytest.importorskip("PIL.ImageTk")
    source = Path(__file__).resolve().parents[1]
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for file in ("status.pyw", "大肥鱼.ico"):
        shutil.copyfile(source / "scripts" / file, scripts / file)
    data = tmp_path / "runtime/AstrBot-4.29.3/data"
    data.mkdir(parents=True)
    shutil.copyfile(source / "plugins/dafeiyu_state.py", data / "dafeiyu_state.py")
    monkeypatch.setattr(sys, "path", sys.path.copy())
    module = runpy.run_path(str(scripts / "status.pyw"))
    window = tk.Tk()
    window.attributes("-alpha", 0.0)
    window.report_callback_exception = Mock()
    try:
        app = Mock(is_mirror=False)
        panel = module["OverviewPage"](app, window)
        panel.pack(fill="both", expand=True)
        panel.clipboard_append = Mock()
        panel.clipboard_clear = Mock()
        for height in range(30, 45):
            assert module["card_photo"](270, height, accent="#2DD4BF").size == (270, height)
        for width in (780, 460):
            window.geometry(f"{width}x650")
            window.update()
            shortcuts = [
                (button, flow)
                for flow in panel.actions.body.winfo_children()
                if isinstance(flow, module["ActionFlow"])
                for button, _ in flow.buttons
                if button.text in ("大肥鱼菜单", "我的待办", "聊天偏好", "来玩猜数字")
            ]
            assert len(shortcuts) == 4
            for button, flow in shortcuts:
                assert button.winfo_width() > 50
                assert button.winfo_x() + button.winfo_width() <= flow.winfo_width()
                button.command()
                panel.clipboard_append.assert_called_with(button.text)
        assert panel.clipboard_append.call_count == panel.clipboard_clear.call_count == 8
        window.report_callback_exception.assert_not_called()
        app.start.assert_not_called()
        app.stop.assert_not_called()
    finally:
        window.destroy()

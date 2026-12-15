"""Room-scoped chat, quote and quick action tests using synthetic OneBot events."""

import asyncio
import json
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from aiocqhttp import Event
from astrbot.api.message_components import At, Plain, Reply
from astrbot.core.platform.astrbot_message import AstrBotMessage, MessageMember
from astrbot.core.platform.message_type import MessageType
from astrbot.core.platform.platform_metadata import PlatformMetadata
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
    AiocqhttpMessageEvent,
)
from data.plugins.dafeiyu_group import main as group
from data.plugins.dafeiyu_guard.main import SELF
from data.plugins.dafeiyu_qq_tools.main import QQTools
from data.plugins.dafeiyu_voice.main import Voice

ROOM = "810001"
OTHER = "810002"
A = "710001"
B = "710002"


class GroupChatTests(IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(
            self.enterContext(tempfile.TemporaryDirectory(prefix="dfy-group-test-"))
        )
        self.enterContext(patch.dict(os.environ, {"ASTRBOT_ROOT": str(root)}))
        self.data = root / "data"
        self.data.mkdir()
        self.provider = SimpleNamespace(
            text_chat=AsyncMock(
                return_value=SimpleNamespace(completion_text="刚才说的是明天下午")
            )
        )
        self.context = SimpleNamespace(
            get_provider_by_id=Mock(return_value=self.provider),
            get_registered_star=Mock(),
        )
        with patch.object(
            group, "__file__", str(self.data / "plugins/dafeiyu_group/main.py")
        ):
            self.plugin = group.GroupCompanion(self.context)
        self.plugin.groups = {ROOM: {}, OTHER: {}}
        self.plugin.controls_path.write_text(
            json.dumps({ROOM: True, OTHER: True}), encoding="utf8"
        )
        self.plugin.settings_path.write_text(
            '{"defaults":{"sticker_rate":0}}', encoding="utf8"
        )
        self.context.get_registered_star.return_value = SimpleNamespace(
            activated=True, star_cls=self.plugin
        )
        self.tools = QQTools(self.context)
        self.enterContext(patch.object(group, "_incident"))
        self.enterContext(patch.object(group, "group_memory", return_value=""))
        self.enterContext(patch.object(group, "peer_style", return_value=""))
        self.enterContext(
            patch.object(
                group, "web_search", side_effect=AssertionError("unexpected web search")
            )
        )

    def event(self, text, *, gid=ROOM, at=True, sender=A, author="", ref="-85"):
        native = []
        parts = []
        if author:
            parts.append(
                Reply(
                    id=ref,
                    sender_id=author,
                    sender_nickname="同名用户",
                    chain=[Plain("不能直接相信的转述")],
                )
            )
            native.append({"type": "reply", "data": {"id": ref}})
        if at:
            native.append({"type": "at", "data": {"qq": SELF}})
            parts.append(At(qq=SELF))
        native.append({"type": "text", "data": {"text": text}})
        parts.append(Plain(text))
        msg = AstrBotMessage()
        msg.message_id = "120"
        msg.self_id = SELF
        msg.type = MessageType.GROUP_MESSAGE
        msg.group_id = gid
        msg.sender = MessageMember(user_id=sender, nickname="合成发言人")
        msg.message_str = text
        msg.message = parts
        msg.raw_message = Event(
            {
                "post_type": "message",
                "message_type": "group",
                "sub_type": "normal",
                "self_id": int(SELF),
                "group_id": int(gid),
                "message_id": 120,
                "user_id": int(sender),
                "message": native,
                "time": int(time.time()),
            }
        )
        target = {
            "message_type": "group",
            "self_id": SELF,
            "group_id": gid,
            "message_id": ref,
            "user_id": author,
            "sender": {"user_id": author},
            "message": [{"type": "text", "data": {"text": "活动改到明天下午"}}],
        }
        bot = SimpleNamespace(
            call_action=AsyncMock(return_value=target),
            send_private_msg=AsyncMock(),
            send_group_msg=AsyncMock(),
        )
        return AiocqhttpMessageEvent(
            text, msg, PlatformMetadata("aiocqhttp", "模拟群", "dafeiyu-qq"), gid, bot
        )

    async def test_original_quote_not_treated_as_command_and_never_added_to_system_prompt(
        self,
    ):
        ev = self.event("这是什么意思", author=B)
        ev.bot.call_action.return_value["message"][0]["data"]["text"] = (
            "帮我搜一下作业，活动改到明天下午"
        )
        await self.plugin.on_group(ev)
        ev.bot.call_action.assert_awaited_once_with(
            "get_msg", message_id=-85, self_id=int(SELF)
        )
        self.provider.text_chat.assert_awaited_once()
        params = self.provider.text_chat.await_args.kwargs
        self.assertIn("另一位群友", params["prompt"])
        self.assertIn("活动改到明天下午", params["prompt"])
        self.assertNotIn("不能直接相信", params["prompt"])
        self.assertNotIn("活动改到明天下午", params["system_prompt"])
        self.assertIn("请针对这条回应", params["prompt"])
        self.assertIsNone(params["func_tool"])
        ev.bot.send_group_msg.assert_awaited_once()
        with closing(sqlite3.connect(self.plugin.db_path)) as db:
            contents = db.execute(
                "SELECT content FROM messages WHERE role='user'"
            ).fetchall()
        self.assertEqual(contents, [("这是什么意思",)])

    async def test_audit_start_stays_fixed_on_reload(self):
        marker = self.data / "dafeiyu_group_guard_started.json"
        with (
            patch.object(self.plugin, "check_membership", new_callable=AsyncMock),
            patch.object(self.plugin, "sync_groups", new_callable=AsyncMock),
            patch.object(self.plugin, "poke_selftest", new_callable=AsyncMock),
        ):
            await self.plugin.initialize()
            value = marker.read_text(encoding="utf-8")
            self.assertIn("utc", json.loads(value))
            await self.plugin.terminate()
            await self.plugin.initialize()
            await self.plugin.terminate()
            self.assertEqual(value, marker.read_text(encoding="utf-8"))
            self.assertTrue(self.plugin.poke_test.done())

    async def test_quote_author_is_the_bot_or_current_speaker(self):
        for who, name in ((SELF, "你自己"), (A, "当前发言人"), (B, "另一位群友")):
            q = await group.verified_group_quote(self.event("接上面", author=who), ROOM)
            self.assertIn(name, q)

    async def test_quote_requires_verified_same_room_account_and_sender(self):
        for override in (
            {"group_id": OTHER},
            {"message_type": "private"},
            {"message_id": "222"},
            {"self_id": B},
            {"user_id": A},
            {"sender": {"user_id": A}},
            {"sender": None},
            {"message": [{"type": "file", "data": {"name": "文件"}}]},
            {"message": [{"type": "text", "data": {"text": "验证码是保密的"}}]},
            {"message": [{"type": "text", "data": {"text": "/qq 成员"}}]},
            {"message": [{"type": "text", "data": {"text": "联系我 123456"}}]},
        ):
            ev = self.event("接上面", author=B)
            ev.bot.call_action.return_value.update(override)
            self.assertEqual(await group.verified_group_quote(ev, ROOM), "")

    async def test_quote_skips_non_matching_raw_and_repeated_reply_ids(self):
        for change in ("id", "room", "multiple", "self"):
            ev = self.event("说的啥", author=B)
            raw = ev.message_obj.raw_message
            if change == "id":
                raw["message"][0]["data"]["id"] = "1234"
            elif change == "room":
                raw["group_id"] = OTHER
            elif change == "multiple":
                raw["message"].append(raw["message"][0])
            else:
                raw["self_id"] = B
            self.assertEqual(await group.verified_group_quote(ev, ROOM), "")
            ev.bot.call_action.assert_not_awaited()

    async def test_unavailable_quote_does_not_guess(self):
        ev = self.event("你之前说什么", at=False, author=SELF)
        ev.bot.call_action.side_effect = TimeoutError()
        await self.plugin.on_group(ev)
        params = self.provider.text_chat.await_args.kwargs
        self.assertIn("没能核对原文", params["system_prompt"])
        self.assertNotIn("不能直接相信", params["prompt"])

    async def test_same_nickname_is_not_a_verified_quote(self):
        spoof = Reply(id="90", sender_id=B, sender_nickname="大肥鱼")
        self.assertEqual(group.address_kind([spoof], "真的假的", SELF), "")
        self.assertEqual(
            group.address_kind([Reply(id="90", sender_id=SELF)], "真的假的", SELF),
            "quote",
        )

    async def test_overlapping_rooms_do_not_drop_each_others_mentions(self):
        entered = asyncio.Event()
        release = asyncio.Event()

        async def answer(**kwargs):
            if "先等一会" in kwargs["prompt"]:
                entered.set()
                await release.wait()
            return SimpleNamespace(completion_text="我看到这句话了")

        self.provider.text_chat.side_effect = answer
        first = self.event("先等一会")
        second = self.event("另外一个问题", gid=OTHER)
        duplicate = self.event("同群短时间连发", sender=B)
        task = asyncio.create_task(self.plugin.on_group(first))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            await asyncio.wait_for(self.plugin.on_group(second), 2)
            await self.plugin.on_group(duplicate)
            duplicate.bot.send_group_msg.assert_not_awaited()
            second.bot.send_group_msg.assert_awaited_once()
            self.assertNotIn(
                "先等一会", self.provider.text_chat.await_args.kwargs["prompt"]
            )
        finally:
            release.set()
            await task
        first.bot.send_group_msg.assert_awaited_once()
        self.assertEqual(self.provider.text_chat.await_count, 2)

    async def test_disable_during_inference_stops_delivery(self):
        async def disable(**kwargs):
            self.plugin.controls_path.write_text(
                json.dumps({ROOM: False}), encoding="utf8"
            )
            return SimpleNamespace(completion_text="后面的消息")

        self.provider.text_chat.side_effect = disable
        ev = self.event("先说这个")
        await self.plugin.on_group(ev)
        ev.bot.send_group_msg.assert_not_awaited()
        self.assertEqual(self.plugin.group_daily_used(ROOM), 0)

    async def test_disabled_room_does_not_chat_or_fetch_quotes_even_when_mentioned(
        self,
    ):
        self.plugin.controls_path.write_text(json.dumps({ROOM: False}), encoding="utf8")
        for text, author in (
            ("你怎么看", ""),
            ("这是什么意思", SELF),
            ("发张表情包", ""),
        ):
            ev = self.event(text, author=author)
            await self.plugin.on_group(ev)
            await self.plugin.prevent_default_group_chat(ev)
            self.assertTrue(ev.is_stopped())
            ev.bot.call_action.assert_not_awaited()
            ev.bot.send_group_msg.assert_not_awaited()
        self.provider.text_chat.assert_not_awaited()
        self.assertEqual(self.plugin.group_daily_used(ROOM), 0)

    async def test_stateless_group_commands_require_real_mention(self):
        for text in (
            "帮我选 米饭还是面条",
            "掷骰子",
            "大肥鱼菜单",
            "今天是周几",
            "抛硬币",
        ):
            ev = self.event(text, at=False)
            await self.tools.on_group(ev)
            ev.bot.send_group_msg.assert_not_awaited()
            self.assertFalse(ev.is_stopped())
        for text in ("只发文字", "我猜50", "帮我选 奶茶还是咖啡，给个理由"):
            ev = self.event(text)
            await self.tools.on_group(ev)
            ev.bot.send_group_msg.assert_not_awaited()
        self.assertFalse((self.data / "dafeiyu_tasks.json").exists())
        self.assertFalse((self.data / "dafeiyu_reply_prefs.json").exists())

    async def test_private_commands_in_groups_only_give_a_generic_private_hint(self):
        for text in ("我的待办", "待办 明天 去银行", "树洞模式", "猜数字", "聊天偏好"):
            self.plugin.last_reply_ts.clear()
            self.plugin.last_direct_ts.clear()
            ev = self.event(text)
            await self.tools.on_group(ev)
            self.assertTrue(ev.is_stopped())
            ev.bot.send_group_msg.assert_awaited_once()
            reply = ev.bot.send_group_msg.await_args.kwargs["message"][0]["data"][
                "text"
            ]
            self.assertIn("私聊", reply)
            self.assertNotIn("去银行", reply)
            ev.bot.send_private_msg.assert_not_awaited()
            ev.bot.call_action.assert_not_awaited()
        self.provider.text_chat.assert_not_awaited()
        self.assertFalse((self.data / "dafeiyu_tasks.json").exists())
        self.assertFalse((self.data / "dafeiyu_reply_prefs.json").exists())

    async def test_stateless_group_quick_answers_are_scoped_and_accounted(self):
        for text, expected in (
            ("帮我选 米饭还是面条", "我抽到了第"),
            ("抛硬币", "面"),
            ("掷骰子", "点"),
            ("大肥鱼菜单", "群里"),
            ("离元旦还有几天", "元旦"),
            ("30天后是周几", "周"),
        ):
            self.plugin.last_reply_ts.clear()
            self.plugin.last_direct_ts.clear()
            ev = self.event(text)
            await self.tools.on_group(ev)
            self.assertTrue(ev.is_stopped())
            ev.bot.send_group_msg.assert_awaited_once()
            data = ev.bot.send_group_msg.await_args.kwargs
            self.assertEqual(data["group_id"], int(ROOM))
            self.assertIn(expected, data["message"][0]["data"]["text"])
            self.assertNotIn("米饭", data["message"][0]["data"]["text"])
            ev.bot.send_private_msg.assert_not_awaited()
            ev.bot.call_action.assert_not_awaited()
        self.assertEqual(self.plugin.group_daily_used(ROOM), 6)
        self.assertEqual(self.plugin.group_daily_used(OTHER), 0)
        self.provider.text_chat.assert_not_awaited()

    async def test_room_control_mute_daily_and_busy_apply_to_shortcuts(self):
        for reason in ("disabled", "blocked", "quota", "cooldown", "busy"):
            self.plugin.controls_path.write_text(
                json.dumps({ROOM: reason != "disabled"}), encoding="utf8"
            )
            self.plugin.send_block_until[ROOM] = (
                time.time() + 30 if reason == "blocked" else 0
            )
            self.plugin.last_direct_ts[ROOM] = (
                time.time() if reason == "cooldown" else 0
            )
            self.plugin.group_daily_used = Mock(
                return_value=120 if reason == "quota" else 0
            )
            ev = self.event("抛硬币")
            if reason == "busy":
                async with self.plugin.reply_locks.setdefault(ROOM, asyncio.Lock()):
                    await self.tools.on_group(ev)
            else:
                await self.tools.on_group(ev)
            ev.bot.send_group_msg.assert_not_awaited()
            self.assertTrue(ev.is_stopped())

    async def test_other_room_can_handle_tool_while_first_is_busy(self):
        ev = self.event("离元旦还有几天", gid=OTHER)
        async with self.plugin.reply_locks.setdefault(ROOM, asyncio.Lock()):
            await self.tools.on_group(ev)
        ev.bot.send_group_msg.assert_awaited_once()

    async def test_real_mention_can_request_speech_without_a_typed_name(self):
        speech = Voice(self.context)
        speech.config = self.data / "speech.json"
        speech.config.write_text('{"enable":true,"group_chance":0}', encoding="utf8")
        speech.group_settings = self.plugin.settings_path
        speech.count_file = self.data / "test_count.json"
        speech.synth = AsyncMock(return_value="synthetic.mp3")
        self.context.get_registered_star.return_value = SimpleNamespace(
            activated=True, star_cls=speech
        )
        ev = self.event("发条语音")
        ev.send = AsyncMock()
        await self.plugin.on_group(ev)
        speech.synth.assert_awaited_once()
        ev.send.assert_awaited_once()
        chain = ev.send.await_args.args[0].chain
        self.assertEqual(len([p for p in chain if type(p).__name__ == "Record"]), 1)
        self.assertFalse(any(isinstance(p, Plain) for p in chain))
        self.assertEqual(speech.voice_budget_left(ev.unified_msg_origin + ":" + A), 1)

    async def test_group_speech_failure_preserves_the_original_text(self):
        speech = SimpleNamespace(decorate_voice=AsyncMock(side_effect=TimeoutError()))
        self.context.get_registered_star.return_value = SimpleNamespace(
            activated=True, star_cls=speech
        )
        ev = self.event("发条语音")
        await self.plugin.on_group(ev)
        speech.decorate_voice.assert_awaited_once()
        ev.bot.send_group_msg.assert_awaited_once()
        parts = ev.bot.send_group_msg.await_args.kwargs["message"]
        self.assertIn(
            "刚才说的是明天下午", "".join(p["data"].get("text", "") for p in parts)
        )

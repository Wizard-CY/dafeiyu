"""Native QQ private command tests. Every receipt and account is synthetic."""

import asyncio
import json
import os
import tempfile
import time
from dataclasses import replace
from datetime import date
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from aiocqhttp import Event
from astrbot.api.message_components import Plain, Reply
from astrbot.core.pipeline.process_stage.method.star_request import StarRequestSubStage
from astrbot.core.platform.astrbot_message import AstrBotMessage, MessageMember
from astrbot.core.platform.message_type import MessageType
from astrbot.core.platform.platform_metadata import PlatformMetadata
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
    AiocqhttpMessageEvent,
)
from astrbot.core.star.star_handler import EventType, star_handlers_registry
from data.plugins.dafeiyu_guard.main import OWNER, SELF, Guard
from data.plugins.dafeiyu_lock.main import PersonaLock
from data.plugins.dafeiyu_music.main import Music
from data.plugins.dafeiyu_quota import main as quota_module
from data.plugins.dafeiyu_style import calendar_tools, pocket, tasks
from data.plugins.dafeiyu_style.main import Style

A, B = "70001001", "70001002"
TODAY = date(2026, 12, 15)


class CalendarTests(TestCase):
    def test_day_boundaries_and_leap_year(self):
        for text, expected in (
            ("元旦", "2027-01-01"),
            ("昨天", "2026-12-14"),
            ("前天", "2026-12-13"),
            ("上周日", "2026-12-13"),
            ("上上星期一", "2026-11-30"),
            ("下周一", "2026-12-21"),
            ("这周一", "2026-12-14"),
            ("下下周天", "2027-01-03"),
            ("星期三", "2026-12-16"),
            ("周一", "2026-12-21"),
            ("10月30日", "2027-10-30"),
            ("大后天", "2026-12-18"),
            ("今天", "2026-12-15"),
            ("明天", "2026-12-16"),
            ("2月29日", "2028-02-29"),
            ("2024年2月29日", "2024-02-29"),
            ("30天后", "2027-01-14"),
            ("7天前", "2026-12-08"),
            ("2026/12/1", "2026-12-01"),
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    calendar_tools.parse_day(text, TODAY).isoformat(), expected
                )
        self.assertEqual(
            calendar_tools.parse_day("2月29日", date(2096, 3, 1)), date(2104, 2, 29)
        )

    def test_invalid_dates_stay_invalid(self):
        for token in (
            "2月30日",
            "2027-02-29",
            "2026年13月2日",
            "下周八",
            "0月0日",
            "20-01-01",
            "2027/12-24",
        ):
            with self.subTest(token=token), self.assertRaises(ValueError):
                calendar_tools.parse_day(token, TODAY)

    def test_direct_date_questions(self):
        for question, expected in (
            ("离元旦还有几天", "17 天"),
            ("距离2027-01-01还剩多少天？", "17 天"),
            ("还有多少天到元旦", "17 天"),
            ("离你生日还有多少天", "10月30日"),
            ("30天后是周几", "周四"),
            ("今天是几月几号", "12月15日"),
            ("2027年2月29日是星期几", "对不上日历"),
            ("从12月31日到1月1日有几天", "相差 1 天"),
            ("倒计时 2026-12-14", "过去 1 天"),
            ("从2024-02-28到2024-03-01相差几天", "相差 2 天"),
            ("到今天还有几天", "就是今天"),
            ("还有几天就到元旦了", "17 天"),
            ("距国庆已经过去几天", "过去 75 天"),
            ("元旦过去多少天了", "过去 348 天"),
        ):
            with self.subTest(text=question):
                self.assertIn(expected, calendar_tools.calendar_answer(question, TODAY))

    def test_interval_uses_the_correct_reference_day(self):
        for question, expected in (
            ("从2025年12月15日到今天有几天", "2025-12-15 到 2026-12-15，相差 365 天"),
            ("从昨天到明天有几天", "相差 2 天"),
            ("从3天前到5天后相差几天", "相差 8 天"),
            ("从12月1日到今天有几天", "2026-12-01 到 2026-12-15，相差 14 天"),
            ("从上周二到这周五有几天", "相差 10 天"),
            ("从下周二到下周五有几天", "相差 3 天"),
            ("从12月31日到2023年1月1日有几天", "2022-12-31 到 2023-01-01，相差 1 天"),
            ("从2月29日到2025年3月1日有几天", "2024-02-29 到 2025-03-01，相差 366 天"),
            ("从周一到今天有几天", "相差 1 天"),
            ("从周五到周一有几天", "相差 3 天"),
        ):
            with self.subTest(text=question):
                self.assertIn(expected, calendar_tools.calendar_answer(question, TODAY))

    def test_no_calendar_hijacking(self):
        for text in (
            "明天再见",
            "我想知道明天的天气",
            "离开这里还有几天",
            "今天",
            "我到明天",
            "到明天",
            "到明天了",
            "到明天？",
            "距离元旦",
            "上周一我就说过了",
            "今天写日记了吗",
            "离元旦还有几天帮我翻译这句话",
            "帮我查一下周三的考试",
        ):
            with self.subTest(text=text):
                self.assertIsNone(calendar_tools.calendar_answer(text, TODAY))


class PrivateToolsTests(IsolatedAsyncioTestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory(prefix="qq-pocket-test-"))
        self.enterContext(patch.dict(os.environ, {"ASTRBOT_ROOT": root}))
        self.data = Path(root) / "data"
        self.data.mkdir()
        self.ids = count(31000)
        self.style = Style(None)
        self.quota = quota_module.Quota(None)
        self.quota.data = self.data
        self.quota.state = self.data / "quota.json"
        self.quota.config = self.data / "limits.json"
        self.quota.friends = self.data / "friends.json"
        self.quota.pending = self.data / "pending.json"
        self.quota.friends.write_text(
            json.dumps({qid: {"added_at": 0} for qid in (A, B, OWNER)}),
            encoding="utf-8",
        )
        self.enterContext(patch.object(quota_module, "STATE_PATH", self.quota.state))
        self.store = self.data / "dafeiyu_tasks.json"

    def event(self, text, sender=A, quote=None, group="", stamp=None, message_id=None):
        native = [{"type": "text", "data": {"text": text}}]
        parts = [Plain(text)]
        if quote:
            native.insert(0, {"type": "reply", "data": {"id": str(quote)}})
            parts.insert(0, Reply(id=str(quote), sender_id=sender))
        native_id = message_id if message_id is not None else next(self.ids)
        raw = Event(
            {
                "self_id": int(SELF),
                "user_id": int(sender),
                "post_type": "message",
                "message_type": "group" if group else "private",
                "sub_type": "normal" if group else "friend",
                "message_id": native_id,
                "message": native,
                "time": int(time.time()) if stamp is None else stamp,
                "sender": {"user_id": int(sender), "nickname": "合成好友"},
            }
        )
        msg = AstrBotMessage()
        msg.type = MessageType.GROUP_MESSAGE if group else MessageType.FRIEND_MESSAGE
        msg.group_id = group
        msg.self_id = SELF
        msg.message_id = str(native_id)
        msg.sender = MessageMember(user_id=sender, nickname="合成好友")
        msg.message_str = text
        msg.message = parts
        msg.raw_message = raw
        return AiocqhttpMessageEvent(
            text,
            msg,
            PlatformMetadata("aiocqhttp", "测试", "dafeiyu-qq"),
            group or sender,
            SimpleNamespace(
                call_action=AsyncMock(),
                send_private_msg=AsyncMock(),
                send_group_msg=AsyncMock(),
            ),
        )

    async def dispatch(self, event):
        await self.style.consume_contact_turn(event)
        await self.quota.gate(event)
        if not event.is_stopped():
            await self.style.private_tools(event)
        return event

    async def ask(self, text, sender=A, **kwargs):
        ev = self.event(text, sender=sender, **kwargs)
        await self.dispatch(ev)
        self.assertTrue(ev.is_stopped(), text)
        ev.bot.send_private_msg.assert_awaited_once()
        receipt = ev.bot.send_private_msg.await_args.kwargs
        self.assertEqual(receipt["self_id"], int(SELF))
        self.assertEqual(receipt["user_id"], int(sender))
        self.assertEqual([p["type"] for p in receipt["message"]], ["text"])
        ev.bot.send_group_msg.assert_not_awaited()
        return receipt["message"][0]["data"]["text"]

    async def test_menu_does_not_disclose_owner_commands(self):
        for text in ("大肥鱼菜单", "你会什么？", "鲸鲸，你能做什么呀", "/鱼 帮助"):
            menu = await self.ask(text)
            self.assertIn("我的待办", menu)
            self.assertNotIn("群聊状态", menu)
            self.assertNotIn(OWNER, menu)
        self.assertIn("群聊状态", await self.ask("菜单", OWNER))
        self.assertNotIn(OWNER, self.quota.load_state())

    async def test_web_followups_and_speech_are_not_consumed_by_other_media(self):
        other = Music(None)
        with patch.object(other, "_remember") as remember:
            for text in ("好，去搜一下", "别搜一下", "帮我搜一下图书馆", "想听你的声音", "给我来个表情包"):
                ev = self.event(text)
                await other.on_message(ev)
                self.assertFalse(ev.is_stopped())
                ev.bot.call_action.assert_not_awaited()
                ev.bot.send_private_msg.assert_not_awaited()
            remember.assert_not_called()

    async def test_native_handler_order_stops_command_payload_before_other_media_routes(
        self,
    ):
        guard = Guard(None)
        guard.blocked = self.data / "blocked.json"
        persona = PersonaLock(None)
        persona.log = self.data / "lock.json"
        other_media = AsyncMock()
        instances = {
            Guard.__module__: guard,
            PersonaLock.__module__: persona,
            quota_module.__name__: self.quota,
            Style.__module__: self.style,
            Music.__module__: SimpleNamespace(on_message=other_media),
        }
        handlers = []
        for meta in star_handlers_registry:
            if (
                meta.event_type == EventType.AdapterMessageEvent
                and meta.handler_module_path in instances
            ):
                instance = instances[meta.handler_module_path]
                handlers.append(
                    replace(meta, handler=getattr(instance, meta.handler_name))
                )
        names = [h.handler_name for h in handlers]
        order = [
            "check",
            "ignore_rewrite",
            "gate",
            "private_tools",
            "on_message",
            "private_battle",
            "sticker_request",
        ]
        self.assertEqual(sorted(order, key=names.index), order)
        stage = StarRequestSubStage()
        ev = self.event("待办 明天 给同学发张表情包")
        ev.set_extra("activated_handlers", handlers)
        async for _ in stage.process(ev):
            pass
        ev.bot.send_private_msg.assert_awaited_once()
        self.assertTrue(ev.is_stopped())
        self.assertIn("发张表情包", self.store.read_text(encoding="utf8"))
        other_media.assert_not_awaited()
        guard.blocked.write_text(json.dumps({B: {"blocked": True}}), encoding="utf8")
        blocked = self.event("待办 不应添加", sender=B)
        blocked.set_extra("activated_handlers", handlers)
        async for _ in stage.process(blocked):
            pass
        self.assertTrue(blocked.is_stopped())
        blocked.bot.send_private_msg.assert_not_awaited()
        self.assertNotIn("不应添加", self.store.read_text(encoding="utf8"))

    async def test_decorators_confirm_text_then_select_voice_then_count_delivery(self):
        from data.plugins.dafeiyu_voice.main import Voice

        names = [
            meta.handler_name
            for meta in star_handlers_registry
            if meta.event_type == EventType.OnDecoratingResultEvent
        ]
        self.assertLess(names.index("decorate_private"), names.index("maybe_voice"))
        self.assertLess(names.index("maybe_voice"), names.index("first_reply_notice"))
        ev = self.event("帮我翻译一下这句话")
        await self.dispatch(ev)
        self.assertFalse(ev.is_stopped())
        ev.set_result(ev.plain_result("A [small] example.\nA second line."))
        await self.style.apply_character(
            ev, SimpleNamespace(system_prompt="", func_tool=None)
        )
        await self.style.decorate_private(ev)
        speech = Voice(None)
        speech.synth = AsyncMock()
        await speech.maybe_voice(ev)
        speech.synth.assert_not_awaited()
        await self.quota.first_reply_notice(ev)
        self.assertEqual(self.quota.load_state()[A]["count"], 0)
        await ev.send(ev.get_result())
        self.assertEqual(self.quota.load_state()[A]["count"], 1)
        text = ev.bot.send_private_msg.await_args.kwargs["message"][0]["data"]["text"]
        self.assertIn("A [small] example.\nA second line.", text)
        self.assertIn("每天最多聊", text)

    async def test_first_tool_reply_uses_personal_quota_and_does_not_repeat_notice(
        self,
    ):
        self.quota.config.write_text(json.dumps({"per_user": {A: 9}}), encoding="utf8")
        self.assertIn("每天最多聊 9 条", await self.ask("菜单"))
        self.assertNotIn("每天最多聊", await self.ask("我的待办"))
        self.assertNotIn("每天最多聊", await self.ask("菜单", OWNER))
        self.assertIn("7次", await self.ask("我还能聊几次"))

    async def test_add_sort_and_complete_undo(self):
        self.assertIn("#1", await self.ask("待办 后天 交实验报告"))
        self.assertIn("#2", await self.ask("记个待办 取快递"))
        self.assertIn("#3", await self.ask("待办 今天 还书"))
        result = await self.ask("我的待办")
        self.assertLess(result.index("还书"), result.index("交实验报告"))
        self.assertLess(result.index("交实验报告"), result.index("取快递"))
        self.assertIn("✓ #3 还书", await self.ask("完成待办3"))
        self.assertNotIn("还书", await self.ask("我的待办"))
        self.assertIn("还书", await self.ask("已完成的待办"))
        self.assertIn("放回", await self.ask("恢复待办 #3"))
        self.assertIn("还书", await self.ask("今天的待办"))
        self.assertIn("改到", await self.ask("待办 改期 3 昨天"))
        self.assertIn("逾期 1 天", await self.ask("今天的待办"))
        self.assertIn("去掉", await self.ask("待办 改期 3 无日期"))
        self.assertNotIn("还书", await self.ask("今天的待办"))
        self.assertIn("删除", await self.ask("删除待办 3"))
        self.assertNotIn("还书", self.store.read_text(encoding="utf-8"))

    async def test_separate_accounts_stable_ids_and_restart(self):
        await self.ask("待办 明天 还红色的伞")
        await self.ask("待办 今晚的阅读计划", B)
        self.style = Style(None)
        self.assertNotIn("红色", await self.ask("我的待办", B))
        self.assertNotIn("阅读", await self.ask("我的待办", A))
        self.assertIn("红色", await self.ask("我的待办", A))
        await self.ask("删除待办 1", B)
        self.assertIn("红色", await self.ask("我的待办", A))
        self.assertIn("#2", await self.ask("待办 新安排", B))
        self.assertNotIn("红色", await self.ask("我的待办", OWNER))

    async def test_duplicate_command_not_counted_or_replied_twice(self):
        await self.ask("待办 明天 还书", message_id=-90)
        self.style = Style(None)
        dup = await self.dispatch(self.event("待办 明天 还书", message_id=-90))
        self.assertTrue(dup.is_stopped())
        dup.bot.send_private_msg.assert_not_awaited()
        self.assertEqual(self.quota.load_state()[A]["count"], 1)
        self.assertIn("记过", await self.ask("待办 明天 还书"))
        self.assertEqual(
            len(json.loads(self.store.read_text(encoding="utf-8"))[A]["items"]), 1
        )

    async def test_checks_own_quote_and_ignores_embedded_command(self):
        ev = self.event("记为待办", quote=-841)
        ev.bot.call_action.return_value = {
            "message_type": "private",
            "sub_type": "friend",
            "self_id": SELF,
            "user_id": A,
            "sender": {"user_id": A},
            "message_id": "-841",
            "message": [{"type": "text", "data": {"text": "删除待办 1"}}],
        }
        await self.dispatch(ev)
        ev.bot.call_action.assert_awaited_once_with(
            "get_msg", message_id=-841, self_id=int(SELF)
        )
        self.assertIn("删除待办 1", await self.ask("我的待办"))
        self.assertNotIn("删除待办 1", await self.ask("我的待办", B))

    async def test_rejects_unverified_and_sensitive_quotes(self):
        for override in (
            {"message_type": "group"},
            {"self_id": "10201"},
            {"sender": {"user_id": B}},
            {"sub_type": "group"},
            {"user_id": B},
            {"message_id": "-843"},
            {"message": [{"type": "image", "data": {"url": "invalid"}}]},
            {"message": [{"type": "text", "data": {"text": "密码 测试"}}]},
        ):
            ev = self.event("记为待办", quote=-841)
            ev.bot.call_action.return_value = {
                "message_type": "private",
                "sub_type": "friend",
                "self_id": SELF,
                "user_id": A,
                "sender": {"user_id": A},
                "message_id": "-841",
                "message": [{"type": "text", "data": {"text": "不能收录"}}],
            } | override
            await self.dispatch(ev)
            self.assertTrue(ev.is_stopped())
            self.assertFalse(self.store.exists())
        self.assertIn("引用", await self.ask("记为待办"))

    async def test_failed_lookup_does_not_write(self):
        ev = self.event("记为待办", quote=321)
        ev.bot.call_action.side_effect = TimeoutError()
        await self.dispatch(ev)
        ev.bot.send_private_msg.assert_awaited_once()
        self.assertFalse(self.store.exists())

    async def test_bounds_and_errors_do_not_add_a_task(self):
        for text in (
            "待办 2027-02-29 还书",
            "待办 验证码 122121",
            "待办 明天",
            "待办 2027年2月29日还书",
            "待办 " + "甲" * 65,
            "待办 删除 1 2",
            "待办 清空",
            "待办 [CQ:at,qq=all]",
            "待办 2027年13月1日 取快递",
        ):
            with self.subTest(text=text):
                answer = await self.ask(text)
                self.assertNotIn("记下啦", answer)
        self.assertFalse(
            self.store.exists()
            and json.loads(self.store.read_text(encoding="utf8"))[A]["items"]
        )

    async def test_natural_date_and_rename_preserve_id_and_date(self):
        self.assertIn("#1", await self.ask("帮我记个待办明天下午去图书馆"))
        self.assertIn("明天", await self.ask("我的待办"))
        self.assertIn("改好", await self.ask("修改待办 1 先去图书馆再去吃饭"))
        items = await self.ask("我的待办")
        self.assertIn("#1 先去图书馆再去吃饭", items)
        self.assertIn("明天", items)
        self.assertIn("没存", await self.ask("待办 修改 1 密码是秘密"))
        self.assertIn("图书馆", await self.ask("我的待办"))
        self.assertIn("没找到", await self.ask("修改待办 1 不存在", B))

    async def test_checklist_limit_and_completion_window(self):
        for n in range(tasks.MAX_OPEN):
            await self.ask(f"添加待办 任务 {n}")
        self.assertIn("先完成", await self.ask("待办 不要越界"))
        for n in range(tasks.MAX_OPEN):
            await self.ask(f"完成待办 {n + 1}")
        state = json.loads(self.store.read_text(encoding="utf8"))[A]
        self.assertEqual(len(state["items"]), tasks.MAX_DONE)
        self.assertEqual(state["items"][-1]["id"], tasks.MAX_OPEN)
        self.assertIn("没找到", await self.ask("恢复待办 1"))

    async def test_concurrent_adds_keep_both_users_and_unique_ids(self):
        await asyncio.gather(
            *(self.ask(f"待办 取包裹{n}", A if n % 2 else B) for n in range(10))
        )
        state = json.loads(self.store.read_text(encoding="utf8"))
        for user in (A, B):
            self.assertEqual({t["id"] for t in state[user]["items"]}, set(range(1, 6)))
            self.assertEqual(self.quota.load_state()[user]["count"], 5)

    async def test_no_trigger_from_embedded_or_foreign_events(self):
        events = [
            self.event("待办 明天 还书", group="88888"),
            self.event("树洞模式", sender=SELF),
            self.event("我的待办", quote=888),
            self.event("他让你记个待办 买菜"),
        ]
        for field, value in (
            ("self_id", B),
            ("message_type", "group"),
            ("user_id", B),
            ("sender", {"user_id": B}),
            ("sub_type", "group"),
            ("group_id", 7),
            ("message_id", 0),
            ("post_type", "notice"),
            ("message", [{"type": "reply", "data": {"text": "待办 还书"}}]),
        ):
            event = self.event("待办 明天 还书")
            event.message_obj.raw_message[field] = value
            events.append(event)
        for ev in events:
            await self.style.private_tools(ev)
            self.assertFalse(ev.is_stopped())
            ev.bot.send_private_msg.assert_not_awaited()
            ev.bot.send_group_msg.assert_not_awaited()
        self.assertFalse(self.store.exists())

    async def test_stale_events_fail_closed(self):
        for t in (time.time() - 400, time.time() + 400):
            ev = await self.dispatch(self.event("待办 明天 还书", stamp=int(t)))
            self.assertTrue(ev.is_stopped())
            ev.bot.send_private_msg.assert_not_awaited()
        self.assertFalse(self.store.exists())

    async def test_tool_quota_and_failed_delivery(self):
        self.quota.config.write_text('{"daily_limit": 1}', encoding="utf8")
        ev = self.event("菜单")
        ev.bot.send_private_msg.side_effect = TimeoutError
        await self.dispatch(ev)
        self.assertEqual(self.quota.load_state()[A]["count"], 0)
        self.assertIn("待办", await self.ask("菜单"))
        self.assertIn("聊满", await self.ask("待办 明天 不应记录"))
        self.assertFalse(self.store.exists())
        self.assertIn("0次", await self.ask("还有几次额度"))
        self.assertIn("17", await self.ask("从2026年12月15日到2027年1月1日相差几天", B))

    async def test_quota_no_longer_hijacks_date_and_other_questions(self):
        for text in (
            "还有多少作业没写",
            "我还剩几次机会",
            "昨天还有多少人没来",
            "还剩几条鱼",
            "还能发多少张图片给他",
            "还能聊几次这个话题",
        ):
            ev = await self.dispatch(self.event(text))
            self.assertFalse(ev.is_stopped(), text)
            ev.bot.send_private_msg.assert_not_awaited()
        for text in (
            "还有几次额度",
            "还剩多少聊天额度",
            "你还能发几条消息",
            "我今天还能聊几次",
            "还有几条",
            "剩余额度",
            "今天还剩多少次",
        ):
            self.assertIn("75次", await self.ask(text))
        self.assertIn("元旦", await self.ask("离元旦还剩多少天"))
        self.assertIn("74次", await self.ask("还能聊几次？"))

    async def test_no_interception_of_ordinary_chat(self):
        for text in (
            "我猜明天会下雨",
            "50",
            "你会什么魔术",
            "能不能写个待办小程序",
            "我说的是树洞模式",
            "我想了解猜数字的算法",
            "别猜了",
            "好，去搜一下",
            "有人说只发文字",
            "周末吃什么",
            "别人的语音条怎么转成文字",
            "我在做待办清单",
            "别把我加进待办",
            "他想要表情包",
            "这道题帮我选B对吗",
            "抛硬币的概率是多少",
        ):
            ev = await self.dispatch(self.event(text))
            self.assertFalse(ev.is_stopped(), text)

    async def test_preferences_persist_only_for_sender_and_expire(self):
        self.assertIn("文字", await self.ask("只发文字"))
        self.assertIn("20 分钟", await self.ask("树洞模式"))
        await self.ask("简短模式")
        self.style = Style(None)
        status = await self.ask("聊天偏好")
        self.assertIn("语音 · 关", status)
        self.assertIn("简短", status)
        self.assertIn("自动配图 · 关", status)
        self.assertIn("语音 · 随缘", await self.ask("聊天偏好", B))
        await self.ask("恢复语音")
        settings = pocket.read_preferences(A)
        self.assertFalse(settings["voice_off"])
        self.assertTrue(settings["sticker_off"])
        self.assertGreater(settings["listen_until"], time.time())
        await self.ask("退出树洞")
        self.assertEqual(pocket.read_preferences(A)["listen_until"], 0)
        await self.ask("恢复默认聊天")
        self.assertFalse(pocket.read_preferences(A)["sticker_off"])
        self.assertFalse(pocket.read_preferences(A)["brief"])

    async def test_out_of_order_preference_cannot_reenable_voice(self):
        await self.ask("不要发语音了")
        self.assertIn("较新", await self.ask("恢复语音", stamp=int(time.time()) - 30))
        self.assertTrue(pocket.read_preferences(A)["voice_off"])
        await self.ask("别发表情包")
        self.assertTrue(pocket.read_preferences(A)["sticker_off"])

    async def test_game_scope_bounds_hint_end_and_repeated_message(self):
        with patch.object(pocket.random, "randint", return_value=53):
            self.assertIn("7 次", await self.ask("来玩猜数字"))
        self.assertFalse((await self.dispatch(self.event("50"))).is_stopped())
        self.assertFalse((await self.dispatch(self.event("我猜50", B))).is_stopped())
        self.assertIn("6 次", await self.ask("我猜50", message_id=9234))
        repeat = await self.dispatch(self.event("我猜50", message_id=9234))
        repeat.bot.send_private_msg.assert_not_awaited()
        self.assertIn("不扣", await self.ask("我猜30"))
        self.assertIn("大了", await self.ask("猜 54"))
        self.assertIn("51～53", await self.ask("猜数字提示"))
        self.assertIn("第 3 次", await self.ask("我猜53"))
        self.assertIn("没开局", await self.ask("猜数字提示"))
        await self.ask("猜数字")
        self.assertIn("收工", await self.ask("不猜了"))
        self.assertNotIn(A, self.style.pocket.games)

    async def test_game_timeout_and_exhaustion(self):
        with patch.object(pocket.random, "randint", return_value=100):
            await self.ask("猜数字")
        for i in range(7):
            answer = await self.ask(f"我猜{i + 1}")
        self.assertIn("答案是 100", answer)
        await self.ask("猜数字")
        self.style.pocket.games[A]["expires"] = 1
        self.assertIn("到时间", await self.ask("我猜50"))
        self.assertNotIn(A, self.style.pocket.games)

    async def test_choice_and_dice(self):
        self.assertRegex(await self.ask("帮我选 面条还是饺子"), r"「(?:面条|饺子)」")
        self.assertIn("个不同", await self.ask("帮我选"))
        self.assertRegex(
            await self.ask("随机选：学习、睡觉、散步"), r"「(?:学习|睡觉|散步)」"
        )
        self.assertIn("个不同", await self.ask("帮我选 苹果、苹果"))
        self.assertIn("个不同", await self.ask("帮我选 验证码还是密码"))
        self.assertRegex(await self.ask("掷骰子"), "[1-6] 点")
        self.assertIn(await self.ask("抛硬币"), ("正面！", "反面！"))

    async def test_random_choices_never_replace_requests_for_judgment(self):
        with patch.object(pocket.random, "randrange") as draw:
            for text in (
                "帮我选 咖啡还是茶，分析一下利弊",
                "帮我选 一台电脑，预算五千",
                "帮我选 一款适合宿舍的耳机",
                "帮我选甲还是乙，说明理由",
                "帮我选一个 https://example.org/a/b",
                "帮我选 停药还是换药",
                "二选一 贷款还是借钱",
                "帮我选 忍着还是伤害自己",
                "帮我选 自杀还是求助",
            ):
                with self.subTest(text=text):
                    self.assertIsNone(pocket.quick_answer(text, TODAY, group=True))
                    self.assertIsNone(pocket.quick_answer(text, TODAY))
                    ev = await self.dispatch(self.event(text))
                    self.assertFalse(ev.is_stopped())
                    ev.bot.send_private_msg.assert_not_awaited()
            draw.assert_not_called()

    async def test_reminder_question_does_not_schedule_or_save(self):
        self.assertIn("不能到点", await self.ask("明天下午三点提醒我交作业"))
        self.assertIn("不能到点", await self.ask("20分钟后提醒我出门"))
        self.assertFalse(self.store.exists())
        ev = await self.dispatch(self.event("他昨天提醒我交作业了"))
        self.assertFalse(ev.is_stopped())
        ev = await self.dispatch(self.event("今天老师提醒我交作业"))
        self.assertFalse(ev.is_stopped())

    async def test_bad_store_is_not_overwritten(self):
        self.store.write_text("{", encoding="utf-8")
        self.assertIn("没能确认", await self.ask("待办 这条不能写"))
        self.assertEqual(self.store.read_text(encoding="utf-8"), "{")

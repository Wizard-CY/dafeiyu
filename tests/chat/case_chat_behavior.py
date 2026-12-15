"""Focused offline checks for conversation cues, routing, voice and images."""

import asyncio
import base64
import json
import os
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from astrbot.api.message_components import Plain
from astrbot.api.provider import ProviderRequest
from astrbot.core.db.po import Conversation
from data.plugins.dafeiyu_group import emotion, helper
from data.plugins.dafeiyu_group.main import GroupCompanion
from data.plugins.dafeiyu_guard.main import OWNER, SELF
from data.plugins.dafeiyu_search import main as search
from data.plugins.dafeiyu_stickers import main as stickers
from data.plugins.dafeiyu_stickers import tags
from data.plugins.dafeiyu_style import main as style
from data.plugins.dafeiyu_style.dialogue import plan_turn
from data.plugins.dafeiyu_style.pocket import change_preferences
from data.plugins.dafeiyu_voice import main as voice

from data import dafeiyu_state

FRIEND = "70123401"


class TurnEvent:
    def __init__(
        self,
        text,
        reply="听到了，你接着说",
        *,
        sender=FRIEND,
        group="",
        platform="dafeiyu-qq",
    ):
        self.message_str = text
        self.sender = sender
        self.group = group
        self.platform = platform
        self.unified_msg_origin = (
            f"{platform}:GroupMessage:{group}"
            if group
            else f"{platform}:FriendMessage:{sender}"
        )
        self.extras = {}
        self.message_obj = SimpleNamespace(
            raw_message={
                "post_type": "message",
                "self_id": SELF,
                "user_id": sender,
                "message_type": "private" if not group else "group",
                "sub_type": "friend",
                "message_id": 12,
                "time": int(time.time()),
                "message": [{"type": "text", "data": {"text": text}}],
            }
        )
        self.parts = [Plain(text)]
        self.result = self.plain_result(reply)
        self.stop_event = Mock()
        self.send = AsyncMock()

    def get_messages(self):
        return self.parts

    def get_result(self):
        return self.result

    def get_group_id(self):
        return self.group

    def get_sender_id(self):
        return self.sender

    def get_self_id(self):
        return SELF

    def get_platform_id(self):
        return self.platform

    def set_extra(self, key, value):
        self.extras[key] = value

    def get_extra(self, key, default=None):
        return self.extras.get(key, default)

    @staticmethod
    def plain_result(text):
        return SimpleNamespace(chain=[Plain(text)])


def preceding(ev, user, assistant, *, age=1, other=False, supplement=""):
    return ProviderRequest(
        conversation=Conversation(
            "dafeiyu-qq",
            "other" if other else ev.unified_msg_origin,
            "isolated",
            updated_at=int(time.time()) - age,
        ),
        contexts=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user},
                    {"type": "text", "text": supplement},
                ],
            },
            {
                "role": "assistant",
                "content": [
                    {"type": "think", "text": "not an offer"},
                    {"type": "text", "text": assistant},
                ],
            },
            {"role": "_checkpoint", "content": {"id": "test"}},
        ],
    )


class KeywordTests(TestCase):
    def test_negation_and_emotions(self):
        for expected, cases in {
            "难过": (
                "我不高兴",
                "我今天不太开心",
                "今天心情不好",
                "哈哈哈，其实好想哭",
                "我很委屈",
                "我开心不起来",
            ),
            "生气": ("笑死，气死我了", "气死我了", "我很生气", "我现在很不爽"),
            "害怕": ("我有点害怕", "好紧张啊", "我太焦虑了", "好开心，但我真的害怕"),
            "好笑": ("笑死我了", "哈哈哈哈"),
            "开心": ("我好开心", "之前很难过，但我现在好开心", "好耶"),
            "普通": (
                "我不喜欢",
                "我不难过了",
                "我没有生气",
                "我不害怕了",
                "不用加班了",
                "嗯嗯",
                "赞助怎么弄",
                "滚动条怎么用",
                "有赞助商吗",
            ),
        }.items():
            for text in cases:
                with self.subTest(text=text):
                    self.assertEqual(emotion.classify(text), expected)

    def test_explicit_search_only(self):
        for s in (
            "今天不需要联网",
            "别搜一下就告诉我",
            "Google浏览器怎么设置",
            "手机联网失败",
            "我喜欢climbing",
            "可以联网吗",
            "你能联网搜吗？",
            "你可以上网吗",
            "帮我搜一下密码",
            "不用上网查",
            "网络连接失败",
            "互联网技术",
        ):
            with self.subTest(text=s):
                self.assertFalse(helper.needs_search(s))
        for s in (
            "能不能帮我搜一下晚霞",
            "搜一下天气",
            "百度一下北京天气",
            "用 Bing 查一下相机",
            "请你联网查一下今天的天气",
        ):
            self.assertTrue(helper.needs_search(s), s)

    def test_sticker_negation_and_mentions(self):
        for s in (
            "别发大肥鱼表情包",
            "我不想要表情包",
            "别发表情了",
            "不要配图",
            "只发文字",
            "不用发图",
        ):
            self.assertTrue(helper.STICKER_REFUSAL.search(s), s)
        for s in (
            "想要一张大肥鱼表情包",
            "给我来个表情包",
            "发张表情包",
            "给我发个表情吧",
            "来点表情包",
            "你能发一张表情包吗",
        ):
            self.assertTrue(helper.STICKER_ASK.fullmatch(s), s)

    def test_query_extraction_keeps_titles_and_product_names(self):
        for text, query in (
            ("帮我搜一下 Google 浏览器怎么设置", "Google 浏览器怎么设置"),
            ("帮我联网搜一下今天北京天气", "今天北京天气"),
            ("帮我搜一下大肥鱼表情包", "大肥鱼表情包"),
            ("用 Bing 查一下相机", "相机"),
            ("你能不能帮我搜一下晚霞", "晚霞"),
            ("请问帮我搜一下互联网技术", "互联网技术"),
            ("搜一下下周天气", "下周天气"),
            ("搜一下索尼相机", "索尼相机"),
            ("帮我搜下周南京的天气", "下周南京的天气"),
            ("天气预报，帮我搜一下", "天气预报"),
        ):
            with self.subTest(text=text):
                self.assertEqual(helper.search_query(text), query)

    def test_voice_requests_are_explicit(self):
        for s in (
            "他发语音了吗",
            "不要发语音了",
            "你能不能别用语音回了",
            "别人发语音条怎么转文字",
            "跟你说句话",
            "语音条怎么发",
            "我听你说话很开心",
            "发语音的按钮在哪",
            "可以教我怎么发语音吗",
        ):
            self.assertFalse(voice.Voice.VOICE_REQUEST.search(s), s)
        for s in (
            "给我发条语音呗",
            "发语音",
            "说句话",
            "用语音回我",
            "听听你的声音",
            "想听你说话",
            "鲸鲸，给我发一条语音吧",
            "你可以用语音回复我吗",
        ):
            self.assertTrue(voice.Voice.VOICE_REQUEST.fullmatch(s), s)

    def test_voice_hint_and_sticker_tags_must_be_safe(self):
        self.assertFalse(tags.normalize_payload({"caption": "笑脸"})["safe"])
        for value in (False, None, "false", "true", 1):
            self.assertFalse(tags.normalize_payload({"caption": "笑脸", "safe": value})["safe"])
            self.assertFalse(
                tags.send_ok({"caption": "笑脸", "safe": value, "style": "卡通"})
            )
        for name in ("截图", "真人"):
            self.assertFalse(
                tags.send_ok({"caption": "人像", "safe": True, "style": name})
            )

    def test_image_tagging_is_opt_in_and_never_reuses_a_key_at_a_new_endpoint(self):
        with (
            tempfile.TemporaryDirectory() as scratch,
            patch.dict(os.environ, {}, clear=True),
            patch.object(tags, "VIEW_FILE", Path(scratch) / "tags.json"),
            patch.object(tags, "CONFIG_FILE", Path(scratch) / "config.json"),
            patch.object(tags, "_CFG_CACHE", {"stamp": -1.0, "value": {}}),
            patch.object(tags, "start_worker") as start,
        ):
            source = {"api_base": "https://chat.invalid/v1", "key": ["fixture"]}
            tags.CONFIG_FILE.write_text(json.dumps({"provider_sources": [source]}), encoding="utf8")
            self.assertFalse(tags.config(force=True)["auto_tag"])
            tags.enqueue(tags.CONFIG_FILE)
            start.assert_not_called()
            tags.VIEW_FILE.write_text('{"auto_tag":"true"}', encoding="utf8")
            self.assertFalse(tags.config(force=True)["auto_tag"])
            tags.VIEW_FILE.write_text('{"auto_tag":true,"api_base":"https://image.invalid/v1"}', encoding="utf8")
            cfg = tags.config(force=True)
            self.assertTrue(cfg["auto_tag"])
            self.assertEqual(cfg["key"], "")

    def test_index_cannot_send_files_outside_sticker_folders(self):
        self.assertEqual(tags.resolve("stickers/cartoon.png"), tags.BUILTIN_DIR / "cartoon.png")
        for path in ("memory/a.png", "stickers/a.txt", "../a.jpg", "stickers/../a.jpg"):
            self.assertEqual(tags.resolve(path), tags.ROOT)

    def test_decorating_never_scans_the_disk_or_uses_an_unreviewed_random_file(self):
        with (
            patch.object(
                helper,
                "collected_stickers",
                side_effect=AssertionError("unexpected folder walk"),
            ),
            patch.object(helper.random, "random", return_value=0),
            patch.object(tags, "pick", return_value=[]),
        ):
            ev = TurnEvent("天气如何", "答案在 [0, 1] 之间（含边界）")
            helper.decorate(ev.result, "今天事情挺多", "synthetic:nopick", mood="普通")
            self.assertIn("[0, 1]", ev.result.chain[0].text)
            self.assertIn("（含边界）", ev.result.chain[0].text)
            self.assertEqual(len(ev.result.chain), 1)


class DialogueTests(IsolatedAsyncioTestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory(prefix="chat-style-test-"))
        self.enterContext(patch.dict(os.environ, {"ASTRBOT_ROOT": root}))
        self.root = Path(root)
        self.privacy = self.root / "data" / "dafeiyu_privacy.json"
        self.privacy.parent.mkdir(exist_ok=True)
        self.privacy.write_text('{"allow_owner_contact": true}', encoding="utf8")
        self.enterContext(patch.object(style.armor, "log_event"))
        self.plugin = style.Style(None)
        self.voice = voice.Voice(None)
        self.voice.cache = self.root / "cache"
        self.voice.cache.mkdir()
        self.voice.count_file = self.root / "voice-count.json"
        self.voice.config = self.root / "voice.json"
        self.voice.group_settings = self.root / "groups.json"
        self.voice.config.write_text(
            json.dumps(
                {
                    "enable": True,
                    "engine": "breeze",
                    "private_chance": 0,
                    "group_chance": 0,
                    "max_chars": 80,
                    "daily_cap": 100,
                }
            ),
            encoding="utf-8",
        )
        self.web = search.WebSearch(None)
        self.web.count_file = self.root / "search-count.json"

    async def test_idle_outbox_is_read_only_and_racing_claims_have_one_winner(self):
        queue = self.root / "notices.json"
        self.assertIsNone(dafeiyu_state.claim_notice(queue))
        self.assertFalse(queue.exists())
        dafeiyu_state.enqueue(queue, [FRIEND], "合成通知")
        results = await asyncio.gather(
            *(asyncio.to_thread(dafeiyu_state.claim_notice, queue) for _ in range(6))
        )
        claimed = [item for item in results if item]
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0]["status"], "sending")
        dafeiyu_state.finish_notice(queue, claimed[0]["id"], "needs_review")
        before = queue.stat().st_mtime_ns
        with patch.object(
            dafeiyu_state.os, "replace", side_effect=AssertionError("unnecessary write")
        ):
            for _ in range(4):
                self.assertIsNone(dafeiyu_state.claim_notice(queue))
        self.assertEqual(queue.stat().st_mtime_ns, before)
        self.assertEqual(
            json.loads(queue.read_text(encoding="utf-8"))[0]["status"], "needs_review"
        )

    async def test_temporary_windows_reader_does_not_repeat_the_transaction(self):
        path = self.root / "response.json"
        real_replace = os.replace
        blocked = PermissionError("temporary reader")
        blocked.winerror = 32
        calls = 0

        def short_lock(src, dest):
            nonlocal calls
            calls += 1
            if calls <= 2:
                raise blocked
            real_replace(src, dest)

        with (
            patch.object(dafeiyu_state.os, "replace", side_effect=short_lock),
            dafeiyu_state.transaction(path) as state,
        ):
            state["value"] = state.get("value", 0) + 1
        self.assertEqual(calls, 3)
        self.assertEqual(json.loads(path.read_text(encoding="utf8")), {"value": 1})
        self.assertFalse(list(self.root.glob("*.tmp")))

    async def test_incoming_consent_before_question_was_sent_is_not_accepted(self):
        first = TurnEvent("可以给我你主人的QQ吗")
        await self.plugin.consume_contact_turn(first)
        await self.plugin.decorate_private(first)
        await first.send(first.result)
        confirm = TurnEvent("要")
        confirm.message_obj.raw_message["time"] -= 120
        await self.plugin.consume_contact_turn(confirm)
        await self.plugin.decorate_private(confirm)
        self.assertNotIn(OWNER, confirm.result.chain[0].text)

    async def test_no_previous_context_in_other_session_or_stale_turn(self):
        ev = TurnEvent("嗯")
        for options in ({"age": 905}, {"other": True}, {"age": -40}):
            turn = plan_turn(
                ev, preceding(ev, "想听个笑话", "我给你讲个笑话好吗？", **options)
            )
            self.assertNotIn("提议", turn.prompt)
        turn = plan_turn(ev, preceding(ev, "想听个笑话", "我给你讲个笑话好吗？"))
        self.assertIn("接着说", turn.prompt)
        self.assertEqual(turn.mood, "普通")
        self.assertNotIn("笑话", turn.prompt)

    async def test_short_followup_and_food_repetition(self):
        ev = TurnEvent("是啊")
        turn = plan_turn(ev, preceding(ev, "刚到学校", "我刚吃饭，你回去了吗？"))
        self.assertIn("不再拿饭", turn.prompt)
        self.assertIn("不连续", turn.prompt.replace("不要连续", "不连续"))
        turn = plan_turn(TurnEvent("你吃饭了吗"), preceding(ev, "在干嘛", "在吃饭"))
        self.assertNotIn("不再拿饭", turn.prompt)

    async def test_task_format_and_followup_keep_newlines_math_and_punctuation(self):
        answer = "1. 取区间 [0, 1]（含边界）。\n2. **中点** 是 0.5。"
        for question in (
            "帮我算一下 1/2",
            "帮我翻译以下内容",
            "这道题详细讲一下",
            "再短一点",
        ):
            ev = TurnEvent(question, answer)
            req = preceding(ev, "帮我写周报", "给你写好了")
            with patch.object(
                style, "mood_jitter", side_effect=AssertionError("jitter leaked")
            ):
                await self.plugin.apply_character(ev, req)
            await self.plugin.decorate_private(ev)
            self.assertIn("直接用的结果", req.system_prompt)
            self.assertEqual(ev.result.chain[0].text, answer)
            self.assertTrue(ev.get_extra("no_voice"))
            self.assertEqual(len(ev.result.chain), 1)
            self.assertIsNone(req.func_tool)

    async def test_task_does_not_skip_privacy_guard(self):
        ev = TurnEvent("帮我翻译这句话", "号码是" + OWNER)
        await self.plugin.apply_character(ev, ProviderRequest())
        await self.plugin.decorate_private(ev)
        self.assertNotIn(OWNER, ev.result.chain[0].text)

    async def test_user_wants_advice_versus_listening(self):
        for text in ("不想听建议，只想吐槽", "我难受，你先别分析", "不想听你讲道理"):
            turn = plan_turn(TurnEvent(text), ProviderRequest())
            self.assertIn("这轮先听", turn.prompt)
            self.assertTrue(turn.no_picture)
            self.assertTrue(turn.no_voice)
        ev = TurnEvent("我很难过，怎么办")
        self.assertIn("具体步骤", plan_turn(ev, ProviderRequest()).prompt)

    async def test_tree_expiry_and_direct_requests(self):
        change_preferences(FRIEND, "listen", int(time.time()), "1")
        ev = TurnEvent("新来的室友总是熬夜")
        self.assertIn("这轮先听", plan_turn(ev, ProviderRequest()).prompt)
        task = plan_turn(TurnEvent("帮我写一份申请"), ProviderRequest())
        self.assertTrue(task.task)
        self.assertNotIn("这轮先听", task.prompt)
        self.assertIn(
            "具体步骤", plan_turn(TurnEvent("我该怎么办"), ProviderRequest()).prompt
        )
        self.assertNotIn(
            "这轮先听",
            plan_turn(
                TurnEvent("天气很好", sender="70123402"), ProviderRequest()
            ).prompt,
        )
        with patch("time.time", return_value=time.time() + 1201):
            self.assertNotIn("这轮先听", plan_turn(ev, ProviderRequest()).prompt)

    async def test_distress_never_inherits_prior_banter(self):
        ev = TurnEvent("你真可爱")
        req = ProviderRequest()
        await self.plugin.apply_character(ev, req)
        self.assertIn("临时傲娇", req.system_prompt)
        ev = TurnEvent("其实我今天有点不开心")
        req = ProviderRequest()
        await self.plugin.apply_character(ev, req)
        self.assertNotIn("临时傲娇", req.system_prompt)
        self.assertEqual(ev.get_extra("turn_emotion"), "难过")
        with patch.object(helper.random, "random", return_value=0):
            await self.plugin.decorate_private(ev)
        self.assertEqual(len(ev.result.chain), 1)
        self.assertEqual(ev.result.chain[0].text, "听到了，你接着说")

    async def test_contact_sharing_requires_explicit_operator_opt_in(self):
        self.privacy.unlink()
        for config in (None, "{", "null", '{"allow_owner_contact": "true"}', '{"allow_owner_contact": false}'):
            if config is not None:
                self.privacy.write_text(config, encoding="utf8")
            first = TurnEvent("可以给我你主人的QQ吗", OWNER)
            await self.plugin.consume_contact_turn(first)
            await self.plugin.decorate_private(first)
            await first.send(first.result)
            self.assertNotIn(OWNER, first.result.chain[0].text)
            self.assertNotIn("QQ号吗", first.result.chain[0].text)
            ev = TurnEvent("发给我吧", OWNER)
            await self.plugin.consume_contact_turn(ev)
            await self.plugin.decorate_private(ev)
            self.assertNotIn(OWNER, ev.result.chain[0].text)

    async def test_revoking_contact_permission_after_the_question_takes_effect(self):
        first = TurnEvent("可以给我你主人的QQ吗")
        await self.plugin.consume_contact_turn(first)
        await self.plugin.decorate_private(first)
        await first.send(first.result)
        self.assertIn("QQ号吗", first.result.chain[0].text)
        self.privacy.write_text('{"allow_owner_contact": false}', encoding="utf8")
        ev = TurnEvent("发给我吧", OWNER)
        await self.plugin.consume_contact_turn(ev)
        await self.plugin.decorate_private(ev)
        self.assertNotIn(OWNER, ev.result.chain[0].text)

    async def test_contact_confirmation_consumed_by_immediately_next_turn(self):
        for text in (
            "谢谢你，我想先复习",
            "不用啦",
            "好的，去搜一下",
            "行，晚安",
            "好",
            "不要",
            "要不我们聊点别的",
        ):
            first = TurnEvent("可以给我你主人的QQ吗")
            await self.plugin.consume_contact_turn(first)
            await self.plugin.decorate_private(first)
            await first.send(first.result)
            self.assertIn("QQ号吗", first.result.chain[0].text)
            reply = TurnEvent(text)
            await self.plugin.consume_contact_turn(reply)
            await self.plugin.decorate_private(reply)
            self.assertNotIn(OWNER, reply.result.chain[0].text)
            later = TurnEvent("要")
            await self.plugin.consume_contact_turn(later)
            await self.plugin.decorate_private(later)
            self.assertNotIn(OWNER, later.result.chain[0].text)
        first = TurnEvent("可以给我你主人的QQ吗")
        await self.plugin.consume_contact_turn(first)
        await self.plugin.decorate_private(first)
        await first.send(first.result)
        confirm = TurnEvent("发给我吧")
        await self.plugin.consume_contact_turn(confirm)
        await self.plugin.decorate_private(confirm)
        self.assertEqual(confirm.result.chain[0].text, OWNER)
        self.assertTrue(confirm.get_extra("no_quota_notice"))
        self.assertTrue(confirm.get_extra("no_voice"))

    async def test_quote_command_and_wrong_sender_cannot_confirm_contact(self):
        for case in ("mixed", "foreign", "command", "stale"):
            ask = TurnEvent("我想加你主人的QQ")
            await self.plugin.consume_contact_turn(ask)
            await self.plugin.decorate_private(ask)
            await ask.send(ask.result)
            ev = TurnEvent("要")
            if case == "mixed":
                ev.message_obj.raw_message["message"].insert(
                    0, {"type": "image", "data": {}}
                )
            elif case == "foreign":
                ev.message_obj.raw_message["user_id"] = OWNER
            elif case == "command":
                await self.plugin.consume_contact_turn(TurnEvent("我的待办"))
            elif case == "stale":
                self.plugin.contact_pending[ask.unified_msg_origin, FRIEND] -= 305
            await self.plugin.consume_contact_turn(ev)
            await self.plugin.decorate_private(ev)
            self.assertNotIn(OWNER, ev.result.chain[0].text)

    async def test_no_unrelated_contact_question(self):
        for text in (
            "我想加他好友",
            "我要怎么联系他",
            "我不想加你主人",
            "不用发主人联系方式了",
        ):
            ev = TurnEvent(text)
            await self.plugin.decorate_private(ev)
            self.assertNotIn("QQ号吗", ev.result.chain[0].text)
            self.assertNotIn(OWNER, ev.result.chain[0].text)

    async def test_contact_question_must_be_successfully_delivered_before_consent(self):
        first = TurnEvent("可以给我你主人的QQ吗")
        first.send.side_effect = TimeoutError()
        await self.plugin.consume_contact_turn(first)
        await self.plugin.decorate_private(first)
        with self.assertRaises(TimeoutError):
            await first.send(first.result)
        confirm = TurnEvent("要")
        await self.plugin.consume_contact_turn(confirm)
        await self.plugin.decorate_private(confirm)
        self.assertNotIn(OWNER, confirm.result.chain[0].text)

    async def test_delayed_prompt_cannot_rearm_after_an_intervening_message(self):
        first = TurnEvent("可以给我你主人的QQ吗")
        await self.plugin.consume_contact_turn(first)
        await self.plugin.decorate_private(first)
        await self.plugin.consume_contact_turn(TurnEvent("不需要了"))
        await first.send(first.result)
        self.assertFalse(self.plugin.contact_pending)

    async def test_task_keywords_inside_material_do_not_replace_the_result(self):
        for text in ("帮我翻译：明天我要进群", "帮我写一份新功能周报"):
            ev = TurnEvent(text, "交付内容（保留格式）")
            await self.plugin.apply_character(ev, ProviderRequest())
            await self.plugin.decorate_private(ev)
            self.assertEqual(ev.result.chain[0].text, "交付内容（保留格式）")

    async def test_negative_or_quoted_sticker_words_do_not_trigger_direct_send(self):
        for text in (
            "别发表情包",
            "大肥鱼今天不要给我发表情包",
            "别人发了个表情包",
            "请教我怎么发表情包",
            "发张试卷给我",
            "来一张数学题",
            "群里有人说要斗图",
        ):
            ev = TurnEvent(text)
            await self.plugin.fish_sticker_request(ev)
            await self.plugin.sticker_request(ev)
            self.assertFalse(ev.stop_event.called, text)
            ev.send.assert_not_awaited()
            self.assertEqual(helper.battle(ev), (False, None), text)

    async def test_regular_sticker_and_one_remaining_message(self):
        sample = self.root / "sample.png"
        sample.write_bytes(b"synthetic-sticker")
        with (
            patch.object(style, "FISH_STICKER_DIR", self.root),
            patch.object(style, "add_sent") as charge,
            patch.object(tags, "pick", return_value=[str(sample)]) as pick,
        ):
            ev = TurnEvent("发张表情包")
            await self.plugin.sticker_request(ev)
            ev.send.assert_awaited_once()
            charge.assert_called_once_with(FRIEND, 1)
            ev = TurnEvent("给我来几张大肥鱼表情包")
            ev.set_extra("dafeiyu_remaining", 1)
            await self.plugin.fish_sticker_request(ev)
            self.assertEqual(pick.call_args.kwargs["limit"], 1)
            ev.send.assert_awaited_once()

    async def test_empty_fish_sticker_folder_gives_a_text_reply(self):
        with (
            patch.object(style, "FISH_STICKER_DIR", self.root / "empty"),
            patch.object(style, "add_sent") as charge,
            patch.object(tags, "pick") as pick,
        ):
            ev = TurnEvent("给我来几张大肥鱼表情包")
            await self.plugin.fish_sticker_request(ev)
            pick.assert_not_called()
            ev.send.assert_awaited_once()
            self.assertIn("还没存", ev.send.await_args.args[0].chain[0].text)
            charge.assert_called_once_with(FRIEND, 1)

    async def test_text_preference_survives_prompt_through_decoration(self):
        change_preferences(FRIEND, "text", int(time.time()), "1")
        ev = TurnEvent("今天好开心")
        self.voice.synth = AsyncMock(return_value="dummy.mp3")
        with patch.object(helper.random, "random", return_value=0):
            await self.plugin.apply_character(ev, ProviderRequest())
            await self.plugin.decorate_private(ev)
            await self.voice.maybe_voice(ev)
        self.assertEqual(len(ev.result.chain), 1)
        self.assertEqual(ev.result.chain[0].text, "听到了，你接着说")
        self.voice.synth.assert_not_awaited()

    async def test_refusal_clears_voice_budget_even_at_probability_one(self):
        self.voice.synth = AsyncMock(return_value="dummy.mp3")
        for text in ("这次不要发语音了", "这次不方便听语音", "打字回我吧"):
            ev = TurnEvent(text)
            self.voice.set_voice_budget(ev.unified_msg_origin, 2)
            with patch.object(
                self.voice,
                "cfg",
                return_value=dict(voice.DEFAULTS, enable=True, private_chance=1),
            ):
                await self.voice.maybe_voice(ev)
            self.assertEqual(self.voice.voice_budget_left(ev.unified_msg_origin), 0)
            self.voice.synth.assert_not_awaited()

    async def test_force_two_eligible_turns_not_guards_or_long_messages(self):
        self.voice.synth = AsyncMock(return_value="dummy.mp3")
        ev = TurnEvent("发条语音", "太长" * 60)
        await self.voice.maybe_voice(ev)
        self.assertEqual(self.voice.voice_budget_left(ev.unified_msg_origin), 2)
        ev = TurnEvent("还在吗", "我在")
        ev.result.chain.append(Plain("听着呢"))
        await self.voice.maybe_voice(ev)
        self.assertEqual([type(p).__name__ for p in ev.result.chain], ["Record"])
        self.assertEqual(ev.result.chain[0].text, "我在听着呢")
        await self.voice.maybe_voice(TurnEvent("继续"))
        await self.voice.maybe_voice(TurnEvent("第三条"))
        self.assertEqual(self.voice.synth.await_count, 2)
        self.assertEqual(self.voice.day_count(), 2)

    async def test_group_voice_budget_is_personal_and_respects_group_switch(self):
        self.voice.synth = AsyncMock(return_value="dummy.mp3")
        a = TurnEvent("鲸鲸，发条语音", group="90123")
        await self.voice.maybe_voice(a)
        b = TurnEvent("你好", group="90123", sender="71234567")
        await self.voice.maybe_voice(b)
        self.assertEqual(self.voice.synth.await_count, 1)
        self.voice.group_settings.write_text(
            '{"defaults":{"voice_rate":0}}', encoding="utf8"
        )
        await self.voice.maybe_voice(TurnEvent("鲸鲸，发条语音", group="90123"))
        self.assertEqual(self.voice.synth.await_count, 1)

    async def test_voice_preference_toggle_invalidates_old_forced_messages(self):
        ev = TurnEvent("我回来啦")
        self.voice.voice_budget[ev.unified_msg_origin] = [2, time.time() - 10]
        change_preferences(FRIEND, "no_voice", int(time.time()), "11")
        change_preferences(FRIEND, "voice", int(time.time()), "12")
        self.voice.synth = AsyncMock(return_value="dummy.mp3")
        await self.plugin.apply_character(ev, ProviderRequest())
        await self.voice.maybe_voice(ev)
        self.voice.synth.assert_not_awaited()
        self.assertNotIn(ev.unified_msg_origin, self.voice.voice_budget)

    async def test_local_synthesis_does_not_forward_to_remote_on_failure(self):
        with (
            patch.object(voice.aiohttp, "ClientSession", side_effect=TimeoutError),
            patch.object(voice.edge_tts, "Communicate") as remote,
        ):
            self.assertEqual(await self.voice.synth("这段内容留在本地"), "")
            remote.assert_not_called()

    async def test_stop_arriving_during_speech_synthesis_preserves_text(self):
        async def opt_out(*args):
            change_preferences(FRIEND, "no_voice", int(time.time()), "301")
            return "synthetic.mp3"

        self.voice.synth = opt_out
        ev = TurnEvent("发条语音")
        await self.voice.maybe_voice(ev)
        self.assertIsInstance(ev.result.chain[0], Plain)
        self.assertNotIn(ev.unified_msg_origin, self.voice.voice_budget)
        self.assertEqual(self.voice.day_count(), 0)

    async def test_fallback_group_guard_is_local_and_never_affects_private_chat(self):
        group = GroupCompanion.__new__(GroupCompanion)
        for gid, platform, explicit, stopped in (
            ("12345", "dafeiyu-qq", False, True),
            ("", "dafeiyu-qq", False, False),
            ("12345", "elsewhere", False, False),
            ("12345", "dafeiyu-qq", True, False),
        ):
            ev = TurnEvent("你好", group=gid, platform=platform)
            if explicit:
                ev.set_extra("provider_request", object())
            await group.prevent_default_group_chat(ev)
            self.assertEqual(ev.stop_event.called, stopped)

    async def test_followup_search_skips_declined_and_sensitive_prior_topic(self):
        ev = TurnEvent("好，去搜一下")
        with patch.object(search, "web_search") as call:
            for original in (
                "不用联网查今天的温度",
                "我忘记了账号密码",
                "我的手机号怎么修改",
            ):
                req = preceding(ev, original, "我可以去搜一下")
                await self.web.inject(ev, req)
                self.assertIn("没说搜什么", req.system_prompt)
            call.assert_not_called()

    async def test_search_timeout_or_cap_does_not_pretend_success(self):
        ev = TurnEvent("帮我搜一下白鲸的生活习性")
        with patch.object(search, "web_search", side_effect=TimeoutError) as call:
            req = ProviderRequest()
            await self.web.inject(ev, req)
            self.assertIn("没查到", req.system_prompt)
            self.assertEqual(self.web.day_count(), 0)
            with patch.object(self.web, "day_count", return_value=search.DAILY_CAP):
                req = ProviderRequest()
                await self.web.inject(ev, req)
            self.assertIn("次数已用完", req.system_prompt)
            call.assert_called_once()

    async def test_same_image_fetches_once_with_concurrent_private_events(self):
        collector = stickers.StickerCollect(None)
        self.plugin.sticker_collector = collector
        a, b = TurnEvent("第一张"), TurnEvent("第二张", sender="70123402")
        image_type = type("Image", (), {})
        a.parts, b.parts = [image_type()], [image_type()]
        a.parts[0].convert_to_base64 = AsyncMock(
            return_value=base64.b64encode(b"synthetic A")
        )
        b.parts[0].convert_to_base64 = AsyncMock(
            return_value=base64.b64encode(b"synthetic B")
        )
        with patch.object(tags, "lookup", return_value=("", {})) as lookup:
            await asyncio.gather(collector.collect(a), collector.collect(b))
            await asyncio.gather(
                self.plugin.apply_character(b, ProviderRequest()),
                self.plugin.apply_character(a, ProviderRequest()),
            )
        self.assertEqual(
            [c.args[0] for c in lookup.call_args_list], [b"synthetic B", b"synthetic A"]
        )
        a.parts[0].convert_to_base64.assert_awaited_once()
        b.parts[0].convert_to_base64.assert_awaited_once()

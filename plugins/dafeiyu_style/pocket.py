"""Explicit private QQ actions, separate from the model and group handlers."""

import asyncio
import json
import random
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from astrbot.api import logger
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
    AiocqhttpMessageEvent,
)
from astrbot.core.utils.astrbot_path import get_astrbot_data_path
from data.dafeiyu_state import transaction
from data.plugins.dafeiyu_guard.main import OWNER, SELF
from data.plugins.dafeiyu_quota.main import CRISIS_TERMS, add_sent
from data.plugins.dafeiyu_style.calendar_tools import calendar_answer
from data.plugins.dafeiyu_style.tasks import _SENSITIVE, parse_task, run_task

TZ = timezone(timedelta(hours=8))
MENU = (
    "🐳 哦鲸鲸在！挑一句发给我就行\n"
    "📝 待办 明天 取快递 ｜ 我的待办 ｜ 待办帮助\n"
    "📅 离元旦还有几天 ｜ 30天后是周几\n"
    "🎲 帮我选 面条还是饺子 ｜ 抛硬币 ｜ 掷骰子\n"
    "🎯 来玩猜数字 ｜ 猜数字提示 ｜ 结束猜数字\n"
    "🫧 树洞模式 ｜ 简短模式 ｜ 只发文字 ｜ 聊天偏好\n"
    "也可以直接让我翻译、讲题、读图，或说「帮我搜一下」加上想查的内容。"
)
MENU_ASK = re.compile(
    r"(?:(?:大肥鱼|鲸鲸|哦鲸鲸)[，,\s]*)?"
    r"(?:[/／]?菜单|功能菜单|功能列表|[/／]鱼(?:\s*帮助)?|你(?:现在|都|还)?(?:会(?:做)?(?:些什么|什么|啥)|能(?:干|做)(?:些什么|什么|啥)|有(?:什么|哪些|啥)功能))"
    r"(?:呀|啊|呢|吗|了|嘛)*[?？!！。~～]*"
)
PREFERENCE = {
    "聊天偏好": "status",
    "我的聊天偏好": "status",
    "查看聊天偏好": "status",
    "只发文字": "text",
    "只用文字": "text",
    "纯文字模式": "text",
    "文字模式": "text",
    "恢复默认聊天": "reset",
    "恢复默认回复": "reset",
    "恢复正常聊天": "reset",
    "恢复语音": "voice",
    "开启语音": "voice",
    "打开语音": "voice",
    "可以发语音了": "voice",
    "恢复配图": "sticker",
    "恢复表情包": "sticker",
    "可以发表情包了": "sticker",
    "简短模式": "brief",
    "简洁模式": "brief",
    "恢复默认长度": "length",
    "退出简短模式": "length",
    "树洞模式": "listen",
    "开启树洞模式": "listen",
    "进入树洞模式": "listen",
    "当我的树洞": "listen",
    "退出树洞": "stop",
    "退出树洞模式": "stop",
    "结束树洞": "stop",
    "关闭树洞模式": "stop",
}
MUTE = re.compile(
    r"(?:以后|之后|接下来|今后|从现在起)?[，, ]*(?:请|麻烦|能不能)?你?"
    r"(?:别|不要|不用|不想听|不想看|不需要|关闭|关掉|暂停)(?:再|老|老是|总是|给我)?"
    r"(?:发|给我发|发给我|用|配|发送)?(语音条?|表情包?|图片|图)(?:回我|回复我|回复|回|了|啦|吧|好吗|可以吗|谢谢)*"
)
GAME_START = {
    "猜数字",
    "玩猜数字",
    "来玩猜数字",
    "来一局猜数字",
    "来局猜数字",
    "开始猜数字",
}
GAME_END = {"结束猜数字", "退出猜数字", "猜数字结束", "猜数字 结束", "不猜了"}
GAME_HINT = {"猜数字提示", "猜数字 提示", "猜数字范围"}
GUESS = re.compile(r"(?:我猜(?:是)?|猜数字|猜)\s*([0-9]{1,5})")
CHOOSE = re.compile(
    r"(?:帮我选(?:一个|一下|个)?|随机选(?:一个)?|二选一)[\s：:，,]*(.+)", re.S
)
NEEDS_JUDGMENT = re.compile(
    r"分析|对比|比较|原因|理由|为什么|说明|解释|怎么选|适合|哪个好|哪种好|哪款|哪个更|优缺点|"
    r"利弊|推荐|性价比|预算|值得|划算|依据|根据|帮我看看|考虑|建议|不随机|不要随机|别随机|"
    r"自残|自伤|伤害自己|结束生命|伤人|杀人|吃药|用药|停药|服药|剂量|手术|急诊|就医|"
    r"贷款|借钱|投资|股票|基金|杠杆|转账|赌博|下注|彩票"
)
REMINDER = re.compile(
    r"^(?:(?:大肥鱼|鲸鲸|哦鲸鲸)[，, ]*)?(?:麻烦你?|请你?|你|能不能|可以|帮我)?(?:在|等到|到)?"
    r"(?:今天|明天|后天|每天|下?周[一二三四五六日天]|(?:[0-9一二两三四五六七八九十半]+(?:分钟|小时|天)后))?"
    r"(?:早上|中午|下午|晚上|上午|凌晨)?(?:[0-9一二两三四五六七八九十]{1,3}(?:点半?|时|[:：][0-9]{2})(?:[0-9]{1,2}分)?)?"
    r"[ ，,]*提醒我(?:一下)?(?:去|要|记得|别忘了|[0-9]|.{2,})"
)
GAME_TTL = 900
TREE_TTL = 1200
COMMAND_TTL = 180


def quick_answer(text: str, today: date, *, group: bool = False) -> str | None:
    """Resolve stateless questions shared by the private and addressed group routes.

    Args:
        text: Native plain text, excluding mentions and quoted content.
        today: Current date in Beijing.
        group: In groups return only the position, never echo arbitrary option text.

    Returns:
        One answer or None for ordinary chat.
    """
    if len(text) > 200 or any(word in text for word in CRISIS_TERMS):
        return None
    short = text.rstrip("。!！?？~～ ")
    if group:
        if parse_task(text):
            return (
                "个人待办只在好友私聊里用。群里这条没动清单，私聊我发「待办帮助」就好"
            )
        if short in GAME_START | GAME_HINT:
            return "猜数字每人单独一局，私聊我发「来玩猜数字」就能开始"
        if short in PREFERENCE and PREFERENCE[short] in {
            "listen",
            "stop",
            "status",
            "brief",
        }:
            return "这是咱俩私聊里的设置，群里没改。私聊我发「聊天偏好」就能看"
    if short in ("抛硬币", "扔硬币", "帮我抛个硬币", "抛个硬币"):
        return random.choice(("正面！", "反面！"))
    if short in ("掷骰子", "扔骰子", "摇骰子", "掷个骰子", "丢骰子"):
        return f"🎲 咕噜咕噜，{random.randint(1, 6)} 点！"
    choose = CHOOSE.fullmatch(short)
    if choose and re.search(r"还是|或者|[、，,|/]", choose[1]):
        if NEEDS_JUDGMENT.search(short) or re.search(r"https?://|[\r\n]", short, re.I):
            return None
        options = [
            s.strip() for s in re.split(r"还是|或者|[、，,|/]", choose[1]) if s.strip()
        ]
        if (
            _SENSITIVE.search(short)
            or len(text) > 160
            or not 2 <= len(options) <= 8
            or len(set(options)) != len(options)
            or any(len(s) > 24 for s in options)
        ):
            return "给我 2 到 8 个不同的短选项吧，比如「帮我选 面条还是饺子」"
        index = random.randrange(len(options))
        return (
            f"我抽到了第 {index + 1} 个！"
            if group
            else f"我抽到「{options[index]}」啦！"
        )
    if short in ("帮我选", "帮我选一个", "随机选", "二选一"):
        return "给我 2 到 8 个不同的短选项吧，比如「帮我选 面条还是饺子」"
    return calendar_answer(text, today)


async def _private_quote_parts(
    event: AiocqhttpMessageEvent, reply_id: str
) -> list | None:
    """Resolve the quoted turn with the native account and same-sender scope."""
    sender_id = str(event.get_sender_id())
    async with asyncio.timeout(3):
        target = await event.bot.call_action(
            "get_msg", message_id=int(reply_id), self_id=int(SELF)
        )
    if (
        not isinstance(target, dict)
        or target.get("post_type") not in (None, "message")
        or target.get("message_type") != "private"
        or target.get("sub_type") != "friend"
        or target.get("group_id") not in (None, 0, "", "0")
        or str(target.get("self_id")) != SELF
        or str(target.get("user_id")) != sender_id
        or str(target.get("message_id")) != reply_id
        or not isinstance(parts := target.get("message"), list)
        or len(parts) > 8
    ):
        return None
    sender = target.get("sender")
    if sender is not None and (
        not isinstance(sender, dict) or str(sender.get("user_id")) != sender_id
    ):
        return None
    return parts


def read_preferences(sender: str) -> dict:
    """Read only reply settings, never checklist text, for the current user.

    Args:
        sender: Private QQ sender ID.

    Returns:
        This user's local display preferences, falling back to text on read error.
    """
    try:
        path = Path(get_astrbot_data_path()) / "dafeiyu_reply_prefs.json"
        if not path.exists():
            return {}
        value = json.loads(path.read_text(encoding="utf-8")).get(sender, {})
        if isinstance(value, dict) and type(value.get("listen_until", 0)) in (
            int,
            float,
        ):
            return value
    except (OSError, ValueError, AttributeError):
        logger.warning("Private reply preferences unreadable, using plain text")
    return {"voice_off": True, "sticker_off": True}


def change_preferences(
    sender: str, mode: str, stamp: int, message_id: str
) -> str | None:
    """Apply an explicit preference and show how to undo it.

    Args:
        sender: Verified QQ sender.
        mode: Exact private preference command.
        stamp: Native message timestamp to reject stale replays.
        message_id: Native signed message id used for duplicate detection.

    Returns:
        Human-readable result, or None for a duplicate message.
    """
    path = Path(get_astrbot_data_path()) / "dafeiyu_reply_prefs.json"
    now = time.time()
    with transaction(path) as data:
        prefs = data.setdefault(sender, {})
        if message_id in prefs.get("seen", []):
            return None
        if stamp < prefs.get("stamp", 0):
            return "这条设置比上一次早，我保留了较新的偏好。发「聊天偏好」能查看"
        prefs["seen"] = (prefs.get("seen", []) + [message_id])[-12:]
        if mode != "status":
            prefs["stamp"] = stamp
        if mode in ("text", "no_voice", "voice", "reset"):
            prefs["voice_off"] = mode in ("text", "no_voice")
            prefs["voice_reset"] = now
        if mode in ("text", "no_sticker", "sticker", "reset"):
            prefs["sticker_off"] = mode in ("text", "no_sticker")
        if mode in ("listen", "stop", "reset"):
            prefs["listen_until"] = now + TREE_TTL if mode == "listen" else 0
        if mode in ("brief", "length", "reset"):
            prefs["brief"] = mode == "brief"
        if mode == "status":
            listening = max(0, int((prefs.get("listen_until", 0) - now + 59) // 60))
            tree = f"还剩约 {listening} 分钟" if listening else "关"
            return (
                f"咱俩的私聊偏好\n语音 · {'关' if prefs.get('voice_off') else '随缘'}"
                f"　自动配图 · {'关' if prefs.get('sticker_off') else '随缘'}"
                f"\n回复 · {'简短' if prefs.get('brief') else '自然'}　树洞 · {tree}\n"
                "可发「只发文字」「别发语音」「别发表情包」「简短模式」「树洞模式」。\n"
                "想改回来就说「恢复语音」「恢复表情包」「退出简短模式」「退出树洞」或「恢复默认聊天」。"
            )
        return {
            "text": "好，咱俩私聊只用文字，不自动配图，也不发语音。想改回来就说「恢复默认聊天」",
            "no_voice": "好，接下来打字回你。想听声音再说「恢复语音」",
            "voice": "好，语音恢复啦。平时偶尔发，想听就说「发条语音」",
            "no_sticker": "收到，不再自动给你配图。想改回来就说「恢复表情包」",
            "sticker": "好，遇到合适的梗我再配图",
            "brief": "好，闲聊我就长话短说。想改回来发「退出简短模式」",
            "length": "好，聊天长短跟着话题走",
            "listen": "我把饭碗放下了，你慢慢说。接下来 20 分钟我先听，想听建议再喊我。随时能说「退出树洞」",
            "stop": "好，树洞收起来了，咱们正常聊",
            "reset": "语音、自动配图和回复长短都恢复默认啦，树洞也收好了",
        }[mode]


class Pocket:
    """Handle direct private tools without generating text or scheduling messages."""

    def __init__(self):
        self.games: dict[str, dict] = {}
        self.seen: dict[tuple[str, str], float] = {}

    def game_reply(self, sender: str, text: str, now: float) -> str | None:
        """Run a bounded per-friend guessing game, ignoring unprefixed numbers.

        Args:
            sender: Verified friend identifier.
            text: Command without trailing question marks.
            now: Wall time in seconds.

        Returns:
            Game response, or None to continue ordinary chat.
        """
        game = self.games.get(sender)
        if game and now >= game["expires"]:
            self.games.pop(sender, None)
            game = None
        if text in GAME_START and not game:
            self.games[sender] = {
                "number": random.randint(1, 100),
                "min": 1,
                "max": 100,
                "left": 7,
                "expires": now + GAME_TTL,
            }
            return "我藏了一个 1～100 的整数，给你 7 次机会！发「我猜50」试试。15 分钟内有效，随时能说「不猜了」"
        if not game:
            if (
                text in GAME_HINT
                or text in GAME_END - {"不猜了"}
                or text.startswith("猜数字")
            ):
                return "现在没开局，想玩就说「来玩猜数字」"
            return None
        if text in GAME_END:
            self.games.pop(sender)
            return f"好，收工！我藏的是 {game['number']}"
        guess = GUESS.fullmatch(text)
        if not guess and text not in GAME_HINT and text not in GAME_START:
            return None
        if not guess:
            middle = (game["min"] + game["max"]) // 2
            return f"范围是 {game['min']}～{game['max']}，还剩 {game['left']} 次。要不要试试中间的 {middle}？"
        number = int(guess[1])
        if not game["min"] <= number <= game["max"]:
            return f"已经缩到 {game['min']}～{game['max']} 了，这次不扣机会"
        game["left"] -= 1
        target = game["number"]
        if number == target or not game["left"]:
            self.games.pop(sender)
            if number == target:
                return f"猜中了，就是 {target}！第 {7 - game['left']} 次就逮到我了"
            return f"七次用完啦，答案是 {target}。想再来就说「来玩猜数字」"
        if number < target:
            game["min"] = number + 1
            direction = "小了"
        else:
            game["max"] = number - 1
            direction = "大了"
        return (
            f"{direction}，现在是 {game['min']}～{game['max']}，还剩 {game['left']} 次"
        )

    async def handle(self, event: AiocqhttpMessageEvent) -> bool:
        """Route only current, direct text commands in this bot's private account.

        Args:
            event: Native QQ event after the block list, persona lock and quota gate.

        Returns:
            True when the event was reserved for a local action, even on failure.
        """
        if (
            not isinstance(event, AiocqhttpMessageEvent)
            or event.get_platform_id() != "dafeiyu-qq"
            or event.get_group_id()
            or not event.is_private_chat()
            or str(event.get_self_id()) != SELF
        ):
            return False
        raw = event.message_obj.raw_message
        sender = str(event.get_sender_id())
        message_id = str(event.message_obj.message_id)
        if (
            not isinstance(raw, dict)
            or raw.get("post_type") != "message"
            or raw.get("message_type") != "private"
            or raw.get("sub_type") != "friend"
            or raw.get("group_id") not in (None, 0, "", "0")
            or str(raw.get("self_id")) != SELF
            or str(raw.get("user_id")) != sender
            or not re.fullmatch(r"[1-9][0-9]{4,15}", sender)
            or sender == SELF
            or str(raw.get("message_id")) != message_id
            or not re.fullmatch(r"-?[1-9][0-9]{0,15}", message_id)
            or not isinstance(parts := raw.get("message"), list)
            or len(parts) > 8
        ):
            return False
        if "sender" in raw and (
            not isinstance(raw["sender"], dict)
            or str(raw["sender"].get("user_id")) != sender
        ):
            return False
        quote = ""
        words = []
        for part in parts:
            if not isinstance(part, dict) or not isinstance(
                data := part.get("data"), dict
            ):
                return False
            if part.get("type") == "text" and isinstance(data.get("text"), str):
                words.append(data["text"])
            elif part.get("type") == "reply" and not quote:
                quote = str(data.get("id"))
                if quote == message_id or not re.fullmatch(
                    r"-?[1-9][0-9]{0,15}", quote
                ):
                    return False
            else:
                return False
        text = "".join(words).strip()
        if not text or any(word in text for word in CRISIS_TERMS):
            return False
        short = text.rstrip("。!！?？~～ ")
        task = parse_task(text)
        pref = PREFERENCE.get(short)
        if mute := MUTE.fullmatch(short):
            pref = "no_voice" if mute[1].startswith("语音") else "no_sticker"
        if quote and not (task and task[0] == "quote" or pref):
            return False
        now = time.time()
        today = datetime.fromtimestamp(now, TZ).date()
        answer = None
        game_command = (
            short in GAME_START | GAME_HINT | (GAME_END - {"不猜了"})
            or short.startswith("猜数字")
            and GUESS.fullmatch(short)
            or sender in self.games
            and (short in GAME_END or GUESS.fullmatch(short))
        )
        if not task and not pref and not game_command:
            if MENU_ASK.fullmatch(text):
                answer = MENU + (
                    "\n主人可以在控制中心的「群聊状态」里按群开关聊天。"
                    if sender == OWNER
                    else ""
                )
            elif REMINDER.match(text) and not re.search(
                r"提醒我(?:了|的|过|一下.{0,3}意思|一下[？！?])", text
            ):
                answer = "我能帮你记待办，还不能到点发提醒。要记清单就发「待办 明天 交作业」，定时响铃得用手机闹钟哦"
            else:
                answer = quick_answer(text, today)
            if not answer:
                return False
        event.stop_event()
        stamp = raw.get("time")
        if type(stamp) is not int or not now - COMMAND_TTL <= stamp <= now + 10:
            return True
        self.seen = {k: expiry for k, expiry in self.seen.items() if expiry > now}
        if (sender, message_id) in self.seen:
            return True
        self.seen[(sender, message_id)] = now + COMMAND_TTL + 10
        try:
            if task:
                if task[0] == "quote":
                    answer = (
                        "请在这段私聊里引用你自己发过的一条纯文字，再发「记为待办」"
                    )
                    if quote:
                        source = await _private_quote_parts(event, quote)
                        if source and all(
                            isinstance(p, dict)
                            and p.get("type") == "text"
                            and isinstance(p.get("data"), dict)
                            and isinstance(p["data"].get("text"), str)
                            for p in source
                        ):
                            task = (
                                "quote",
                                "",
                                "".join(p["data"]["text"] for p in source),
                            )
                            answer = None
                if answer is None:
                    path = Path(get_astrbot_data_path()) / "dafeiyu_tasks.json"
                    answer = await asyncio.to_thread(
                        run_task, path, sender, task, today, message_id
                    )
            elif pref:
                answer = await asyncio.to_thread(
                    change_preferences, sender, pref, stamp, message_id
                )
            elif game_command:
                self.games = {k: g for k, g in self.games.items() if g["expires"] > now}
                answer = (
                    self.game_reply(sender, short, now)
                    or "这局到时间啦，想再来就发「来玩猜数字」"
                )
        except Exception as exc:
            logger.warning("Private QQ action unavailable: %s", type(exc).__name__)
            answer = "这次没能确认结果，先查一下当前记录吧，别重复提交"
        if answer:
            if sender != OWNER and (limit := event.get_extra("dafeiyu_initial_limit")):
                answer += f"\n（备注：每天最多聊 {limit} 条，聊满了明天再来。）"
            try:
                await event.send(event.plain_result(answer))
            except Exception as exc:
                logger.warning(
                    "Private QQ action receipt unavailable: %s", type(exc).__name__
                )
            else:
                try:
                    add_sent(sender, 1)
                except (OSError, ValueError) as exc:
                    logger.warning(
                        "Private QQ action meter unavailable: %s", type(exc).__name__
                    )
        return True

"""Stateless QQ shortcuts sharing the normal group's limits and cooldown."""

import asyncio
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime

from aiocqhttp.exceptions import ActionFailed
from astrbot.api import logger
from astrbot.api.event import filter
from astrbot.api.star import Star
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
    AiocqhttpMessageEvent,
)

from data.plugins.dafeiyu_guard.main import SELF
from data.plugins.dafeiyu_style.pocket import TZ, quick_answer

API_TIMEOUT = 12


class QQTools(Star):
    def __init__(self, context):
        super().__init__(context)
        self._active = True

    async def terminate(self):
        self._active = False

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE, priority=9100)
    async def on_group(self, event: AiocqhttpMessageEvent):
        if (
            not self._active
            or not isinstance(event, AiocqhttpMessageEvent)
            or event.get_platform_id() != "dafeiyu-qq"
        ):
            return
        gid = str(event.get_group_id() or "")
        bot_id = str(event.get_self_id() or "")
        sender = str(event.get_sender_id() or "")
        raw = event.message_obj.raw_message
        if (
            not all(
                re.fullmatch(r"[1-9][0-9]{0,14}", value)
                for value in (gid, bot_id, sender)
            )
            or sender == bot_id
            or not isinstance(raw, dict)
            or raw.get("post_type") != "message"
            or raw.get("message_type") != "group"
            or (
                str(raw.get("group_id")),
                str(raw.get("self_id")),
                str(raw.get("user_id")),
            )
            != (gid, bot_id, sender)
            or not isinstance(raw.get("message"), list)
        ):
            return

        if bot_id != SELF or len(raw["message"]) > 8:
            return
        words = []
        mentioned = False
        for part in raw["message"]:
            if not isinstance(part, dict) or not isinstance(
                data := part.get("data"), dict
            ):
                return
            if (
                part.get("type") == "at"
                and str(data.get("qq")) == bot_id
                and not mentioned
            ):
                mentioned = True
            elif part.get("type") == "text" and isinstance(data.get("text"), str):
                words.append(data["text"])
            else:
                return
        if not mentioned:
            return
        text = "".join(words).strip()
        if text in ("大肥鱼菜单", "群聊菜单"):
            answer = "🐳 群里 @我就能玩\n「帮我选 面条还是饺子」「掷骰子」「抛硬币」「30天后是周几」\n个人待办、猜数字和树洞请私聊我。"
        else:
            answer = quick_answer(text, datetime.now(TZ).date(), group=True)
        if not answer:
            return
        event.stop_event()
        group_star = self.context.get_registered_star("dafeiyu_group")
        if (
            not group_star
            or not group_star.activated
            or not (group := group_star.star_cls)
        ):
            return
        if gid not in group.groups or not group.group_enabled(gid):
            return
        lock = group.reply_locks.setdefault(gid, asyncio.Lock())
        if lock.locked():
            return

        from data.plugins.dafeiyu_group.main import (
            GROUP,
            NEW_GROUP,
            NEW_TOTAL_HOURLY,
            TIEBA_GROUP,
            TIEBA_TOTAL_HOURLY,
        )

        async with lock:
            now = time.time()
            recent_reply = (
                now - group.last_direct_ts.get(gid, 0)
                < (20 if gid == TIEBA_GROUP else 10)
                or now - group.last_reply_ts.get(gid, 0) < 10
            )
            hourly_limit = {
                TIEBA_GROUP: TIEBA_TOTAL_HOURLY,
                NEW_GROUP: NEW_TOTAL_HOURLY,
            }.get(gid)
            hourly = group.hourly_total.setdefault(gid, [])
            hourly[:] = [stamp for stamp in hourly if now - stamp < 3600]
            daily_limit = group.group_daily_limit(gid)
            if (
                group.quiet_now()
                or now < group.send_block_until.get(gid, 0)
                or recent_reply
                or (hourly_limit is not None and len(hourly) >= hourly_limit)
                or (daily_limit > 0 and group.group_daily_used(gid) >= daily_limit)
                or (gid != GROUP and not group.allow_external_reply(gid))
            ):
                return

            if not self._still_enabled(group_star, group, gid):
                return
            try:
                async with asyncio.timeout(API_TIMEOUT):
                    await event.send(event.plain_result(answer))
            except Exception as exc:
                # Delivery can be uncertain after a timeout. Do not retry.
                group.last_direct_ts[gid] = group.last_reply_ts[gid] = time.time()
                if isinstance(exc, ActionFailed):
                    group.send_fail_count += 1
                    pause = 900 * 2 ** min(group.send_fail_count - 1, 2)
                    group.send_block_until[gid] = time.time() + pause
                logger.warning("QQ tools reply failed: %s", type(exc).__name__)
                return

            stamp = time.time()
            hourly.append(stamp)
            group.last_direct_ts[gid] = group.last_reply_ts[gid] = stamp
            try:
                with closing(sqlite3.connect(group.db_path, timeout=1)) as db, db:
                    db.execute(
                        "INSERT INTO messages(group_id,sender_id,sender_name,role,content,created_at) "
                        "VALUES(?,?,?,?,?,?)",
                        (gid, bot_id, "大肥鱼", "assistant", "[QQ 工具]", stamp),
                    )
                if gid != GROUP:
                    group.bump_external(gid)
            except (OSError, sqlite3.Error, ValueError) as exc:
                logger.warning(
                    "QQ tools reply accounting failed: %s", type(exc).__name__
                )

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE, priority=-100)
    async def suppress_managed_group_fallback(self, event: AiocqhttpMessageEvent):
        """Keep the default agent out of groups owned by GroupCompanion."""
        if (
            not self._active
            or not isinstance(event, AiocqhttpMessageEvent)
            or event.get_platform_id() != "dafeiyu-qq"
            or not event.is_at_or_wake_command
        ):
            return

        group_star = self.context.get_registered_star("dafeiyu_group")
        if (
            not group_star
            or not group_star.activated
            or not (group := group_star.star_cls)
            or str(event.get_group_id() or "") not in group.groups
        ):
            return
        # Respect the per-session plugin list. Run after the music handlers so
        # they can still consume commands or clear their pending selection.
        if any(
            handler.handler_module_path == group_star.module_path
            and handler.handler_name == "on_group"
            for handler in event.get_extra("activated_handlers", [])
        ):
            event.stop_event()

    def _still_enabled(self, group_star, group, gid: str) -> bool:
        """Recheck group membership and runtime after awaiting the QQ API."""
        return (
            self._active
            and self.context.get_registered_star("dafeiyu_group") is group_star
            and group_star.activated
            and group_star.star_cls is group
            and gid in group.groups
            and group.group_enabled(gid)
            and not group.quiet_now()
            and time.time() >= group.send_block_until.get(gid, 0)
        )

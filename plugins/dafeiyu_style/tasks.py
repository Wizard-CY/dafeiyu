"""Private, user-initiated checklists. Task text stays out of model requests."""

import re
from datetime import date
from pathlib import Path

from data.dafeiyu_state import transaction
from data.plugins.dafeiyu_style.calendar_tools import DATE_TOKEN, WEEK, parse_day

TASK_HELP = (
    "我的待办本 📝\n"
    "「待办 明天 交作业」或「记个待办 取快递」\n"
    "也能引用自己发过的文字，说「记为待办」\n"
    "「我的待办」按日期看，「今天的待办」含逾期\n"
    "「完成待办 1」「已完成的待办」「恢复待办 1」\n"
    "「待办 改期 1 下周三」「修改待办 1 去图书馆」「删除待办 1」\n"
    "按北京时间记，最多 12 件，保留最近 8 件已完成的事。只记清单，不会到点发消息。"
)
MAX_OPEN = 12
MAX_DONE = 8
MAX_CHARS = 64
LISTS = {
    "我的待办": "open",
    "待办": "open",
    "待办列表": "open",
    "查看待办": "open",
    "待办清单": "open",
    "待办 查看": "open",
    "我的待办清单": "open",
    "待办 列表": "open",
    "今日待办": "today",
    "今天的待办": "today",
    "待办 今天": "today",
    "已完成的待办": "done",
    "已完成待办": "done",
    "待办 已完成": "done",
    "待办 帮助": "help",
    "待办帮助": "help",
    "待办 怎么用": "help",
}
_ACTION = re.compile(
    r"(?:(?:待办\s+)(完成|删除|恢复|改期|修改)|(?:完成|删除|恢复|改期|修改)待办)"
    r"\s*[#＃]?\s*([0-9]{1,9})(?:\s+(.+))?"
)
_ADD = re.compile(
    r"(?:待办(?:\s+(?:添加|新增))?[\s：:]+|(?:请)?(?:帮我)?(?:记个|记一个|添加|新增|加个|加一条|加|记一条)待办[\s：:]*)"
    r"(.+)",
    re.S,
)
_DUE = re.compile(rf"({DATE_TOKEN})(?:[\s，,：:]+(.*)|(?=[^\s，,：:0-9])(.*))?", re.S)
_SENSITIVE = re.compile(
    r"验证码|动态口令|密码|身份证|银行卡|密钥|私钥|登录码|手机号|[0-9]{8,}|"
    r"(?:^|\W)(?:token|api[ _-]?key|cookie|password|secret)(?:\W|$)|\[CQ:|[\x00-\x08\x0b-\x1f\u202a-\u202e\u2066-\u2069]",
    re.I,
)


def parse_task(text: str) -> tuple[str, str, str] | None:
    """Identify an explicit checklist operation using only top-level text.

    Args:
        text: Trimmed plain message from a verified friend.

    Returns:
        Operation, item identifier and payload, or None for ordinary conversation.
    """
    command = re.sub(r"^[/／]待办", "待办", text)
    short = command.rstrip("。!！?？")
    if short in LISTS:
        return LISTS[short], "", ""
    if short in (
        "记为待办",
        "这条记为待办",
        "把这条记为待办",
        "加入待办",
        "加入我的待办",
    ):
        return "quote", "", ""
    if move := _ACTION.fullmatch(short):
        action, arg = move[1] or short[:2], move[3] or ""
        if (action in ("改期", "修改")) != bool(arg):
            return "help", "", ""
        return action, str(int(move[2])), arg
    if re.match(
        r"^(?:待办\s+(?:完成|删除|恢复|改期|修改|清空|查看|列表|已完成)(?:\s|[0-9#＃]|$)|(?:完成|删除|恢复|改期|修改)待办(?:\s|$))",
        command,
    ):
        return "help", "", ""
    if add := _ADD.fullmatch(command):
        payload = add[1].strip()
        if payload in (
            "新增",
            "添加",
            "怎么用",
            "帮助",
            "列表",
            "清空",
            "删除全部",
            "添加待办",
        ):
            return "help", "", ""
        return "add", "", payload
    if short in ("记个待办", "添加待办", "新增待办", "加个待办"):
        return "help", "", ""
    return None


def run_task(
    path: Path,
    sender: str,
    operation: tuple[str, str, str],
    today: date,
    message_id: str,
) -> str | None:
    """Commit one native message at most once, under the sender's own key.

    Args:
        path: Local atomic JSON store.
        sender: Validated sender account in the configured bot account.
        operation: Checklist operation and its arguments.
        today: Current date in Beijing.
        message_id: Signed OneBot message id for replay suppression.

    Returns:
        The result for this sender, or None for a repeated delivery.
    """
    action, item_id, body = operation
    if action == "help":
        return TASK_HELP
    due = ""
    if action in ("add", "quote", "改期", "修改"):
        if _SENSITIVE.search(body):
            return "这条里可能有隐私信息，我没存。去掉敏感内容再记吧"
        body = " ".join(body.split())
        if action == "改期":
            if body not in ("取消日期", "无日期"):
                try:
                    due = parse_day(body, today).isoformat()
                except (ValueError, OverflowError):
                    return "日期没认出来。可以发「待办 改期 1 下周三」或「待办 改期 1 无日期」"
        elif action == "add":
            if start := _DUE.fullmatch(body):
                try:
                    due = parse_day(start[1], today).isoformat()
                except (ValueError, OverflowError):
                    return "这个日期不在日历上，我没记。核对好日期再发一次吧"
                body = (start[2] or start[3] or "").strip()
            elif re.match(
                r"^(?:[0-9]{1,4}[-/年]|[0-9]+月[0-9]|(?:本|这|下下?|上上?)?(?:周|星期)[一二三四五六七日天]|今天|明天|昨天|大?[前后]天)",
                body,
            ):
                return (
                    "日期和事情之间留个空格吧，比如「待办 明天 取快递」。我先不记这条"
                )
        if action != "改期" and not 1 <= len(body) <= MAX_CHARS:
            return f"每条写 1 到 {MAX_CHARS} 个字吧，比如「待办 明天 还书」。这条还没记"
    with transaction(path) as data:
        state = data.setdefault(sender, {"next": 1, "items": [], "seen": []})
        items = state["items"]
        if message_id in state["seen"]:
            return None
        state["seen"] = (state["seen"] + [message_id])[-32:]
        count = sum(not item["done"] for item in items)
        if action in ("open", "today", "done"):
            return render_tasks(items, today, action)
        if action in ("add", "quote"):
            for item in items:
                if not item["done"] and item["text"] == body and item["due"] == due:
                    return f"这件事记过啦，是 #{item['id']}。发「我的待办」就能看到"
            if count >= MAX_OPEN:
                return f"待办已经有 {MAX_OPEN} 条啦，先完成或删除一条吧"
            number = state["next"]
            state["next"] += 1
            items.append({"id": number, "text": body, "due": due, "done": False})
            when = f"（{due}）" if due else ""
            return f"记下啦，#{number} {body}{when}\n发「我的待办」能查，做完发「完成待办 {number}」。只记清单，不会定时提醒"
        item = next((entry for entry in items if str(entry["id"]) == item_id), None)
        if item is None:
            return f"没找到 #{item_id}，发「我的待办」或「已完成的待办」看看编号吧"
        if action == "删除":
            items.remove(item)
            return f"已从你的清单删除 #{item_id}"
        if action == "完成":
            if item["done"]:
                return f"#{item_id} 已经打过勾啦"
            item["done"] = True
            items.remove(item)
            items.append(item)
            completed = [entry for entry in items if entry["done"]]
            if len(completed) > MAX_DONE:
                items.remove(completed[0])
            tail = f"还剩 {count - 1} 件" if count > 1 else "清单空了，歇一会儿吧"
            return (
                f"✓ #{item_id} {item['text']}\n{tail}。点错了就发「恢复待办 {item_id}」"
            )
        if action == "恢复":
            if not item["done"]:
                return f"#{item_id} 还在待办里呀"
            if count >= MAX_OPEN:
                return f"待办已经有 {MAX_OPEN} 条，先腾个位置吧"
            item["done"] = False
            return f"#{item_id} 放回待办了，{item['text']}"
        if action == "改期" and not item["done"]:
            item["due"] = due
            return f"#{item_id} 改到 {due} 了" if due else f"#{item_id} 的日期去掉啦"
        if action == "修改" and not item["done"]:
            item["text"] = body
            return f"#{item_id} 改好啦，{body}。日期保持不变"
        return f"#{item_id} 已经完成，先发「恢复待办 {item_id}」再修改吧"


def render_tasks(items: list[dict], today: date, view: str) -> str:
    """Render stable item ids and Beijing day offsets for one person's list.

    Args:
        items: One sender's active and recently completed tasks.
        today: Beijing local date.
        view: Open, due today including overdue, or recently completed.

    Returns:
        A single compact QQ text response.
    """
    if view == "done":
        lines = [
            f"✓ #{entry['id']} {entry['text']}"
            for entry in reversed(items)
            if entry["done"]
        ]
        if not lines:
            return "还没有打过勾的待办。做完一件就发「完成待办 编号」"
        return "\n".join(
            [f"已完成 · 保留最近 {MAX_DONE} 条", *lines, "发「恢复待办 编号」放回清单"]
        )
    rows = sorted(
        (entry for entry in items if not entry["done"]),
        key=lambda entry: (entry["due"] or "9999-99-99", entry["id"]),
    )
    if view == "today":
        rows = [row for row in rows if row["due"] and row["due"] <= today.isoformat()]
    if not rows:
        if view == "today":
            return "今天没有到期或逾期的事。发「我的待办」也能看没定日期的"
        return (
            "待办本空空的。发「待办 明天 取快递」，或者引用自己写过的话说「记为待办」"
        )
    title = "今天到期和逾期" if view == "today" else "我的待办"
    lines = [
        f"{title} · {len(rows)} 件（北京时间 {today.month}/{today.day} 周{WEEK[today.weekday()]}）"
    ]
    for row in rows:
        tag = ""
        if row["due"]:
            due = date.fromisoformat(row["due"])
            delta = (due - today).days
            when = (
                f"逾期 {-delta} 天"
                if delta < 0
                else "今天"
                if delta == 0
                else "明天"
                if delta == 1
                else f"还有 {delta} 天"
            )
            tag = f" · {when} {due.month}/{due.day}"
        lines.append(f"#{row['id']} {row['text']}{tag}")
    lines.append(f"做完发「完成待办 {rows[0]['id']}」 · 更多用法看「待办帮助」")
    return "\n".join(lines)

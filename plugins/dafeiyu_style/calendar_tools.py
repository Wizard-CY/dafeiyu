"""Local calendar answers and due dates for the private QQ chat."""

import re
from datetime import date, timedelta

WEEK = "一二三四五六日"
RELATIVE = {
    "大前天": -3,
    "前天": -2,
    "昨天": -1,
    "今天": 0,
    "明天": 1,
    "后天": 2,
    "大后天": 3,
}
ANNUAL = {
    "元旦": (1, 1),
    "五一": (5, 1),
    "国庆": (10, 1),
    "国庆节": (10, 1),
    "你生日": (10, 30),
    "你的生日": (10, 30),
    "大肥鱼生日": (10, 30),
}
MONTH_DAY = r"[0-9]{1,2}月[0-9]{1,2}[日号]?"
WEEKDAY = r"(?:周|星期)[一二三四五六日天]"
RECURRING = re.compile(rf"{MONTH_DAY}|{WEEKDAY}|" + "|".join(ANNUAL))
DATE_TOKEN = (
    rf"(?:(?:[0-9]{{4}}年)?{MONTH_DAY}|(?:这|本|下下?|上上?)?{WEEKDAY}"
    r"|[0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2}"
    r"|[0-9]{1,4}天[前后]|" + "|".join((*RELATIVE, *ANNUAL)) + r")"
)
COUNTDOWN = r"(?:还(?:有|剩下?)|剩下?|(?:已经)?过去了?|已经过了)"
DATE_QUESTION = re.compile(
    rf"(?:(?:距离?|离|到)\s*(?P<target>{DATE_TOKEN})\s*{COUNTDOWN}?(?:几天|多少天|多久)"
    rf"|还有(?:多久|几天|多少天)(?:就)?到\s*(?P<soon>{DATE_TOKEN})"
    rf"|(?P<until>{DATE_TOKEN})\s*{COUNTDOWN}(?:几天|多少天|多久)"
    rf"|(?P<which>{DATE_TOKEN})\s*(?:是|在|的日期是)?(?:星期几|周几|礼拜几|几号|几月几号|哪天|哪一天|几月几日|什么日子)"
    rf"|(?:/日期|日期查询|倒计时|算日期)[\s：:]+(?P<explicit>{DATE_TOKEN}))"
    r"(?:了|呢|呀|啊|啦|来着)*[?？!！。~～]*"
)
DAY_DIFF = re.compile(
    rf"(?:从)?({DATE_TOKEN})\s*(?:到|和|至)\s*({DATE_TOKEN})\s*(?:一共|相差|相隔|差|隔|有|过去了)?(?:几天|多少天)[呢呀啊？?。!！]*"
)


def parse_day(token: str, today: date, *, backward: bool = False) -> date:
    """Resolve one date against the same Beijing day used by the task list.

    Args:
        token: Complete date expression.
        today: Local date, injected for deterministic tests.
        backward: Resolve an unqualified weekday or annual date on or before today.

    Returns:
        A calendar date, using the next occurrence by default.

    Raises:
        ValueError: The expression is invalid, ambiguous or out of range.
    """
    if token in RELATIVE:
        return today + timedelta(days=RELATIVE[token])
    if shift := re.fullmatch(r"([0-9]{1,4})天([前后])", token):
        return today + timedelta(days=int(shift[1]) * (1 if shift[2] == "后" else -1))
    if week := re.fullmatch(
        r"(这|本|下下?|上上?)?(?:周|星期)([一二三四五六日天])", token
    ):
        days = WEEK.index(week[2].replace("天", "日")) - today.weekday()
        if week[1]:
            days += 7 * (week[1].count("下") - week[1].count("上"))
        else:
            days %= -7 if backward else 7
        return today + timedelta(days=days)
    if token in ANNUAL:
        month, day = ANNUAL[token]
    elif numeric := re.fullmatch(r"([0-9]{4})([-/])([0-9]{1,2})\2([0-9]{1,2})", token):
        return date(int(numeric[1]), int(numeric[3]), int(numeric[4]))
    elif zh := re.fullmatch(
        r"(?:([0-9]{4})年)?([0-9]{1,2})月([0-9]{1,2})[日号]?", token
    ):
        month, day = int(zh[2]), int(zh[3])
        if zh[1]:
            return date(int(zh[1]), month, day)
    else:
        raise ValueError("Invalid date expression")
    # A Gregorian leap day may be eight years away across a century boundary.
    for offset in range(9):
        year = today.year - offset if backward else today.year + offset
        if not 1 <= year <= 9999:
            break
        try:
            result = date(year, month, day)
        except ValueError:
            if (month, day) == (2, 29):
                continue
            raise
        if result <= today if backward else result >= today:
            return result
    raise ValueError("No matching calendar date")


def calendar_answer(text: str, today: date) -> str | None:
    """Answer explicit date questions without interpreting ordinary conversation.

    Args:
        text: The sender's own plain text.
        today: Beijing calendar date.

    Returns:
        A date and day count, a correction, or None when unrelated.
    """
    if len(text) > 65:
        return None
    question = re.sub(
        r"^(?:(?:大肥鱼|哦鲸鲸|鲸鲸)[，, ]*)?(?:帮我算(?:算|一下|下)|请问|你知道)?[，, ]*",
        "",
        text,
    )
    match = DATE_QUESTION.fullmatch(question)
    interval = DAY_DIFF.fullmatch(question)
    if not (match or interval):
        return None
    try:
        if interval:
            # Relative words on both sides refer to the same day. Only a
            # recurring date needs the opposite endpoint to resolve its year.
            if RECURRING.fullmatch(interval[2]):
                first = parse_day(interval[1], today)
                second = parse_day(interval[2], first)
            else:
                second = parse_day(interval[2], today)
                anchor = second if RECURRING.fullmatch(interval[1]) else today
                first = parse_day(interval[1], anchor, backward=True)
            return f"{first} 到 {second}，相差 {abs((second - first).days)} 天（不含起始日）"
        token = next(v for v in match.groups() if v)
        target = parse_day(
            token, today, backward="过去" in question or "已经过了" in question
        )
    except (ValueError, OverflowError):
        return "这个日期对不上日历，再看看年月日？比如「2028年2月29日是周几」"
    days = (target - today).days
    stamp = f"{target.year}年{target.month}月{target.day}日，周{WEEK[target.weekday()]}"
    if match["which"]:
        return f"{token}是{stamp}" if token in RELATIVE or "天" in token else stamp
    distance = (
        f"还有 {days} 天"
        if days > 0
        else f"已经过去 {-days} 天"
        if days < 0
        else "就是今天"
    )
    name = "我生日" if token in ("你生日", "你的生日") else token
    return f"{name}（{stamp}），{distance}。按北京时间算的"

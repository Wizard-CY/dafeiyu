"""Fast, offline chat rule checks for CI without a running AstrBot instance."""

from datetime import date

import pytest

from plugins.dafeiyu_group.emotion import classify
from plugins.dafeiyu_style.calendar_tools import calendar_answer, parse_day

TODAY = date(2026, 12, 15)


@pytest.mark.parametrize(("question", "answer"), [
    ("从昨天到明天有几天", "相差 2 天"),
    ("从12月31日到1月1日有几天", "相差 1 天"),
    ("从12月1日到今天有几天", "相差 14 天"),
    ("从2024年2月28日到2024年3月1日相差几天", "相差 2 天"),
    ("离元旦还有几天", "还有 17 天"),
    ("30天后是周几", "周四"),
    ("元旦过去多少天了", "过去 348 天"),
    ("2027年2月29日是星期几", "对不上日历"),
])
def test_calendar(question, answer):
    assert answer in calendar_answer(question, TODAY)


def test_century_skips_invalid_leap_days():
    assert parse_day("2月29日", date(2096, 3, 1)) == date(2104, 2, 29)
    assert parse_day("2月29日", date(2104, 2, 28), backward=True) == date(2096, 2, 29)


@pytest.mark.parametrize("text", ["明天再聊", "今天过得怎么样", "到明天了", "这周六天气怎么样"])
def test_calendar_leaves_ordinary_chat_alone(text):
    assert calendar_answer(text, TODAY) is None


@pytest.mark.parametrize(("text", "label"), [
    ("我不开心", "难过"),
    ("我已经不难过了", "普通"),
    ("我没有生气", "普通"),
    ("哈哈，其实我很难过", "难过"),
    ("刚才好难过，不过现在开心了", "开心"),
])
def test_emotion_negation_and_turns(text, label):
    assert classify(text) == label

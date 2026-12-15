import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import filter
from astrbot.api.star import Star, register
from astrbot.core.agent.message import strip_checkpoint_messages

from ..dafeiyu_group.helper import DECLINE_SEARCH, format_search, needs_search, search_query, web_search

TZ = timezone(timedelta(hours=8))
DAILY_CAP = 40
FOLLOW_UP_SECONDS = 15 * 60
BARE_LOOKUP = re.compile(
    r'(?:好(?:的|啊|呀|吧)?|行(?:啊|吧)?|可以|嗯|那就|那)?[\s，,。]*'
    r'(?:(?:你|帮我|麻烦你|请|就|去|联网|上网)[\s，,]*)*'
    r'(?:搜(?:索|搜)?|查(?:询|查)?)(?:一下|一查|一搜|下|看看|看)?[\s，,。！？!?吧呗]*'
)
SEARCH_OFFER = re.compile(
    r'(?:我(?:可以|能|帮你|来|去)|要不要我|需要(?:我|的话)).{0,12}(?:搜|查)'
)


def _first_text(message):
    """Read the main text of a saved turn, excluding supplemental content."""
    content = message.get('content')
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ''
    return next((part['text'].strip() for part in content
                 if isinstance(part, dict) and part.get('type') == 'text'
                 and isinstance(part.get('text'), str) and part['text'].strip()), '')


@register('dafeiyu_search', 'Local', 'Web search on explicit request (private chats)', '1.1.0')
class WebSearch(Star):
    def __init__(self, context):
        super().__init__(context)
        self.data = Path(__file__).resolve().parents[2]
        self.count_file = self.data / 'dafeiyu_search_count.json'

    def day_count(self):
        try:
            data = json.loads(self.count_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return 0
        today = datetime.now(TZ).date().isoformat()
        return int(data.get('count', 0)) if data.get('day') == today else 0

    def bump(self):
        today = datetime.now(TZ).date().isoformat()
        try:
            self.count_file.write_text(json.dumps({'day': today, 'count': self.day_count() + 1}), encoding='utf-8')
        except OSError as exc:
            logger.warning('Whale search count write failed: %s', type(exc).__name__)

    @filter.on_llm_request()
    async def inject(self, event, req):
        if event.get_platform_id() != 'dafeiyu-qq':
            return
        if event.get_group_id():
            return
        text = (getattr(event, 'message_str', '') or '').strip()
        follow_up = BARE_LOOKUP.fullmatch(text)
        if not (follow_up or needs_search(text)):
            return
        query = '' if follow_up else search_query(text)
        if follow_up:
            conv = req.conversation
            if (conv and conv.user_id == event.unified_msg_origin
                    and 0 <= time.time() - conv.updated_at <= FOLLOW_UP_SECONDS):
                recent = strip_checkpoint_messages(req.contexts)[-2:]
                if (len(recent) == 2 and [item.get('role') for item in recent] == ['user', 'assistant']
                        and SEARCH_OFFER.search(_first_text(recent[1]))
                        and not DECLINE_SEARCH.search(_first_text(recent[1]))):
                    topic = _first_text(recent[0])
                    if topic and not BARE_LOOKUP.fullmatch(topic) and not DECLINE_SEARCH.search(topic):
                        query = search_query(topic) if needs_search(topic) else ' '.join(topic.split())[:60]
        if not query:
            req.system_prompt = (req.system_prompt or '') + '\n# 对方让你联网，但没说搜什么：问一句要查什么，不要瞎编结果。'
            return
        if self.day_count() >= DAILY_CAP:
            req.system_prompt = (req.system_prompt or '') + '\n今天的联网次数已用完。这次没能查，直接说明，别编结果。'
            return
        try:
            results = await asyncio.wait_for(asyncio.to_thread(web_search, query), timeout=9)
        except Exception as exc:
            logger.info('Whale private lookup unavailable: %s', type(exc).__name__)
            results = []
        block = format_search(results)
        if block:
            req.system_prompt = (req.system_prompt or '') + '\n' + block
            self.bump()
            logger.info('Whale private web search: %d results', len(results))
        else:
            req.system_prompt = (req.system_prompt or '') + '\n# 联网没搜到结果：老实说没查到，不要编。'

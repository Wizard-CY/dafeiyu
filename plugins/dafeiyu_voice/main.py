import asyncio
import hashlib
import json
import os
import random
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiohttp
import edge_tts

from astrbot.api import logger
from astrbot.api.event import filter
from astrbot.api.message_components import Plain, Record
from astrbot.api.star import Star, register

from data.plugins.dafeiyu_group import emotion as turn_emotion
from data.plugins.dafeiyu_style.dialogue import VOICE_REFUSAL
from data.plugins.dafeiyu_style.pocket import read_preferences

TZ = timezone(timedelta(hours=8))
OWNER = '1000000001'
FAMILY_GROUP = '1000000002'
DEFAULTS = {
    'enable': False,
    # 'breeze' = local Breeze TTS 2 clone voice, 'edge' = the old Edge TTS path.
    'engine': 'edge',
    'breeze_url': 'http://127.0.0.1:9000',
    'breeze_voice': 'dafeiyu',
    'breeze_instruction': '',
    'breeze_timeout': 20,
    'voice': 'zh-CN-XiaoyiNeural',
    'rate': '+6%',
    'pitch': '+18Hz',
    'private_chance': 0.25,
    'group_chance': 0.05,
    'family_chance': 0.15,
    'max_chars': 40,
    'daily_cap': 30,
}


@register('dafeiyu_voice', 'Local', 'Private and group voice preferences with on-demand speech', '1.1.0')
class Voice(Star):
    def __init__(self, context):
        super().__init__(context)
        self.data = Path(__file__).resolve().parents[2]
        self.config = self.data / 'dafeiyu_voice.json'
        self.group_settings = self.data / 'dafeiyu_group_settings.json'
        self.cache = self.data / 'voice_cache'
        self.count_file = self.data / 'dafeiyu_voice_count.json'
        self.test_flag = self.data / 'dafeiyu_voice.test'
        self.task = None
        self.voice_budget = {}

    async def initialize(self):
        self.cache.mkdir(exist_ok=True)
        self.task = asyncio.create_task(self.test_loop())

    def cfg(self):
        try:
            data = json.loads(self.config.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            data = {}
        merged = dict(DEFAULTS)
        merged.update({k: v for k, v in data.items() if k in DEFAULTS})
        return merged

    def usable(self, text):
        """Tell whether a reply is worth turning into a voice message.

        Args:
            text: Reply text.

        Returns:
            True when the text is short, clean and speakable.
        """
        if not text:
            return False
        limit = int(self.cfg().get('max_chars', 40))
        if len(text) > limit or len(text) < 2:
            return False
        if 'http' in text or 'wx.' in text or text.count('[') > 0:
            return False
        return True

    def day_count(self):
        try:
            data = json.loads(self.count_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return 0
        today = datetime.now(TZ).date().isoformat()
        return int(data.get('count', 0)) if data.get('day') == today else 0

    def bump(self):
        today = datetime.now(TZ).date().isoformat()
        count = self.day_count() + 1
        try:
            self.count_file.write_text(json.dumps({'day': today, 'count': count}, ensure_ascii=False), encoding='utf-8')
        except OSError as exc:
            logger.warning('Whale voice count write failed: %s', type(exc).__name__)

    async def synth(self, text, mood='普通'):
        """Synthesize text into a cached mp3 file.

        A failed local synthesis leaves the reply as text. Only an explicit
        Edge configuration may send text to the remote speech service.

        Args:
            text: Text to speak.
            mood: Conversation emotion label; steers Breeze's delivery and is
                part of the cache key so the same line can sound different.

        Returns:
            Path string, or '' when synthesis failed.
        """
        cfg = self.cfg()
        engine = str(cfg.get('engine') or 'edge').lower()
        voice = cfg['breeze_voice'] if engine == 'breeze' else cfg['voice']
        tone = turn_emotion.voice_tone(mood)
        instruction = '；'.join(part for part in (str(cfg.get('breeze_instruction') or '').strip(), tone) if part)
        digest = hashlib.md5((engine + '|' + voice + '|' + instruction + '|' + cfg['rate'] + cfg['pitch'] + text).encode('utf-8')).hexdigest()[:16]
        path = self.cache / (digest + '.mp3')
        if path.exists() and path.stat().st_size > 2000:
            return str(path)

        audio = None
        if engine == 'breeze':
            try:
                url = str(cfg['breeze_url']).rstrip('/') + '/v1/audio/speech'
                payload = {
                    'model': 'tts-1',
                    'input': text,
                    'voice': str(cfg['breeze_voice']),
                    'response_format': 'mp3',
                }
                if instruction:
                    payload['instructions'] = instruction
                timeout = aiohttp.ClientTimeout(total=float(cfg.get('breeze_timeout') or 20))
                async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as session:
                    async with session.post(url, json=payload) as resp:
                        if resp.status == 200:
                            audio = await resp.read()
                        else:
                            await resp.read()
                            logger.warning('Whale breeze synth HTTP %s', resp.status)
            except Exception as exc:
                logger.warning('Whale breeze synth failed: %s', type(exc).__name__)
            if not audio or len(audio) <= 2000:
                logger.info('Whale local voice unavailable, keeping text')
                return ''

        if audio and len(audio) > 2000:
            tmp = path.with_suffix('.part')
            try:
                tmp.write_bytes(audio)
                os.replace(tmp, path)
            except OSError as exc:
                logger.warning('Whale voice cache write failed: %s', type(exc).__name__)
                return ''
            return str(path)

        if engine != 'edge':
            return ''
        try:
            await edge_tts.Communicate(text, cfg['voice'], rate=cfg['rate'], pitch=cfg['pitch']).save(str(path))
        except Exception as exc:
            logger.warning('Whale voice synth failed: %s', type(exc).__name__)
            return ''
        return str(path) if path.exists() and path.stat().st_size > 2000 else ''

    def quiet(self):
        """Return whether the scheduled silent window is active.

        Returns:
            Always False; the bot stays available around the clock.
        """
        return False

    def group_voice_rate(self, gid):
        """Return a group's voice percentage, where 100 keeps the default."""
        try:
            data = json.loads(self.group_settings.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError, AttributeError):
            return 100
        base = int((data.get('defaults') or {}).get('voice_rate', 100))
        try:
            return max(0, min(200, int((data.get('per_group') or {}).get(str(gid), {}).get('voice_rate', base))))
        except (TypeError, ValueError):
            return max(0, min(200, base))

    # Asking to hear her voice: the next two replies in that session go out as records.
    VOICE_REQUEST = re.compile(
        r'^\s*(?:(?:大肥鱼|哦鲸鲸|鲸鲸)[，, ]*)?(?:麻烦|请)?你?(?:能不能|可不可以|可以|能|再|想不想)?'
        r'(?:给我|帮我|让我|我想|我要|想|我想要|请你|你)?(?:再)?'
        r'(?:(?:发|来|整|录)(?:给我|我)?(?:一|两|几|[12])?(?:条|句|个|段)?(?:语音条?|声音)'
        r'|语音条|(?:用|发)语音(?:回我|回答我|说话|发给我|跟我聊|和我聊|聊|回复我|回复|说|回)'
        r'|听听?你(?:的)?声音|听你说话|(?:说|讲)(?:一|两)?句话)'
        r'(?:给我听听?|听听?|给我|嘛|呗|吧|呀|啦|啊|吗|么|好不好|好吗|行吗|可以吗|谢谢)*[，,。.!！?？~～\s]*$'
    )
    VOICE_BUDGET_TTL = 900

    def voice_budget_left(self, key):
        """Return how many forced voice replies are queued for a session.

        Args:
            key: Session key (unified message origin).

        Returns:
            Remaining count, or 0 when nothing is queued or it went stale.
        """
        entry = self.voice_budget.get(key)
        if not entry:
            return 0
        count, stamp = entry
        if time.time() - stamp > self.VOICE_BUDGET_TTL:
            self.voice_budget.pop(key, None)
            return 0
        return int(count)

    def set_voice_budget(self, key, count):
        """Queue ``count`` voice replies for a session."""
        self.voice_budget[key] = [int(count), time.time()]

    def spend_voice_budget(self, key):
        """Consume one queued voice reply, dropping the entry when it runs out."""
        left = self.voice_budget_left(key)
        if left <= 0:
            return
        if left <= 1:
            self.voice_budget.pop(key, None)
        else:
            self.voice_budget[key] = [left - 1, time.time()]


    @filter.on_decorating_result()
    async def maybe_voice(self, event):
        """Decorate replies returned through AstrBot's normal pipeline.

        Args:
            event: Event with a pending message chain.
        """
        await self.decorate_voice(event, event.get_result())

    async def decorate_voice(self, event, result):
        """Apply the same speech checks to pipeline or directly sent replies.

        Args:
            event: Current private or addressed group event.
            result: Candidate reply chain, modified in place only on success.
        """
        if event.get_platform_id() != 'dafeiyu-qq':
            return
        if result is None or not result.chain:
            return
        getter = getattr(event, 'get_extra', None)
        incoming = str(getattr(event, 'message_str', '') or '')
        group = event.get_group_id()
        key = str(getattr(event, 'unified_msg_origin', '') or group or event.get_sender_id())
        if group:
            key += ':' + str(event.get_sender_id())
        reset_at = getter('dafeiyu_voice_reset') if callable(getter) else 0
        if (key in self.voice_budget and isinstance(reset_at, (float, int))
                and self.voice_budget[key][1] <= reset_at):
            self.voice_budget.pop(key, None)
        if VOICE_REFUSAL.search(incoming):
            self.voice_budget.pop(key, None)
            return
        if callable(getter) and getter('no_voice'):
            return
        cfg = self.cfg()
        if not cfg.get('enable'):
            return
        voice_rate = self.group_voice_rate(group) if group else 100
        if voice_rate <= 0:
            return
        wants = bool(self.VOICE_REQUEST.fullmatch(incoming))
        if (wants and group and not re.search(r'你|鲸|大肥鱼', incoming)
                and not (callable(getter) and getter('dafeiyu_direct'))):
            wants = False
        if wants:
            self.set_voice_budget(key, 2)
            logger.info('Whale voice requested, next 2 eligible replies will use voice')
        forced = self.voice_budget_left(key) > 0
        if not forced and re.search(r'语音(?:条|消息)?(?:怎么|如何|是什么|能不能|听不清|转)|(?:他|她|别人).{0,6}发.{0,4}语音', incoming):
            return
        text = ''.join(part.text for part in result.chain if isinstance(part, Plain)).strip()
        if text in ('我没有权限哦，去联系我主人试试吧！', '应该会的吧，你可以去联系我主人问问呀！'):
            return
        if any(word in text for word in ('主人', '家庭群', '1000000002', '1000000001', '阿姨')) or text.strip().isdigit():
            # Let the text privacy guard handle this instead of speaking it.
            return
        if not self.usable(text):
            if self.VOICE_REQUEST.search(str(getattr(event, 'message_str', '') or '')):
                logger.info('Whale voice request: reply is %d chars, too long to speak', len(text))
            return
        mood = str(getter('turn_emotion') or '普通') if callable(getter) else '普通'
        if self.day_count() >= int(cfg.get('daily_cap', 30)):
            if forced:
                logger.info('Whale forced voice skipped: daily cap reached')
            return
        if group and self.quiet():
            if forced:
                logger.info('Whale forced voice skipped: quiet window')
            return
        if not forced:
            chance = float(cfg.get('group_chance' if group else 'private_chance', 0.1))
            if group == FAMILY_GROUP:
                chance = float(cfg.get('family_chance', 0.15))
            if group:
                chance *= voice_rate / 100
            chance *= turn_emotion.voice_boost(mood)
            if random.random() >= chance:
                return
        if not group:
            prefs = read_preferences(str(event.get_sender_id()))
            if prefs.get('voice_off') or prefs.get('listen_until', 0) > time.time():
                self.voice_budget.pop(key, None)
                return
        path = await self.synth(text, mood)
        if not path or self.day_count() >= int(cfg.get('daily_cap', 30)):
            return
        if group and self.group_voice_rate(group) <= 0:
            return
        # An opt-out can arrive while the local speech engine is rendering.
        if not group:
            prefs = read_preferences(str(event.get_sender_id()))
            if prefs.get('voice_off') or prefs.get('listen_until', 0) > time.time():
                self.voice_budget.pop(key, None)
                return
        chain = []
        replaced = False
        for part in result.chain:
            if isinstance(part, Plain):
                if not replaced:
                    chain.append(Record(file=path, text=text[:80]))
                    replaced = True
            else:
                chain.append(part)
        result.chain = chain
        self.bump()
        if forced:
            self.spend_voice_budget(key)
        logger.info('Whale voice reply prepared as record (%d chars, mood=%s, forced=%s)', len(text), mood, forced)

    async def test_loop(self):
        """Send a one-off voice message when the test flag appears."""
        while True:
            await asyncio.sleep(5)
            if not self.test_flag.exists():
                continue
            try:
                text = self.test_flag.read_text(encoding='utf-8').strip() or '主人，我在呢。'
                self.test_flag.unlink()
                path = await self.synth(text)
                if not path:
                    logger.warning('Whale voice test: synth failed')
                    continue
                client = self.context.get_platform_inst('dafeiyu-qq').get_client()
                uri = 'file:///' + path.replace('\\', '/')
                result = await client.call_action('send_private_msg', user_id=int(OWNER), message=[{'type': 'record', 'data': {'file': uri}}])
                logger.info('Whale voice test sent: %s', str(result)[:120])
            except Exception as exc:
                logger.warning('Whale voice test failed: %s %s', type(exc).__name__, exc)

    async def terminate(self):
        if self.task:
            self.task.cancel()

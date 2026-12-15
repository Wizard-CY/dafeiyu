"""Semantic sticker tags: understand a received sticker, choose one to send.

每张表情包都用视觉模型读一遍，存成一条结构化标签：画面、图中文字、情绪、
标签、发图人想表达的意思、适合什么时候发、能不能发。聊天时用这份标签
判断对方发表情包的意图；自己发的时候按情绪和场景从库里挑合适的。

The module deliberately has no AstrBot imports: the offline batch script and the
drills import it directly.
"""

import base64
import contextlib
import hashlib
import io
import json
import os
import queue
import random
import re
import threading
import time
from datetime import datetime
from pathlib import Path

import requests
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
TAG_FILE = ROOT / 'collected_stickers' / 'tags.json'
LOCK_FILE = TAG_FILE.with_suffix('.json.lock')
VIEW_FILE = ROOT / 'dafeiyu_sticker_tags.json'
CONFIG_FILE = ROOT / 'cmd_config.json'
FISH_DIR = ROOT / 'collected_stickers' / '大肥鱼表情包'
BUILTIN_DIR = ROOT / 'stickers'
COLLECT_DIR = ROOT / 'collected_stickers'
IMAGE_SUFFIX = ('.gif', '.webp', '.png', '.jpg', '.jpeg')
MAX_READ = 12 * 1024 * 1024

EMOTIONS = (
    '开心', '好笑', '无语', '震惊', '疑惑', '生气', '委屈', '得意', '尴尬',
    '累了', '加油', '谢谢', '晚安', '早安', '敷衍', '嘲讽', '害羞', '害怕',
    '馋', '摆烂', '打脸', '求求', '卖萌', '打招呼', '其他',
)
STYLES = ('卡通', '真人', '动物', '文字梗', '截图', '其他')

EMOTION_ALIASES = {
    '高兴': '开心', '快乐': '开心', '喜悦': '开心', '兴奋': '开心', '笑': '好笑',
    '搞笑': '好笑', '幽默': '好笑', '好笑': '好笑', '无奈': '无语', '沉默': '无语',
    '汗': '无语', '尴尬': '尴尬', '吃惊': '震惊', '惊讶': '震惊', '震惊': '震惊',
    '困惑': '疑惑', '疑问': '疑惑', '疑惑': '疑惑', '愤怒': '生气', '气': '生气',
    '难过': '委屈', '伤心': '委屈', '委屈': '委屈', '骄傲': '得意', '得瑟': '得意',
    '得意': '得意', '累': '累了', '疲惫': '累了', '困': '累了', '鼓励': '加油',
    '感谢': '谢谢', '谢': '谢谢', '晚安': '晚安', '早安': '早安', '敷衍': '敷衍',
    '冷淡': '敷衍', '嘲讽': '嘲讽', '阴阳': '嘲讽', '害羞': '害羞', '紧张': '害怕',
    '怕': '害怕', '饿': '馋', '好吃': '馋', '躺平': '摆烂', '摆烂': '摆烂',
    '打脸': '打脸', '求': '求求', '求饶': '求求', '可爱': '卖萌', '卖萌': '卖萌',
    '撒娇': '卖萌', '打招呼': '打招呼', '你好': '打招呼', '其他': '其他',
}
STYLE_ALIASES = {
    '动漫': '卡通', '二次元': '卡通', '插画': '卡通', '漫画': '卡通', '手绘': '卡通',
    '照片': '真人', '真人': '真人', '动物': '动物', '宠物': '动物', '文字': '文字梗',
    '文字梗': '文字梗', '表情包': '其他', '截图': '截图', '其他': '其他',
}
MOOD_WORDS = {
    '开心': ('开心', '高兴', '快乐', '好耶', '太棒', '舒服', '爽', '兴奋', '笑嘻嘻', '愉快'),
    '好笑': ('好笑', '笑死', '搞笑', '233', '哈哈', '绷不住', '乐死', '逗', '笑话'),
    '无语': ('无语', '离谱', '服了', '翻白眼', '沉默', '汗', '什么鬼', '难绷', '懒得'),
    '震惊': ('震惊', '卧槽', '我靠', '吓', '离谱了', '不敢信', '看傻了'),
    '疑惑': ('疑惑', '不懂', '什么情况', '问号', '为啥', '嗯？', '啊？'),
    '生气': ('生气', '气死', '怒了', '火大', '烦', '讨厌', '凶'),
    '委屈': ('委屈', '难过', '伤心', '想哭', '哭', '可怜', '呜呜'),
    '得意': ('得意', '得瑟', '骄傲', '牛吧', '厉害吧', '炫耀', '哼哼'),
    '尴尬': ('尴尬', '社死', '不好意思', '汗颜'),
    '累了': ('累了', '好累', '困', '睡了', '歇会', '躺', '疲惫'),
    '加油': ('加油', '冲', '可以的', '别急', '干巴爹', '支棱'),
    '谢谢': ('谢谢', '谢啦', '感谢', '多谢', '3q'),
    '晚安': ('晚安', '睡了', '睡觉', '明天见'),
    '早安': ('早安', '早上好', '早啊', '起床'),
    '敷衍': ('敷衍', '哦', '嗯', '随便', '都行', '好吧', '行吧'),
    '嘲讽': ('嘲讽', '阴阳', '就这', '菜', '笑你', '不会吧'),
    '害羞': ('害羞', '脸红', '不好意思', '羞'),
    '害怕': ('害怕', '怕', '恐怖', '吓人', '瑟瑟'),
    '馋': ('馋', '饿', '好吃', '流口水', '想吃', '干饭'),
    '摆烂': ('摆烂', '躺平', '不想干', '摸鱼', '罢工', '摆了'),
    '打脸': ('打脸', '翻车', '脸疼', '打自己'),
    '求求': ('求求', '拜托', '求你了', '救命', '球球'),
    '卖萌': ('卖萌', '可爱', '撒娇', '贴贴', '抱抱', '萌'),
    '打招呼': ('打招呼', '你好', '在吗', '嗨', '哈喽'),
}

SYSTEM_PROMPT = (
    '你是表情包识别器。看清图里的人物/动物/物体、动作、文字，'
    '判断这张表情包在聊天里想表达什么。只输出JSON，不要解释。'
)
USER_PROMPT = (
    '规则：图可能是同一张动态表情的连续几帧并排（左上角有红色数字角标1/2/3），'
    '那几帧属于同一个角色的一段动作，要描述动作怎么变，不要说成几个不同角色；'
    '只有明显不同的角色/物体才分开描述。\n'
    '输出严格 JSON：{"caption":"一句话中文描述画面和动作",'
    '"text":"图中文字原样照抄，没有就空串",'
    '"emotion":"只能从这些里选：' + ' '.join(EMOTIONS) + '",'
    '"tags":["3到6个中文标签"],'
    '"intent":"发这张图的人大概想表达什么（口语一句话）",'
    '"use":"大肥鱼什么时候适合发这张图",'
    '"safe":true/false（低俗擦边/血腥/政治敏感/广告二维码/真人隐私就false）,'
    '"style":"只能从这些里选：' + ' '.join(STYLES) + '"}'
)

_QUEUE = queue.Queue()
_QUEUED = set()
_QUEUE_LOCK = threading.Lock()
_WORKER_STARTED = False
_STOP = threading.Event()
_WRITE_LOCK = threading.Lock()
_CFG_CACHE = {'stamp': -1.0, 'value': {}}
_TAGS_CACHE = {'stamp': None, 'value': {}}


def _log(message):
    """Print a timestamped line; the plugin swaps in its own logger when needed."""
    try:
        print('[%s] %s' % (datetime.now().strftime('%H:%M:%S'), message), flush=True)
    except Exception:
        pass


def _read_json(path, default):
    """Read a UTF-8 JSON file, tolerating BOM and malformed content."""
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return default


def config(force=False):
    """Return vision settings merged from the ops file, AstrBot config and env.

    Args:
        force: Re-read the files instead of using the cached copy.

    Returns:
        A dict with ``api_base``, ``model``, ``key``, ``frames``, ``max_side``
        and ``auto_tag``.
    """
    stamp = 0.0
    for path in (VIEW_FILE, CONFIG_FILE):
        try:
            stamp = max(stamp, path.stat().st_mtime)
        except OSError:
            continue
    if not force and stamp == _CFG_CACHE['stamp'] and _CFG_CACHE['value']:
        return dict(_CFG_CACHE['value'])
    ops = _read_json(VIEW_FILE, {})
    if not isinstance(ops, dict):
        ops = {}
    astr = _read_json(CONFIG_FILE, {})
    if not isinstance(astr, dict):
        astr = {}
    api_base, key = '', ''
    for source in astr.get('provider_sources') or []:
        if not isinstance(source, dict):
            continue
        keys = source.get('key') or []
        if isinstance(keys, str):
            keys = [keys]
        if keys:
            key = str(keys[0])
            api_base = str(source.get('api_base') or '')
            break
    model = ''
    for provider in astr.get('provider') or []:
        if isinstance(provider, dict) and provider.get('model'):
            model = str(provider['model'])
            break
    override = os.environ.get('DAFEIYU_STICKER_API') or ops.get('api_base')
    endpoint = str(override or api_base).rstrip('/')
    # Do not send the chat provider's credentials to a different endpoint.
    if endpoint != api_base.rstrip('/'):
        key = ''
    result = {
        'api_base': endpoint,
        'model': os.environ.get('DAFEIYU_STICKER_MODEL') or ops.get('model') or model or 'deepseek-flash',
        'key': os.environ.get('DAFEIYU_STICKER_KEY') or ops.get('key') or key,
        'frames': max(1, min(4, int(ops.get('frames') or 3))),
        'max_side': max(160, min(640, int(ops.get('max_side') or 340))),
        'auto_tag': ops.get('auto_tag') is True,
        'timeout': max(20, min(180, int(ops.get('timeout') or 90))),
    }
    _CFG_CACHE['stamp'] = stamp
    _CFG_CACHE['value'] = result
    return dict(result)


def _rgb(frame):
    """Convert one sprite frame to RGB on a white background."""
    if frame.mode in ('RGBA', 'LA') or (frame.mode == 'P' and 'transparency' in frame.info):
        rgba = frame.convert('RGBA')
        canvas = Image.new('RGB', rgba.size, (255, 255, 255))
        canvas.paste(rgba, mask=rgba.split()[-1])
        return canvas
    return frame.convert('RGB')


def decode_view(raw, frames=3, max_side=340):
    """Build one JPEG showing several frames of an animated sticker.

    Args:
        raw: Encoded image bytes.
        frames: How many frames to sample.
        max_side: Longest edge of each sampled frame.

    Returns:
        A (jpeg_bytes, total_frame_count) tuple; jpeg_bytes is b'' on failure.
    """
    try:
        with Image.open(io.BytesIO(raw)) as image:
            total = max(1, int(getattr(image, 'n_frames', 1) or 1))
            if total <= frames:
                indexes = list(range(total))
            else:
                indexes = sorted({0, total // 2, total - 1})
                while len(indexes) < frames:
                    for candidate in range(1, total - 1):
                        if candidate not in indexes:
                            indexes.append(candidate)
                            break
                    else:
                        break
                indexes = sorted(indexes)[:frames]
            tiles = []
            for index in indexes:
                try:
                    image.seek(index)
                    tile = _rgb(image).copy()
                except Exception:
                    continue
                tile.thumbnail((max_side, max_side))
                tiles.append(tile)
        if not tiles:
            return b'', total
        gap = 6
        width = sum(tile.width for tile in tiles) + gap * (len(tiles) - 1)
        height = max(tile.height for tile in tiles)
        canvas = Image.new('RGB', (max(1, width), max(1, height)), (245, 245, 245))
        draw = ImageDraw.Draw(canvas)
        left = 0
        for order, tile in enumerate(tiles):
            canvas.paste(tile, (left, 0))
            if len(tiles) > 1:
                draw.rectangle([left + 2, 2, left + 13, 14], fill=(255, 255, 255))
                draw.text((left + 5, 2), str(order + 1), fill=(200, 0, 0))
            left += tile.width + gap
        buffer = io.BytesIO()
        canvas.save(buffer, 'JPEG', quality=80)
        return buffer.getvalue(), total
    except Exception:
        return b'', 0


def dhash(raw):
    """Return a 256-bit difference hash for near-duplicate matching."""
    try:
        with Image.open(io.BytesIO(raw)) as image:
            pixels = list(_rgb(image).convert('L').resize((17, 16)).tobytes())
    except Exception:
        return None
    bits = 0
    for y in range(16):
        row = y * 17
        for x in range(16):
            bits = (bits << 1) | (1 if pixels[row + x] > pixels[row + x + 1] else 0)
    return bits


def rms(raw, other_raw):
    """Compare two images by root-mean-square difference on a 64x64 grid."""
    try:
        with Image.open(io.BytesIO(raw)) as left, Image.open(io.BytesIO(other_raw)) as right:
            a = _rgb(left).convert('L').resize((64, 64))
            b = _rgb(right).convert('L').resize((64, 64))
            ia, ib = a.tobytes(), b.tobytes()
        return (sum((x - y) ** 2 for x, y in zip(ia, ib)) / len(ia)) ** 0.5
    except Exception:
        return None


def md5_key(raw):
    """Return the 16-character key used for one sticker."""
    return hashlib.md5(raw).hexdigest()[:16]


def parse_payload(text):
    """Extract the JSON object from a model reply, tolerating chatter."""
    body = str(text or '')
    start = body.find('{')
    end = body.rfind('}')
    if start < 0 or end <= start:
        return {}
    try:
        parsed = json.loads(body[start:end + 1])
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _pick_enum(value, options, aliases, default):
    text = str(value or '').strip().strip('。.')
    if text in options:
        return text
    for key, target in aliases.items():
        if key and key in text:
            return target
    return default


def _clean_text(value, limit):
    text = re.sub(r'\s+', ' ', str(value or '')).strip()
    return text[:limit]


def normalize_payload(payload):
    """Validate and clamp one raw vision result.

    Args:
        payload: Parsed JSON from the vision model.

    Returns:
        A clean record body, or {} when the reply is unusable.
    """
    if not isinstance(payload, dict):
        return {}
    caption = _clean_text(payload.get('caption'), 160)
    if len(caption) < 2:
        return {}
    tags = []
    for tag in payload.get('tags') or []:
        text = _clean_text(tag, 12)
        if text and text not in tags:
            tags.append(text)
        if len(tags) >= 6:
            break
    return {
        'caption': caption,
        'text': _clean_text(payload.get('text'), 120),
        'emotion': _pick_enum(payload.get('emotion'), EMOTIONS, EMOTION_ALIASES, '其他'),
        'tags': tags,
        'intent': _clean_text(payload.get('intent'), 120),
        'use': _clean_text(payload.get('use'), 120),
        'safe': payload.get('safe') is True,
        'style': _pick_enum(payload.get('style'), STYLES, STYLE_ALIASES, '其他'),
    }


def vision_tag(raw, cfg=None):
    """Ask the vision model what one sticker means.

    Args:
        raw: Encoded image bytes.
        cfg: Optional settings dict from :func:`config`.

    Returns:
        A clean record body, or {} when the call failed.
    """
    cfg = cfg or config()
    if not cfg.get('key') or not cfg.get('api_base'):
        _log('tag skipped: missing endpoint or key')
        return {}
    view, total = decode_view(raw, cfg.get('frames', 3), cfg.get('max_side', 340))
    if not view:
        _log('tag skipped: image could not be decoded')
        return {}
    payload = {
        'model': cfg['model'],
        'messages': [
            {'role': 'system', 'content': SYSTEM_PROMPT},
            {'role': 'user', 'content': [
                {'type': 'text', 'text': USER_PROMPT},
                {'type': 'image_url',
                 'image_url': {'url': 'data:image/jpeg;base64,' + base64.b64encode(view).decode('ascii')}},
            ]},
        ],
        'max_tokens': 1600,
        'temperature': 0.2,
    }
    url = cfg['api_base'] + '/chat/completions'
    headers = {'Authorization': 'Bearer ' + cfg['key'], 'Content-Type': 'application/json'}
    for attempt in range(3):
        # 推理模型偶尔把预算全花在思考上；后两次放宽，避免整张图白跑。
        payload['max_tokens'] = (1600, 2400, 4000)[attempt]
        try:
            response = requests.post(url, json=payload, headers=headers, timeout=cfg.get('timeout', 90))
            if response.status_code != 200:
                _log('tag http %s' % response.status_code)
                time.sleep(1.5 * (attempt + 1))
                continue
            choice = (response.json().get('choices') or [{}])[0]
            message = choice.get('message') or {}
            body = normalize_payload(parse_payload(message.get('content')))
            if body:
                body['frames'] = total
                return body
            body = normalize_payload(parse_payload(message.get('reasoning_content')))
            if body:
                body['frames'] = total
                return body
            _log('tag reply unusable (%s)' % choice.get('finish_reason'))
        except requests.RequestException as exc:
            _log('tag request failed: %s' % type(exc).__name__)
            time.sleep(1.5 * (attempt + 1))
        except (ValueError, KeyError, IndexError) as exc:
            _log('tag reply broken: %s' % type(exc).__name__)
    return {}


@contextlib.contextmanager
def _write_guard():
    """Serialise writes to tags.json across threads and processes."""
    with _WRITE_LOCK:
        deadline = time.time() + 15
        handle = None
        while handle is None:
            try:
                handle = os.open(str(LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(handle, str(os.getpid()).encode('ascii'))
            except FileExistsError:
                if time.time() > deadline:
                    with contextlib.suppress(OSError):
                        LOCK_FILE.unlink()
                    deadline = time.time() + 5
                    continue
                time.sleep(0.05)
            except OSError:
                break
        try:
            yield
        finally:
            if handle is not None:
                with contextlib.suppress(OSError):
                    os.close(handle)
                with contextlib.suppress(OSError):
                    LOCK_FILE.unlink()


def _read_tags():
    """Read the tag store from disk without touching the cache."""
    data = _read_json(TAG_FILE, {})
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}


def load_tags():
    """Return the whole tag store keyed by sticker md5 (cached by file mtime)."""
    try:
        stat = TAG_FILE.stat()
    except OSError:
        return {}
    stamp = (str(TAG_FILE), stat.st_mtime_ns, stat.st_size)
    if _TAGS_CACHE['stamp'] == stamp:
        return _TAGS_CACHE['value']
    value = _read_tags()
    _TAGS_CACHE['stamp'] = stamp
    _TAGS_CACHE['value'] = value
    return value


def save_tags(updates):
    """Merge new records into tags.json atomically.

    Args:
        updates: Mapping of md5 key to record.
    """
    if not updates:
        return
    with _write_guard():
        data = _read_tags()
        data.update({str(k): v for k, v in updates.items() if isinstance(v, dict)})
        TAG_FILE.parent.mkdir(parents=True, exist_ok=True)
        temp = TAG_FILE.with_suffix('.json.tmp')
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(temp, TAG_FILE)
        try:
            stat = TAG_FILE.stat()
            _TAGS_CACHE['stamp'] = (str(TAG_FILE), stat.st_mtime_ns, stat.st_size)
            _TAGS_CACHE['value'] = data
        except OSError:
            _TAGS_CACHE['stamp'] = None


def resolve(relative):
    """Accept only local image files within the two sticker directories."""
    text = str(relative or '').replace('\\', '/')
    item = Path(text)
    if item.anchor or '..' in item.parts or item.suffix.lower() not in IMAGE_SUFFIX:
        return ROOT
    try:
        path = (ROOT / item).resolve()
    except (OSError, RuntimeError, ValueError):
        return ROOT
    return path if path.is_relative_to(COLLECT_DIR) or path.is_relative_to(BUILTIN_DIR) else ROOT


def relpath(path):
    """Store a path relative to the AstrBot data folder, with forward slashes."""
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except (ValueError, OSError):
        return Path(path).as_posix()


def lookup(raw, records=None):
    """Find the tag record matching an image, allowing re-encoded copies.

    Args:
        raw: Encoded image bytes.
        records: Optional preloaded store.

    Returns:
        A (key, record) tuple; (``''``, {}) when nothing matches.
    """
    records = load_tags() if records is None else records
    key = md5_key(raw)
    if key in records:
        return key, records[key]
    fingerprint = dhash(raw)
    if fingerprint is None:
        return '', {}
    best = None
    for old_key, record in records.items():
        old_hash = record.get('hash') or ''
        if not old_hash:
            continue
        try:
            distance = (int(old_hash, 16) ^ fingerprint).bit_count()
        except ValueError:
            continue
        if distance > 12:
            continue
        path = resolve(record.get('file'))
        if not path.is_file():
            continue
        try:
            other = path.read_bytes()
        except OSError:
            continue
        diff = rms(raw, other)
        if diff is not None and diff <= 8 and (best is None or distance < best[0]):
            best = (distance, old_key)
    if best is None:
        return '', {}
    return best[1], records[best[1]]


def tag_record(path, scope, cfg=None, force=False, records=None):
    """Read one sticker file with the vision model and store its tags.

    Args:
        path: Sticker file path.
        scope: ``builtin``, ``collected`` or ``fish``.
        cfg: Optional settings dict.
        force: Re-tag even when a record already exists.
        records: Optional preloaded store.

    Returns:
        The stored record, or {} when it could not be tagged.
    """
    path = Path(path)
    try:
        if not path.is_file() or path.stat().st_size > MAX_READ:
            return {}
        raw = path.read_bytes()
    except OSError:
        return {}
    key = md5_key(raw)
    stored = load_tags() if records is None else records
    if not force and key in stored:
        return stored[key]
    body = vision_tag(raw, cfg)
    if not body:
        return {}
    fingerprint = dhash(raw)
    record = dict(body)
    record.update({
        'file': relpath(path),
        'scope': scope,
        'md5': key,
        'hash': format(fingerprint, '064x') if fingerprint is not None else '',
        'size': len(raw),
        'at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'v': 1,
    })
    save_tags({key: record})
    if isinstance(stored, dict):
        stored[key] = record
    return record


def describe(record):
    """Return a compact Chinese description of one tagged sticker."""
    if not isinstance(record, dict):
        return ''
    parts = []
    caption = _clean_text(record.get('caption'), 90)
    text = _clean_text(record.get('text'), 50)
    intent = _clean_text(record.get('intent'), 70)
    if caption:
        parts.append('画面：' + caption)
    if text:
        parts.append('图上文字「' + text + '」')
    if intent:
        parts.append('大概意思：' + intent)
    return '；'.join(parts)


def hint(record, who='对方'):
    """Build the line injected into a chat prompt for a received sticker."""
    body = describe(record)
    if not body:
        return ''
    emotion = str(record.get('emotion') or '').strip()
    if emotion and emotion != '其他':
        body += '；情绪：' + emotion
    return ('（%s这条是表情包。%s。按这个意思接话，不要解说图片，'
            '也别把图里的文字当成他打的字。）' % (who, body))


def send_ok(record):
    """Tell whether a sticker is safe and appropriate to send.

    Args:
        record: One tag record.

    Returns:
        True when the sticker may be sent to chat.
    """
    if not isinstance(record, dict) or not record.get('caption'):
        return False
    if record.get('safe') is not True:
        return False
    if str(record.get('style') or '') in ('真人', '截图'):
        return False
    blob = str(record.get('text') or '') + str(record.get('caption') or '')
    if re.search(r'\d{5,}', blob):
        return False
    return True


def moods_in(text):
    """Return the emotions that the given Chinese text hints at."""
    body = str(text or '')
    hits = []
    for emotion, words in MOOD_WORDS.items():
        if any(word in body for word in words):
            hits.append(emotion)
    return hits


def _score(record, query, mood, wanted, chunks, rng):
    score = rng.random() * 1.5
    emotion = str(record.get('emotion') or '')
    if mood and emotion == mood:
        score += 8
    if mood and mood in str(record.get('use') or ''):
        score += 2
    tags = [str(tag) for tag in record.get('tags') or []]
    caption = str(record.get('caption') or '')
    intent = str(record.get('intent') or '')
    if emotion in wanted:
        score += 6
    for tag in tags:
        if tag and tag in query:
            score += 3
    for chunk in chunks:
        if chunk in caption or chunk in intent or any(chunk in tag for tag in tags):
            score += 2.5
    if record.get('scope') == 'fish':
        score += 0.6
    elif record.get('scope') == 'builtin':
        score += 0.4
    return score


def pick(query='', mood='', avoid=(), exclude=(), limit=1, records=None, scopes=None):
    """Choose stickers that fit a mood or topic.

    Args:
        query: Text the sticker should accompany (reply or request).
        mood: Preferred emotion tag.
        avoid: Keys or file paths that were used recently.
        exclude: Additional keys to skip.
        limit: How many stickers to return.
        records: Optional preloaded store.
        scopes: Optional allowed scopes.

    Returns:
        A list of absolute path strings, best first.
    """
    records = load_tags() if records is None else records
    avoid = {str(item) for item in avoid or () if item}
    exclude = {str(item) for item in exclude or () if item}
    rng = random.Random()
    wanted = set(moods_in(query))
    chunks = re.findall(r'[\u4e00-\u9fff]{2,4}', query) if query else []
    candidates = []
    for key, record in records.items():
        if not isinstance(record, dict) or key in exclude or record.get('file') in avoid:
            continue
        if scopes and record.get('scope') not in scopes:
            continue
        if not send_ok(record):
            continue
        candidates.append((_score(record, query, mood, wanted, chunks, rng), str(record.get('file') or '')))
    if not candidates:
        return []
    candidates.sort(key=lambda item: item[0], reverse=True)
    chosen = []
    for _, relative in candidates:
        if not relative:
            continue
        path = str(resolve(relative))
        if path in avoid or path in chosen:
            continue
        if not Path(path).is_file():
            continue
        chosen.append(path)
        if len(chosen) >= max(1, int(limit)):
            break
    return chosen


def choose_from(paths, query='', mood='', avoid=(), limit=1, records=None):
    """Rank an existing candidate list by its tags.

    Args:
        paths: Candidate sticker paths (absolute or relative to the data folder).
        query: Text the sticker should accompany.
        mood: Preferred emotion tag.
        avoid: Recent stickers to skip.
        limit: How many paths to return.
        records: Optional preloaded store.

    Returns:
        A list of path strings, best first; unknown stickers are kept at the end.
    """
    records = load_tags() if records is None else records
    by_file = {str(record.get('file') or ''): record for record in records.values()}
    avoid = {str(item) for item in avoid or () if item}
    rng = random.Random()
    wanted = set(moods_in(query))
    chunks = re.findall(r'[\u4e00-\u9fff]{2,4}', query) if query else []
    ranked, unknown = [], []
    for item in paths or ():
        path = Path(item)
        if str(path) in avoid or not path.is_file():
            continue
        record = by_file.get(relpath(path))
        if record is None:
            unknown.append((rng.random(), str(path)))
            continue
        if not send_ok(record):
            continue
        ranked.append((_score(record, query, mood, wanted, chunks, rng), str(path)))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    ordered = [path for _, path in ranked] + [path for _, path in unknown]
    return ordered[:max(1, int(limit))]


def stats(records=None):
    """Return counters describing the tag store."""
    records = load_tags() if records is None else records
    result = {'total': len(records), 'safe': 0, 'emotions': {}, 'scopes': {}}
    for record in records.values():
        if send_ok(record):
            result['safe'] += 1
        emotion = str(record.get('emotion') or '其他')
        result['emotions'][emotion] = result['emotions'].get(emotion, 0) + 1
        scope = str(record.get('scope') or '')
        result['scopes'][scope] = result['scopes'].get(scope, 0) + 1
    return result


def sticker_files(scopes=('builtin', 'collected', 'fish')):
    """List every sticker file in the library.

    Args:
        scopes: Which folders to include.

    Returns:
        A list of (path, scope) tuples.
    """
    found = []
    if 'builtin' in scopes and BUILTIN_DIR.is_dir():
        found.extend((path, 'builtin') for path in sorted(BUILTIN_DIR.iterdir())
                     if path.is_file() and path.suffix.lower() in IMAGE_SUFFIX)
    if 'fish' in scopes and FISH_DIR.is_dir():
        found.extend((path, 'fish') for path in sorted(FISH_DIR.iterdir())
                     if path.is_file() and path.suffix.lower() in IMAGE_SUFFIX)
    if 'collected' in scopes and COLLECT_DIR.is_dir():
        for path in sorted(COLLECT_DIR.rglob('*')):
            if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIX:
                continue
            if FISH_DIR in path.parents:
                continue
            found.append((path, 'collected'))
    return found


def untagged(limit=0, scopes=('builtin', 'collected', 'fish'), records=None):
    """List library stickers that have no tag record yet.

    Args:
        limit: Stop after this many entries; 0 means no limit.
        scopes: Which folders to scan.
        records: Optional preloaded store.

    Returns:
        A list of (path, scope) tuples.
    """
    records = load_tags() if records is None else records
    missing = []
    for path, scope in sticker_files(scopes):
        stem = path.stem.lower()
        if re.fullmatch(r'[0-9a-f]{16}', stem):
            key = stem
        else:
            try:
                key = md5_key(path.read_bytes())
            except OSError:
                continue
        if key in records:
            continue
        missing.append((path, scope))
        if limit and len(missing) >= limit:
            break
    return missing


def _worker_loop():
    """Tag queued stickers one by one in a daemon thread."""
    while not _STOP.is_set():
        try:
            path, scope = _QUEUE.get(timeout=5)
        except queue.Empty:
            continue
        try:
            if not config().get('auto_tag', False):
                continue
            record = tag_record(path, scope)
            if record:
                _log('tagged %s: %s' % (Path(path).name, record.get('emotion')))
        except Exception as exc:  # noqa: BLE001 - keep the worker alive
            _log('tag worker error: %s' % type(exc).__name__)
        finally:
            with _QUEUE_LOCK:
                _QUEUED.discard(str(path))
            _QUEUE.task_done()


def enqueue(path, scope='collected'):
    """Queue one newly collected sticker for background tagging.

    Args:
        path: Sticker file path.
        scope: Folder scope, normally ``collected``.
    """
    if not config().get('auto_tag', False):
        return
    path = Path(path)
    if not path.is_file():
        return
    try:
        key = md5_key(path.read_bytes())
    except OSError:
        return
    if key in load_tags():
        return
    text = str(path)
    with _QUEUE_LOCK:
        if text in _QUEUED:
            return
        _QUEUED.add(text)
    _QUEUE.put((path, scope))
    start_worker()


def start_worker():
    """Start the background tagging thread once."""
    global _WORKER_STARTED
    with _QUEUE_LOCK:
        if _WORKER_STARTED or not config().get('auto_tag', False):
            return
        _WORKER_STARTED = True
    thread = threading.Thread(target=_worker_loop, name='sticker-tagger', daemon=True)
    thread.start()


def backfill(limit=20, scopes=('collected', 'fish'), records=None):
    """Queue a few untagged stickers so the library catches up slowly.

    Args:
        limit: Maximum number queued this run.
        scopes: Which folders to scan.
        records: Optional preloaded store.

    Returns:
        How many stickers were queued.
    """
    if not config().get('auto_tag', False):
        return 0
    missing = untagged(limit=limit, scopes=scopes, records=records)
    for path, scope in missing:
        enqueue(path, scope)
    return len(missing)


def pending():
    """Return how many stickers are waiting in the tagging queue."""
    return _QUEUE.qsize()


def shutdown():
    """Ask the background worker to stop after the current sticker."""
    _STOP.set()

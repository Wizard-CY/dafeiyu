"""One conversation-level emotion label per turn, shared by text, voice and stickers.

The label is guessed from the *incoming* message before the model runs, stored on
the event as ``turn_emotion``, and reused when the reply is decorated, so all
three output channels agree on what the turn feels like.

Everything here is pure stdlib: drills and scripts can import it without AstrBot.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))

# Ordered: the first label whose words appear wins. Anger and sadness are
# checked before amusement so "笑死，气死我了" still counts as angry.
SIGNALS = (
    ('生气', ('气死', '烦死', '妈的', '滚开', '给我滚', '受不了', '讨厌', '气人', '别烦', '烦不烦', '有病', '闭嘴', '火大', '怒了', '生气', '气炸了')),
    ('难过', ('难过', '想哭', '哭死', '委屈', '伤心', '心累', '崩了', '难受', '失落', '破防', '呜呜', '心里堵', '失望', '心情差', '好孤独', '好沮丧', '很沮丧')),
    ('害怕', ('害怕', '好怕', '恐怖', '吓人', '瑟瑟', '不敢', '吓死', '好紧张', '很紧张', '焦虑', '慌了')),
    ('撒娇', ('抱抱', '亲亲', '贴贴', '陪我', '理我', '不理你', '要嘛', '人家', '求你了', '拜托啦', '哼')),
    ('累', ('累死', '困死', '好累', '很累', '有点累', '累了', '困了', '想睡', '熬夜', '加班', '顶不住', '撑不住', '没力气', '撑不动')),
    ('好笑', ('笑死', '哈哈哈', '哈哈', '绷不住', '笑不活', '乐死', '太逗', '233', '笑死我了', '乐了')),
    ('开心', ('开心', '好耶', '太好了', '好爽', '真爽', '喜欢', '好棒', '真棒', '太棒', '嘿嘿', '嘻嘻', '牛啊', '真赞', '美滋滋', '高兴', '好快乐')),
    ('惊讶', ('卧槽', '我去', '真的假的', '震惊', '天啊', '居然', '啥玩意', '不会吧', '我靠', '离谱了')),
    ('无语', ('无语', '难绷', '什么鬼', '翻白眼', '懒得说', '沉默', '离大谱', '服了', '离谱')),
)

# Very short, stand-alone replies that read as brushed-off.
COLD_EXACT = ('哦', '嗯', '行吧', '随便', '呵呵', '算了', '好吧')
_NEGATED = re.compile(
    r'(?:不再|没那么|并没有|没有|并非|并不|不是|一点也不|没|不|别|不用|不要)'
    r'(?:太|很|怎么|那么|再|会|想要|想)?'
    r'(?:难过|伤心|委屈|想哭|哭|害怕|生气|难受|讨厌|焦虑|紧张|失落|失望|喜欢|加班|熬夜|困了|累了|害羞|想睡|好笑|开心|高兴)'
)
_LOW = re.compile(r'不(?:太|怎么|是很|那么)?(?:开心|高兴|快乐)|心情(?:不(?:太|怎么)?好|很差|低落|糟透了)|开心不起来')
_PIVOT = re.compile(r'(?:但是|不过|可我|可是|然而|其实|现在却|但我|反而|还好后来|现在已经)')

MOOD_MAP = {
    '开心': '开心',
    '好笑': '好笑',
    '生气': '生气',
    '难过': '委屈',
    '惊讶': '震惊',
    '无语': '无语',
    '累': '累了',
    '撒娇': '卖萌',
    '害怕': '害怕',
    '冷淡': '敷衍',
    '普通': '',
}

BOOST = {
    '开心': 1.15,
    '好笑': 1.2,
    '生气': 0.9,
    '难过': 0.7,
    '惊讶': 1.1,
    '无语': 1.1,
    '累': 0.8,
    '撒娇': 1.2,
    '害怕': 0.6,
    '冷淡': 0.5,
    '普通': 1.0,
}

CUE = {
    '开心': '对方这轮情绪是开心，你跟着松快一点，可以接梗、短句吐槽，别一本正经。',
    '好笑': '对方在笑，顺着这个乐劲儿接，别解释笑话、也别泼冷水。',
    '生气': '对方有火气，接住具体让人烦的那件事，别煽风点火、说教或拿对方打趣。',
    '难过': '对方情绪低，先接住具体的委屈。语气软，句子短；没问办法就先陪着，对方主动求助再给一个可行的小步骤。',
    '惊讶': '对方被惊到了，跟着惊讶一下就好，自然点，别科普。',
    '无语': '对方在吐槽离谱事，你跟着无语/嫌弃，短句，别认真分析。',
    '累': '对方累了/困了，你收着点：短、轻，别拉长聊。',
    '撒娇': '对方在黏你/撒娇，可以嘴硬一下但不冷场，别一本正经。',
    '害怕': '对方有些紧张，先接住他的担心，不吓唬人、不打包票，别开玩笑。',
    '冷淡': '这是很短的回应，看上句有没有在等对方确认。有就接着做，没有就轻轻收住，别猜他在生气。',
    '普通': '',
}

VOICE = {
    '开心': '语气轻快，尾音上扬，语速稍快，带点笑',
    '好笑': '带笑声说话，气息松，语速快',
    '生气': '语气冲，语速快，压着火，不要拖',
    '难过': '声音放轻放慢，带点心疼，别用力',
    '惊讶': '提气，音调往上，语速快',
    '无语': '平淡，尾音拖一点，带嫌弃',
    '累': '有气无力，慢，含糊，句尾往下掉',
    '撒娇': '声音软，黏，尾音拖长',
    '害怕': '声音小，气声多一点，收着说',
    '冷淡': '短促，平，收着说',
}

# How often a voice note fits the turn: brushing someone off rarely deserves one.
VOICE_BOOST = {
    '冷淡': 0.3,
    '生气': 0.7,
    '害怕': 0.8,
    '难过': 0.9,
}

# Delivery when the turn is emotionally neutral: follow her own body clock.
BY_HOUR = (
    (6, '困，声音低，懒，句子短'),
    (9, '刚醒，嗓子有点哑，慢半拍'),
    (12, '正常，语速一般'),
    (14, '刚吃完饭，懒懒的，没力气'),
    (18, '精神一般，随意'),
    (22, '精神好，语速正常偏快'),
    (24, '夜里，声音低，困但撑着'),
)


def classify(text: str) -> str:
    """Guess the emotion of one incoming message.

    Args:
        text: Raw message text.

    Returns:
        A label from ``CUE`` (``'普通'`` when nothing matches).
    """
    body = str(text or '')
    if not body.strip():
        return '普通'
    stripped = body.strip().strip('。.!！?？~～,，、 ')
    if stripped in COLD_EXACT:
        return '冷淡'
    if stripped == '滚':
        return '生气'
    if stripped in ('棒', '赞', '爽'):
        return '开心'
    # Prefer the actual feeling after a contrast. A neutral trailing clause
    # does not erase distress, but an explicit recovery does.
    for clause in reversed(_PIVOT.split(stripped)):
        if re.search(r'(?:已经|现在|终于|好多|好点|没事)(?:好多了|没事了|缓过来了|好了|了)[啊呀哦啦！。]*$', clause):
            return '普通'
        if _LOW.search(clause):
            return '难过'
        if '不爽' in clause:
            return '生气'
        neutralized = _NEGATED.sub('', clause)
        for label, words in SIGNALS:
            if any(word in neutralized for word in words):
                return label
        if neutralized != clause:
            return '普通'
    return '普通'


def text_cue(label: str) -> str:
    """Return the one-line prompt hint for a label, or '' for neutral."""
    return CUE.get(label, '')


def sticker_mood(label: str) -> str:
    """Map a conversation label onto the sticker library's emotion enum."""
    return MOOD_MAP.get(label, '')


def sticker_boost(label: str) -> float:
    """Return the multiplier applied to the sticker send chance."""
    return BOOST.get(label, 1.0)


def voice_boost(label: str) -> float:
    """Return the multiplier applied to the voice send chance."""
    return VOICE_BOOST.get(label, 1.0)


def voice_tone(label: str, now: datetime | None = None) -> str:
    """Return a Breeze TTS delivery instruction for this turn.

    Args:
        label: Conversation emotion label.
        now: Optional clock for the neutral fallback; defaults to Asia/Shanghai.

    Returns:
        A short Chinese instruction, or '' when nothing is known.
    """
    tone = VOICE.get(label, '')
    if tone:
        return tone
    moment = now or datetime.now(TZ)
    for limit, line in BY_HOUR:
        if moment.hour < limit:
            return line
    return BY_HOUR[-1][1]

"""Private chat cues derived from the current turn and bounded recent context."""

import re
import time
from dataclasses import dataclass

from astrbot.core.agent.message import strip_checkpoint_messages
from data.plugins.dafeiyu_group import emotion
from data.plugins.dafeiyu_group.helper import STICKER_REFUSAL, length_hint, needs_search
from data.plugins.dafeiyu_quota.main import CRISIS_TERMS
from data.plugins.dafeiyu_style.pocket import read_preferences

TASK = re.compile(
    r"翻译|译成|翻成|改写|润色|校对|排版|逐句|逐字|分点|分行|列出|列个|列一下|列一份|整理成|"
    r"(?:写|起草|拟|生成|做).{0,12}(?:报告|周报|总结|文案|邮件|通知|作文|提纲|简历|计划|清单|邀请函|表格|海报|步骤|公式|代码)|"
    r"帮我(?:写|改|算|整理|解|检查|分析|总结|列)|(?:这|那)道题|(?:解|讲|做|看)[下个一]{0,2}这题|"
    r"解题|计算一下|算一下|怎么算|怎么解|求解|解方程|推导|证明一下|解答|详解|"
    r"提取文字|转成文字|转文字|语音转写|截图上|图上写|识字|只给(?:答案|结果|原文)|"
    r"保留(?:格式|换行)|原样输出|不要改格式|逐条|详细(?:说|讲|解释|写)|展开(?:说|讲)|"
    r"[0-9]\s*[-+*/×÷=]\s*[0-9]|[0-9]{2,4}\s*字"
)
FOLLOW_TASK = re.compile(
    r"(?:再|换|改|写|说|讲|弄|能不能|可以)?(?:短|长|详细|具体|简单|简短|自然|口语|正式|清楚)(?:一?点|一些|些|一点儿)"
    r"|(?:再来|换|重写|再写)(?:一版|一个|一次)|继续(?:写|讲|翻译)|英文版|中文版|下一步"
)
LISTEN = re.compile(
    r"(?:不想|不需要|不要|不用|别).{0,8}(?:建议|办法|讲道理|分析|安慰|劝我|追问|问了|问我)|只(?:想|是想)(?:说说|吐槽|倾诉|发泄)|听我说(?:就好|完)"
)
ADVICE = re.compile(
    r"怎么办|该怎么|给(?:我|个|点).{0,5}(?:建议|主意|办法)|帮我想|能怎么做|有什么办法|我应该|怎么解决"
)
REPAIR = re.compile(
    r"不是这个意思|我说的是|你(?:又|刚才)?(?:搞错|弄错|理解错|说错|听错|记错|答非所问)|不是问|答非所问|别复读|别重复|你又来|你没听懂|刚刚说过了"
)
VOICE_REFUSAL = re.compile(
    r"(?:不要|别|不用|不想|不方便|不需要|不许|暂停|关闭|取消|不爱|不喜欢).{0,12}(?:语音|听|出声|声音)"
    r"|(?:语音|声音).{0,6}(?:别发|不用|不要|关掉|听不了|不方便)|打字(?:吧|回|说)|(?:只|用|发|回)(?:纯)?文字|纯文字"
)
STOP_CHAT = re.compile(
    r"(?:好的?[呀啊]?|嗯嗯?|那就这样|就这样吧|好的?吧|先这样|知道了|明白了|谢谢你?|谢啦|晚安啦?|我?睡了|不聊了|拜拜|再见|回头聊|不用了|算了)"
)
ACCEPT = re.compile(
    r"(?:嗯嗯?|嗯好|好[的呀啊哇嘞吧]?|行[的啊呀吧]?|可以[的啊呀]?|要[的啊]?|继续|说吧|来吧|那你说|你说|讲讲|试试)"
)
OFFER = re.compile(
    r"要不要|想(?:不想|听|知道)|需要我|要我|我可以|我帮你|给你(?:讲|说|举|写|算|改)|要听|要看|行吗|好不好|好吗"
)
FOOD = re.compile(r"饭|饿|投喂|加餐|干饭|伙食|吃的|吃啥|吃什么|零食|奶茶|宵夜|餐厅")


@dataclass(slots=True)
class Turn:
    mood: str
    prompt: str
    task: bool
    quiet: bool
    no_voice: bool
    no_picture: bool
    voice_reset: float


def plan_turn(event, req) -> Turn:
    """Build small private cues without copying any previous message into the system role.

    Args:
        event: Private user turn on the bot's QQ account.
        req: AstrBot request containing its own bounded conversation history.

    Returns:
        Matched reply style and per-event media decisions.
    """
    text = str(getattr(event, "message_str", "") or "").strip()
    short = text.strip(" 、。，,！!~～？?…")
    prefs = read_preferences(str(event.get_sender_id()))
    recent = []
    conv = getattr(req, "conversation", None)
    now = time.time()
    if (
        conv
        and getattr(conv, "user_id", None) == getattr(event, "unified_msg_origin", "")
        and type(getattr(conv, "updated_at", None)) in (int, float)
        and 0 <= now - conv.updated_at <= 900
    ):
        history = getattr(req, "contexts", None)
        if isinstance(history, list):
            for msg in strip_checkpoint_messages(history[-14:])[-8:]:
                content = msg.get("content")
                if isinstance(content, list):
                    content = next(
                        (
                            part["text"]
                            for part in content
                            if isinstance(part, dict)
                            and part.get("type") == "text"
                            and isinstance(part.get("text"), str)
                        ),
                        "",
                    )
                recent.append(
                    (
                        msg.get("role"),
                        content.strip()[:450] if isinstance(content, str) else "",
                    )
                )
    paired = (
        len(recent) >= 2 and recent[-2][0] == "user" and recent[-1][0] == "assistant"
    )
    offered = bool(paired and OFFER.search(recent[-1][1]) and ACCEPT.fullmatch(short))
    follow = bool(
        paired
        and TASK.search(recent[-2][1])
        and (FOLLOW_TASK.fullmatch(short) or offered)
    )
    task = bool(TASK.search(text) or follow or length_hint(text) or needs_search(text))
    mood = "普通" if task or offered else emotion.classify(text)
    concern = any(word in text for word in CRISIS_TERMS)
    distressed = concern or mood in ("生气", "难过", "害怕", "累")
    tree = prefs.get("listen_until", 0) > now
    listen = bool(LISTEN.search(text) or tree)
    repair = bool(REPAIR.search(text))
    closing = bool(not offered and STOP_CHAT.fullmatch(short))
    quiet = task or listen or distressed or repair or offered or closing
    no_picture = bool(quiet or prefs.get("sticker_off") or STICKER_REFUSAL.search(text))
    no_voice = bool(
        task
        or concern
        or listen
        or prefs.get("voice_off")
        or VOICE_REFUSAL.search(text)
    )
    cues = []
    if concern:
        cues.append(
            "先认真回应对方此刻的处境，搁下玩笑和口头禅。即使开着树洞也别忽略直接的求助。"
        )
    elif task:
        cues.append(
            "这是明确的任务，先给能直接用的结果。按对方指定的语言、篇幅和格式写，保留数字、符号、分行和必要步骤。闲聊的字数、分段限制这轮暂停，别加闲聊、旁白或讨饭梗。"
        )
        if follow:
            cues.append("沿用紧邻上一版的内容和约束，只改对方这次提出的地方。")
    elif listen and (LISTEN.search(text) or not ADVICE.search(text)):
        cues.append(
            "这轮先听。挑对方刚说的一处具体感受轻轻回应，不揣测原因、不追问、不讲道理、不急着解决。对方不想说就留白。"
        )
    elif ADVICE.search(text):
        cues.append(
            "对方明确在问办法。接住难处之后给一个现在能做的具体步骤，别只重复安慰。"
        )
    elif offered:
        cues.append(
            "这句短答是在接你上句的提议。直接接着说或做那件事，别重问一遍。需要外部操作而没有结果时别假装已完成。"
        )
    elif closing:
        cues.append("对方在收尾，顺着上一句简短收住，不开新话题，不再追问。")
    if repair:
        cues.append(
            "对方在纠正你。先认清自己听岔的具体地方，按新说法重答，别嘴硬、别拿玩笑挡过去。"
        )
    if not task and not concern and prefs.get("brief"):
        cues.append("对方选了简短模式，普通闲聊尽量一句说清，省去铺垫和追问。")
    if not FOOD.search(text) and any(
        role == "assistant" and FOOD.search(body) for role, body in recent[-4:]
    ):
        cues.append(
            "最近已经聊过吃饭了，这轮换个角度接对方的具体话题，不再拿饭、饿、投喂当梗。"
        )
    if (
        recent
        and recent[-1][0] == "assistant"
        and recent[-1][1].endswith(("?", "？"))
        and not task
    ):
        cues.append("上句已经问过了，这轮先接答案，说一句自己的看法，不要连续盘问。")
    if no_voice or no_picture:
        cues.append("这轮按对方偏好和场合正常打字，别承诺另发语音或图片。")
    return Turn(
        mood,
        "\n".join(cues),
        task,
        quiet,
        no_voice,
        no_picture,
        prefs.get("voice_reset", 0),
    )

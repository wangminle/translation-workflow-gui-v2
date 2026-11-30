#!/usr/bin/env python3
"""生成网页版中英对照翻译编辑工具的两张 SVG 原型图。

原型 1：标准工作区；原型 2：页面切换与交互状态说明。
段落、AI 意见取自《快乐之源》卷一·人生苦旅（批次 20261112-正式-序言与卷一，候选 A/B）的 step4 审核 JSON；
确认进度、人工标记、补译结果与任务规划为假设数据。

换行依赖本机字体测宽（Georgia、Helvetica），在 macOS 上运行：
    python3 design/prototype-src/build_prototype_svgs.py
"""
import re
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import ImageFont

DESIGN = Path(__file__).resolve().parents[1]
OUT_DIR = DESIGN / "plans" / "opus5.5"
OUT1 = OUT_DIR / "网页版中英对照翻译编辑工具-原型1-标准工作区.svg"
OUT2 = OUT_DIR / "网页版中英对照翻译编辑工具-原型2-页面切换说明.svg"

GEORGIA = "/System/Library/Fonts/Supplemental/Georgia.ttf"
HELV = "/System/Library/Fonts/Helvetica.ttc"

UI = "PingFang SC, Hiragino Sans GB, Microsoft YaHei, Helvetica Neue, Arial, sans-serif"
CN = "Songti SC, STSong, Noto Serif CJK SC, SimSun, serif"
EN = "Georgia, Times New Roman, serif"

INK = "#1f2937"
MUTED = "#6b7280"
FAINT = "#9ca3af"
LINE = "#d9dee7"
BLUE = "#2563eb"
GREEN = "#15803d"
AMBER = "#b45309"
ORANGE = "#ea580c"
RED = "#dc2626"
PURPLE = "#7c3aed"

GROUP_BG = ["#e3edff", "#ffe9d6", "#ddf3e3", "#f1e4fb", "#fff3c4", "#d9f2f5"]
GROUP_FG = ["#2f5fb3", "#b4581d", "#2f7a43", "#7b3fa6", "#8a6d00", "#1f7480"]
FOCUS_BG = "#bcd3ff"
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"

_fonts = {}


def _font(path, size):
    key = (path, size)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(path, size)
    return _fonts[key]


WIDE = set("“”‘’—…·「」")


def _is_wide(ch, family):
    if family == EN:
        return ord(ch) >= 0x2460
    return ord(ch) >= 0x2460 or ch in WIDE


def tw(text, size, family=UI, bold=False):
    # PIL 会把小数字号取整，这里统一按 100 号测量后按比例缩放。
    font, scale = (_font(GEORGIA, 100), 1.0) if family == EN else (_font(HELV, 100), 1.05)
    w, chunk = 0.0, ""
    for ch in text:
        if _is_wide(ch, family):
            w += font.getlength(chunk) * size / 100 * scale + size
            chunk = ""
        else:
            chunk += ch
    w += font.getlength(chunk) * size / 100 * scale
    return w * (1.06 if bold else 1.0)


class Svg:
    def __init__(self, w, h, title):
        self.w, self.h, self.title = w, h, title
        self.body = []
        self.defs = []

    def raw(self, s):
        self.body.append(s)

    def rect(self, x, y, w, h, fill="none", stroke=None, sw=1, rx=0, dash=None, op=None, filt=None):
        a = f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="{max(h, 0):.1f}" fill="{fill}"'
        if rx:
            a += f' rx="{rx}"'
        if stroke:
            a += f' stroke="{stroke}" stroke-width="{sw}"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        if op is not None:
            a += f' opacity="{op}"'
        if filt:
            a += f' filter="url(#{filt})"'
        self.body.append(a + "/>")

    def text(self, x, y, t, size=13, fill=INK, weight=None, anchor=None, family=UI, deco=None, italic=False):
        a = f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" fill="{fill}"'
        if weight:
            a += f' font-weight="{weight}"'
        if anchor:
            a += f' text-anchor="{anchor}"'
        if deco:
            a += f' text-decoration="{deco}"'
        if italic:
            a += ' font-style="italic"'
        self.body.append(a + f">{escape(t)}</text>")

    def line(self, x1, y1, x2, y2, stroke=LINE, sw=1, dash=None, marker=None):
        a = f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="{sw}"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        if marker:
            a += f' marker-end="url(#{marker})"'
        self.body.append(a + "/>")

    def circle(self, cx, cy, r, fill, stroke=None, sw=1):
        a = f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" fill="{fill}"'
        if stroke:
            a += f' stroke="{stroke}" stroke-width="{sw}"'
        self.body.append(a + "/>")

    def path(self, d, stroke="none", sw=1, fill="none", dash=None, marker=None):
        a = f'<path d="{d}" stroke="{stroke}" stroke-width="{sw}" fill="{fill}"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        if marker:
            a += f' marker-end="url(#{marker})"'
        self.body.append(a + "/>")

    def save(self, path):
        markers = "".join(
            f'<marker id="{mid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{col}"/></marker>'
            for mid, col in (("arw", "#475569"), ("arwB", BLUE), ("arwR", RED), ("arwP", PURPLE), ("arwG", GREEN))
        )
        head = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
            f'viewBox="0 0 {self.w} {self.h}">\n<title>{escape(self.title)}</title>\n<defs>'
            '<filter id="sh" x="-5%" y="-5%" width="110%" height="115%"><feDropShadow dx="0" dy="8" '
            'stdDeviation="12" flood-color="#0f172a" flood-opacity="0.18"/></filter>'
            '<filter id="sh2" x="-10%" y="-10%" width="120%" height="130%"><feDropShadow dx="0" dy="2" '
            'stdDeviation="3" flood-color="#0f172a" flood-opacity="0.14"/></filter>'
            '<linearGradient id="fade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f4f6fa" '
            'stop-opacity="0"/><stop offset="1" stop-color="#f4f6fa" stop-opacity="1"/></linearGradient>'
            + markers + "".join(self.defs) + "</defs>\n"
        )
        path.write_text(head + "\n".join(self.body) + "\n</svg>\n", encoding="utf-8")


# ── 富文本换行 ──────────────────────────────────────────────────────────────

TOKEN_EN = re.compile(r"\S+\s*|\s+")
TOKEN_CN = re.compile(r"[A-Za-z0-9'’.\-]+\s*|\s+|.")
NO_START = set("，。、；：？！”’）》」』,.;:?!)…")


def wrap(runs, width, size, family, bold=False):
    tok_re = TOKEN_EN if family == EN else TOKEN_CN
    lines = [[]]
    cur = 0.0
    for text, st in runs:
        for tok in tok_re.findall(text):
            w = tw(tok, size, family, bold)
            wt = tw(tok.rstrip(), size, family, bold)
            if lines[-1] and cur + wt > width and tok[0] not in NO_START:
                lines.append([])
                cur = 0.0
                if tok.isspace():
                    continue
            lines[-1].append((tok, st, w))
            cur += w
    out = []
    for ln in lines:
        segs = []
        for tok, st, w in ln:
            if segs and segs[-1][1] is st:
                segs[-1] = (segs[-1][0] + tok, st, segs[-1][2] + w)
            else:
                segs.append((tok, st, w))
        out.append(segs)
    return out


def wavy(x, y, w, amp=1.6, step=3.0):
    pts = [f"M{x:.1f},{y:.1f}"]
    i, up = 0, True
    while i * step < w:
        nx = x + min((i + 1) * step, w)
        pts.append(f"L{nx:.1f},{y - amp if up else y + amp:.1f}")
        up = not up
        i += 1
    return " ".join(pts)


def rich(svg, x, y, runs, width, size, lh, family, fill=INK, bold=False):
    """在 (x, y) 处（y 为首行顶部）绘制可换行富文本，返回 (高度, 标记位置)。"""
    lines = wrap(runs, width, size, family, bold)
    anchors = {}
    for i, segs in enumerate(lines):
        base = y + size + i * lh
        cx = x
        for t, st, w in segs:
            st = st or {}
            wt = w - (tw(t, size, family, bold) - tw(t.rstrip(), size, family, bold))
            if st.get("bg"):
                svg.rect(cx - 1, base - size * 0.95, wt + 2, size * 1.36, fill=st["bg"], rx=2,
                         stroke=st.get("bgstroke"), sw=1)
            cx += w
        cx = x
        for t, st, w in segs:
            st = st or {}
            wt = w - (tw(t, size, family, bold) - tw(t.rstrip(), size, family, bold))
            # SVG 会丢弃首尾空白，前导空格改为位移。
            lead = tw(t[:len(t) - len(t.lstrip())], size, family, bold)
            svg.text(cx + lead, base, t.strip() or t, size, st.get("fill", fill),
                     weight="bold" if (bold or st.get("bold")) else None, family=family,
                     deco="line-through" if st.get("strike") else None)
            if st.get("ul"):
                svg.line(cx + lead, base + 3.2, cx + wt, base + 3.2, stroke=st["ul"], sw=st.get("ulw", 1.8),
                         dash=st.get("uldash"))
            if st.get("wavy"):
                svg.path(wavy(cx + lead, base + 3.6, wt - lead), stroke=st["wavy"], sw=1.2)
            if st.get("tag"):
                anchors.setdefault(st["tag"], []).append((cx + lead, base, wt - lead))
            cx += w
    return len(lines) * lh, anchors


def split_marks(text, base, marks):
    """把 text 按 marks（[(子串, 覆盖样式)]）切成 runs，未命中部分用 base 样式。"""
    runs = [(text, base)]
    for sub, extra in marks:
        style = {**base, **extra}
        nxt = []
        for t, st in runs:
            if st is not base or sub not in t:
                nxt.append((t, st))
                continue
            parts = t.split(sub)
            for i, p in enumerate(parts):
                if p:
                    nxt.append((p, base))
                if i < len(parts) - 1:
                    nxt.append((sub, style))
        runs = nxt
    return runs


def group_runs(groups, tint=True, focus=None):
    """groups: [(文本, [(子串, 样式)])]，按句组加编号与底色。"""
    runs = []
    for i, (text, marks) in enumerate(groups):
        bg = (FOCUS_BG if focus == i else GROUP_BG[i % 6]) if tint else None
        runs.append((CIRCLED[i], {"fill": GROUP_FG[i % 6], "bold": True, "tag": f"g{i}"}))
        base = {"bg": bg} if bg else {}
        if focus == i:
            base["tag"] = "focus"
        runs.extend(split_marks(text, base, marks))
        runs.append((" ", None))
    return runs


# ── 小部件 ─────────────────────────────────────────────────────────────────

def chip(svg, x, y, text, fg=MUTED, bg="#f3f4f6", border=None, size=11.5, h=20):
    w = tw(text, size) + 16
    svg.rect(x, y, w, h, fill=bg, stroke=border, rx=h / 2)
    svg.text(x + 8, y + h / 2 + size * 0.36, text, size, fg)
    return w


def chips_right(svg, right, y, items, gap=6, size=11.5, h=20):
    widths = [tw(t, size) + 16 for t, *_ in items]
    x = right - sum(widths) - gap * (len(items) - 1)
    for (t, fg, bg, *rest), w in zip(items, widths):
        chip(svg, x, y, t, fg, bg, rest[0] if rest else None, size, h)
        x += w + gap
    return x


BTN = {
    "ghost": ("#ffffff", INK, "#cfd5df"),
    "primary": (BLUE, "#ffffff", None),
    "purple": (PURPLE, "#ffffff", None),
    "disabled": ("#eef0f3", FAINT, "#dfe3e8"),
    "danger": ("#ffffff", RED, "#f3b4b4"),
    "green": (GREEN, "#ffffff", None),
}


def button(svg, x, y, text, kind="ghost", size=12, h=26, pad=12):
    bg, fg, bd = BTN[kind]
    w = tw(text, size) + pad * 2
    svg.rect(x, y, w, h, fill=bg, stroke=bd, rx=6)
    svg.text(x + pad, y + h / 2 + size * 0.36, text, size, fg, weight="bold" if kind in ("primary", "purple", "green") else None)
    return w


def buttons(svg, x, y, items, gap=8, **kw):
    for t, k in items:
        x += button(svg, x, y, t, k, **kw) + gap
    return x


def badge(svg, cx, cy, n, r=12):
    svg.circle(cx, cy, r, "#0f172a", "#ffffff", 2)
    svg.text(cx, cy + 4.3, str(n), 12.5, "#ffffff", weight="bold", anchor="middle")


def para(svg, x, y, text, width, size=12.5, lh=19, fill=INK, family=UI, bold=False):
    h, _ = rich(svg, x, y, [(text, {"fill": fill})], width, size, lh, family, bold=bold)
    return h


# ── 示例数据（卷一·人生苦旅，候选 A，AI 修订稿） ─────────────────────────────

TERM_CN = {"ul": AMBER, "ulw": 1.4, "uldash": "2,2"}
TERM_EN = {"wavy": AMBER, "tag": "term"}
SPAN_OP = {"ul": ORANGE, "ulw": 2}
MISS_CN = {"bg": "#fecaca", "fill": "#991b1b", "bold": True, "ul": RED, "ulw": 2}
MISS_EN = {"ul": RED, "ulw": 2, "uldash": "4,2"}

P3_CN = [
    ("“苦”,是指身体和心灵感受到的种种痛苦，这一切的苦，也就是佛法所说的六道轮回之苦。", []),
    ("轮回主要有三种根本大苦——苦苦、变苦、行苦，这是不变的真理。", [("行苦", TERM_CN)]),
    ("苦苦，就是前苦未尽，后苦又来的痛苦，或说是“得到了”就会感受到的苦，例如生病、遇上天灾人祸等等。", [("或说是", SPAN_OP)]),
    ("变苦，是指我们所认为的快乐，包括拥有的房子、衣服、食物等等财物，未来都会成为痛苦的来源，因为它们时刻都在变化，"
     "终至失去或消失，这就是“变苦”,也就是“失去了”而会感受到的苦。", []),
    ("“行苦”,是指我们一切的所作所为，包括世人认为的所有快乐，都潜在着痛苦之因，衣食住行所享受的一切，"
     "都有我们不知道而造作的恶业，都是未来痛苦的来源。", [("行苦", TERM_CN)]),
    ("所以我们最难以察觉的就是行苦。", [("行苦", TERM_CN)]),
]
P3_EN = [
    ("“Suffering” refers to all the various pains experienced by body and mind. All these sufferings are what "
     "the Dharma calls the suffering of samsara.", []),
    ("Samsara has three fundamental kinds of suffering—the suffering of pain, the suffering of change, and "
     "all-pervasive suffering. This is an unchanging truth.", [("all-pervasive suffering", TERM_EN)]),
    ("The suffering of pain means that before one pain ends, another arrives, or we might say it’s the suffering "
     "we feel when we “gain something”—for example, falling ill, encountering natural disasters or man-made "
     "calamities.", [("we might say", SPAN_OP)]),
    ("The suffering of change means that what we consider happiness, including the houses, clothes, food, and "
     "other possessions we own, will all become sources of pain in the future, because they are constantly "
     "changing and will eventually be lost or disappear. This is the suffering of change—the pain we feel when "
     "we “lose something.”", []),
    ("All-pervasive suffering means that everything we do, including all that worldly people consider "
     "pleasurable, contains hidden seeds of pain. Everything we enjoy in daily life—food, clothing, shelter, "
     "transportation—involves negative karma we unknowingly create, all sources of future suffering.",
     [("All-pervasive suffering", TERM_EN)]),
    ("That’s why all-pervasive suffering is the hardest for us to detect.", [("all-pervasive suffering", TERM_EN)]),
]
P4_CN = [
    ("为什么释迦牟尼佛会放弃世间至上的权力与财富，去寻找解脱的道路呢?", [("至上的", MISS_CN)]),
    ("因为身处轮回苦海中，无论用什么方式生存，生命中的痛苦都是多于快乐的。", []),
    ("每个人从出生到死亡，快乐的时间非常短暂，我们所谓的快乐，其实大多是我们努力很久之后，在经历过的多数痛苦之中，"
     "那些少数比较甜的部分，也可说只是苦中作乐。", []),
    ("所以，佛陀第一次传法时，才会接连三次喟叹“苦啊”。", []),
]
P4_EN = [
    ("Why did Shakyamuni Buddha abandon worldly power and wealth to seek the path of liberation?",
     [("worldly power and wealth", MISS_EN)]),
    ("Because in the ocean of samsara’s suffering, no matter how we live, life contains more pain than happiness.", []),
    ("From birth to death, our moments of happiness are extremely brief. What we call happiness is mostly just "
     "the relatively sweet parts among the many sufferings we have endured after long effort—we might say it is "
     "merely finding joy amid pain.", []),
    ("That is why when the Buddha first taught the Dharma, he sighed three times in succession: 「Suffering!」",
     [("「Suffering!」", TERM_EN)]),
]
P5_CN = [
    ("可是，佛陀讲“生命是苦”,并不是要告诉大家这个世间有多么悲情或沧桑，所以只能束手无策地活在痛苦中。", []),
    ("很多人会说：“佛教徒都是消极的。”", []),
    ("怎么会消极?正因为佛陀一开始就说轮回的本质是苦，我们早就做好心理准备，也知道应对的方法，反倒可以积极面对。", []),
]
P5_EN = [
    ("But when the Buddha said 「life is suffering,」 he wasn’t telling us how tragic or desolate this world is, "
     "leaving us helpless to do anything but live in pain.", []),
    ("Many people say: 「Buddhists are all pessimistic.」", []),
    ("How could that be pessimistic? Precisely because the Buddha said from the start that the nature of samsara "
     "is suffering, we were prepared long ago and know how to respond, so we can face it positively.", []),
]

UNITS_V1 = [("章扉页", 2, "done"), ("卷首语", 2, "done"), ("人生苦旅", 7, "active"), ("苦从何来", 10, "todo"),
            ("狂心如醉象", 12, "todo"), ("秘密储藏室", 9, "todo"), ("可怕的心浪", 17, "todo"), ("自找苦吃", 16, "todo"),
            ("冷漠你我", 9, "todo"), ("身体中的宇宙", 9, "todo"), ("生命处在循环中", 23, "todo"), ("种瓜得瓜", 18, "todo")]


# ── 原型 1：标准工作区 ─────────────────────────────────────────────────────

def build_prototype1():
    W, H = 1800, 1300
    s = Svg(W, H, "原型1 标准工作区 · 网页版中英对照翻译编辑工具（单人版 V1）")
    s.rect(0, 0, W, H, fill="#e9edf3")
    s.text(40, 44, "原型 ①  标准工作区 · 单人版 V1", 24, INK, weight="bold")
    s.text(40, 70, "示例：《快乐之源》卷一·人生苦旅（U03，7 段）· 批次 20261112-正式-序言与卷一 · 候选 A。"
           "段落与 AI 意见取自真实 step4 审核 JSON；确认进度、漏译标记为假设数据。", 13.5, MUTED)

    X0, Y0, FW, FH = 40, 92, 1720, 1010
    s.rect(X0, Y0, FW, FH, fill="#ffffff", rx=12, filt="sh")
    # 浏览器外框
    s.path(f"M{X0},{Y0 + 34} L{X0},{Y0 + 12} Q{X0},{Y0} {X0 + 12},{Y0} L{X0 + FW - 12},{Y0} "
           f"Q{X0 + FW},{Y0} {X0 + FW},{Y0 + 12} L{X0 + FW},{Y0 + 34} Z", fill="#dfe3ea")
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        s.circle(X0 + 20 + i * 20, Y0 + 17, 6, c)
    s.rect(X0 + 260, Y0 + 7, 900, 20, fill="#ffffff", rx=10)
    s.text(X0 + 276, Y0 + 21, "127.0.0.1:8765/books/kuaile/卷一/人生苦旅?batch=20261112-正式-序言与卷一&cand=A", 11.5, MUTED)

    # 顶栏
    TY = Y0 + 34
    s.rect(X0, TY, FW, 58, fill="#ffffff")
    s.line(X0, TY + 58, X0 + FW, TY + 58)
    s.rect(X0 + 16, TY + 15, 28, 28, fill=BLUE, rx=7)
    s.text(X0 + 30, TY + 34, "译", 15, "#ffffff", weight="bold", anchor="middle")
    s.text(X0 + 54, TY + 27, "译审台", 15, INK, weight="bold")
    s.text(X0 + 54, TY + 44, "中英对照翻译编辑", 10.5, MUTED)
    s.text(X0 + 196, TY + 34, "快乐之源", 13.5, MUTED)
    s.text(X0 + 256, TY + 34, "›", 13.5, FAINT)
    s.text(X0 + 270, TY + 34, "卷一 我们的困惑：不快乐", 13.5, MUTED)
    s.text(X0 + 432, TY + 34, "›", 13.5, FAINT)
    s.text(X0 + 446, TY + 34, "人生苦旅", 14.5, INK, weight="bold")
    # 批次
    bx = X0 + 540
    s.rect(bx, TY + 15, 262, 28, fill="#f8fafc", stroke="#cfd5df", rx=6)
    s.text(bx + 10, TY + 33, "批次  20261112-正式-序言与卷一  ▾", 12, INK)
    chip(s, bx + 270, TY + 19, "正式", GREEN, "#dcfce7", size=11, h=20)
    # 候选
    cx = bx + 324
    s.text(cx, TY + 33, "候选", 12, MUTED)
    s.rect(cx + 32, TY + 15, 118, 28, fill="#f1f5f9", rx=6)
    s.rect(cx + 35, TY + 18, 36, 22, fill="#ffffff", stroke="#cfd5df", rx=5)
    s.text(cx + 53, TY + 33, "A", 12.5, INK, weight="bold", anchor="middle")
    s.text(cx + 91, TY + 33, "B", 12.5, MUTED, anchor="middle")
    s.text(cx + 128, TY + 33, "对比", 12, MUTED, anchor="middle")
    # 视图
    vx = cx + 166
    s.text(vx, TY + 33, "视图", 12, MUTED)
    s.rect(vx + 32, TY + 15, 252, 28, fill="#f1f5f9", rx=6)
    s.text(vx + 72, TY + 33, "审前 step3", 12, MUTED, anchor="middle")
    s.rect(vx + 116, TY + 18, 82, 22, fill="#ffffff", stroke="#cfd5df", rx=5)
    s.text(vx + 157, TY + 33, "AI 修订稿", 12, INK, weight="bold", anchor="middle")
    s.text(vx + 242, TY + 33, "当前稿", 12, MUTED, anchor="middle")
    # 进度与操作
    px = vx + 300
    s.text(px, TY + 27, "已确认 2 / 7 段", 12, INK, weight="bold")
    s.rect(px, TY + 35, 110, 6, fill="#e5e7eb", rx=3)
    s.rect(px, TY + 35, 110 * 2 / 7, 6, fill=GREEN, rx=3)
    button(s, X0 + FW - 236, TY + 15, "导出审核表", "ghost", h=28)
    button(s, X0 + FW - 132, TY + 15, "核定落稿 ▸", "disabled", h=28)
    s.text(X0 + FW - 70, TY + 54, "需 7/7 段已确认", 9.5, FAINT, anchor="middle")

    BY = TY + 58
    SB = Y0 + FH - 32
    # ── 左侧目录 ──
    LX, LW = X0, 250
    s.rect(LX, BY, LW, SB - BY, fill="#f8fafc")
    s.line(LX + LW, BY, LX + LW, SB)
    y = BY + 14
    s.rect(LX + 12, y, LW - 24, 46, fill="#ffffff", stroke=LINE, rx=8)
    s.text(LX + 24, y + 20, "快乐之源  ▾", 13.5, INK, weight="bold")
    s.text(LX + 24, y + 37, "结构台账 r2 · 62 单元 · 705 段", 11, MUTED)
    y += 58
    s.rect(LX + 12, y, LW - 24, 28, fill="#ffffff", stroke=LINE, rx=6)
    s.text(LX + 24, y + 18, "⌕  搜索中文 / English…", 11.5, FAINT)
    y += 42
    s.text(LX + 16, y, "目录", 11, FAINT, weight="bold")
    y += 12

    def tree_row(y, label, count, state, indent=0, bold=False, active=False):
        if active:
            s.rect(LX + 6, y, LW - 12, 24, fill="#e0ebff", rx=5)
            s.rect(LX + 6, y, 3, 24, fill=BLUE)
        icon = {"done": ("✓", GREEN), "active": ("◐", BLUE), "todo": ("○", FAINT), "vol": ("▾", MUTED),
                "fold": ("▸", MUTED)}[state]
        s.text(LX + 18 + indent, y + 16.5, icon[0], 11.5, icon[1], weight="bold")
        s.text(LX + 34 + indent, y + 16.5, label, 12.5 if not bold else 12.5, INK if (bold or active) else "#374151",
               weight="bold" if (bold or active) else None)
        if count:
            s.text(LX + LW - 16, y + 16.5, count, 11, BLUE if active else FAINT, anchor="end")
        return y + 24

    y = tree_row(y, "序", "9 段 · 已落稿", "done")
    y = tree_row(y, "卷一 我们的困惑：不快乐", "6/134", "vol", bold=True)
    for name, n, st in UNITS_V1:
        y = tree_row(y, name, ("2/7" if st == "active" else str(n)), st, indent=14, active=(st == "active"))
    y = tree_row(y, "卷二 寻找快乐并不难", "0/183", "fold", bold=True)
    y = tree_row(y, "卷三 快乐的真谛", "0/168", "fold", bold=True)
    y = tree_row(y, "卷四 快乐前行", "0/211", "fold", bold=True)
    y += 14
    s.line(LX + 14, y, LX + LW - 14, y)
    y += 22
    s.text(LX + 16, y, "本章筛选", 11, FAINT, weight="bold")
    y += 10
    for label, n, on in (("有 AI 意见", "7", False), ("红线意见 1.1.1 / 1.1.3", "2", False), ("未确认", "5", True),
                         ("术语告警", "2", False), ("人工标记问题", "1", False), ("未落稿草稿", "0", False)):
        s.rect(LX + 18, y + 5, 13, 13, fill=BLUE if on else "#ffffff", stroke=BLUE if on else "#b8c0cc", rx=3)
        if on:
            s.path(f"M{LX + 21},{y + 11.5} L{LX + 24},{y + 14.5} L{LX + 28.5},{y + 8.5}", stroke="#ffffff", sw=1.8)
        s.text(LX + 38, y + 16, label, 12, "#374151")
        s.text(LX + LW - 16, y + 16, n, 11, FAINT, anchor="end")
        y += 23

    # ── 右侧抽屉 ──
    DX, DW = X0 + FW - 390, 390
    s.rect(DX, BY, DW, SB - BY, fill="#fbfcfe")
    s.line(DX, BY, DX, SB)
    y = BY + 16
    s.text(DX + 18, y + 12, "§3 · U03-P0003", 14, INK, weight="bold")
    s.text(DX + DW - 20, y + 12, "⇥ 收起", 11.5, MUTED, anchor="end")
    y += 28
    tabs = [("AI 意见 1", True), ("术语 2", False), ("笔记 0", False), ("历史", False)]
    tx = DX + 18
    for t, on in tabs:
        w = tw(t, 12.5) + 20
        s.text(tx + 10, y + 16, t, 12.5, BLUE if on else MUTED, weight="bold" if on else None)
        if on:
            s.rect(tx + 4, y + 25, w - 8, 2.5, fill=BLUE)
        tx += w + 6
    s.line(DX + 12, y + 28, DX + DW - 12, y + 28)
    y += 40
    # 意见卡片
    cy0 = y
    CW = DW - 28
    card_x = DX + 14
    s.rect(card_x, y, CW, 446, fill="#ffffff", stroke="#f0c49a", sw=1.2, rx=10, filt="sh2")
    y += 14
    s.text(card_x + 14, y + 13, "①  2.1.1 第一人称保留", 13.5, INK, weight="bold")
    chips_right(s, card_x + CW - 12, y, [("未决定", ORANGE, "#fff1e6")])
    y += 24
    s.text(card_x + 14, y + 12, "句组 ③ · S5", 11, MUTED)
    s.text(card_x + 92, y + 12, "问题片段", 11, MUTED)
    chip(s, card_x + 146, y, "we might say", ORANGE, "#fff7ed", "#fdba74", size=11.5)
    y += 30
    y += para(s, card_x + 14, y, "原文无第一人称「我们」说话主体，此处为「或说是」的客观表述，不应改为「we might say」；"
              "应为「or it could be said」或「or in other words」。", CW - 28, 12.5, 19, "#374151")
    y += 10
    s.rect(card_x + 12, y, CW - 24, 46, fill="#fffbeb", stroke="#fcd34d", rx=6)
    para(s, card_x + 22, y + 6, "⚠ 一致性检查：意见建议改写，但 AI 修订句仍保留 “we might say”（只去掉了下划线）。",
         CW - 44, 12, 17, AMBER)
    y += 58
    for label, runs in (
        ("step3", [("…another arrives, or ", None), ("we might say it’s the suffering", {"ul": "#64748b", "ulw": 1.2}),
                   (" we feel when we “gain something”…", None)]),
        ("AI 修订", [("…another arrives, or ", None), ("we might say", SPAN_OP), (" it’s the suffering we feel…", None)]),
        ("按意见", [("…another arrives, or ", None), ("we might say it’s", {"strike": True, "fill": RED, "bg": "#fee2e2"}),
                  (" ", None), ("in other words, it is", {"bg": "#dcfce7", "fill": "#166534"}),
                  (" the suffering we feel…", None)]),
    ):
        s.text(card_x + 14, y + 13, label, 11, MUTED, weight="bold")
        h, _ = rich(s, card_x + 70, y, runs, CW - 84, 12.5, 18, EN)
        y += max(h, 18) + 10
    y += 4
    buttons(s, card_x + 14, y, [("采纳并改写", "primary"), ("不采纳…", "ghost"), ("部分采纳", "ghost"), ("待定", "ghost")],
            gap=6, size=12, pad=10)
    y += 36
    s.text(card_x + 14, y + 10, "快捷键 A 采纳 · R 不采纳；不采纳须写理由，决定写入审核表 Q 列。", 11, FAINT)
    y = cy0 + 446 + 14
    # 术语卡片
    s.rect(card_x, y, CW, 172, fill="#ffffff", stroke=LINE, rx=10)
    s.text(card_x + 14, y + 22, "术语检查 · 本段 4 项", 12.5, INK, weight="bold")
    yy = y + 36
    s.text(card_x + 14, yy + 13, "⚠", 12.5, AMBER, weight="bold")
    s.text(card_x + 32, yy + 13, "行苦 → 术语表 #231：suffering of conditioning", 12, INK)
    s.text(card_x + 32, yy + 31, "译文用 all-pervasive suffering（S3、S8、S10）", 11.5, MUTED)
    buttons(s, card_x + 32, yy + 40, [("替换为规定译法", "ghost"), ("保留并说明", "ghost")], gap=6, size=11.5, h=24, pad=9)
    yy += 76
    for t in ("苦苦 → suffering of pain", "变苦 → suffering of change", "轮回 → samsara"):
        s.text(card_x + 14, yy + 13, "✓", 12.5, GREEN, weight="bold")
        s.text(card_x + 32, yy + 13, t, 12, "#374151")
        yy += 19
    y += 186
    # 笔记
    s.rect(card_x, y, CW, 66, fill="#ffffff", stroke=LINE, rx=10, dash="4,3")
    s.text(card_x + 14, y + 24, "＋ 添加审校笔记", 12.5, BLUE, weight="bold")
    cx2 = card_x + 14
    for t in ("不同意", "不确定", "俗语成语", "其他"):
        cx2 += chip(s, cx2, y + 36, t, MUTED, "#f3f4f6", size=11) + 6

    # ── 中间工作区 ──
    CX0, CX1 = LX + LW, DX
    MID = CX0 + (CX1 - CX0) * 0.47
    s.rect(CX0, BY, CX1 - CX0, SB - BY, fill="#f4f6fa")
    s.rect(CX0, BY, CX1 - CX0, 38, fill="#ffffff")
    s.line(CX0, BY + 38, CX1, BY + 38)
    s.text(CX0 + 22, BY + 24, "中文", 13, INK, weight="bold")
    s.text(CX0 + 58, BY + 24, "源文 · 只读", 11.5, MUTED)
    s.text(MID + 14, BY + 24, "English", 13, INK, weight="bold")
    s.text(MID + 72, BY + 24, "候选 A · AI 修订稿 · 按句组编辑", 11.5, MUTED)
    s.text(CX1 - 16, BY + 24, "7 段 · 显示：全部", 11.5, MUTED, anchor="end")
    s.line(MID, BY, MID, BY + 38)

    RX, RW = CX0 + 10, CX1 - CX0 - 20
    CNX, CNW = RX + 14, MID - RX - 26
    ENX, ENW = MID + 14, RX + RW - MID - 28
    rows_top = BY + 38
    s.defs.append(f'<clipPath id="rows"><rect x="{CX0}" y="{rows_top}" width="{CX1 - CX0}" height="{SB - rows_top}"/></clipPath>')
    s.raw('<g clip-path="url(#rows)">')
    y = rows_top + 10
    marks = {}

    def compact(y, sec, bid, cn, en, info):
        s.rect(RX, y, RW, 44, fill="#ffffff", stroke=LINE, rx=8)
        s.text(RX + 20, y + 27, sec, 12.5, MUTED, weight="bold")
        s.text(CNX + 30, y + 27, cn, 14, "#4b5563", family=CN)
        s.line(MID, y + 8, MID, y + 36)
        s.text(ENX, y + 27, en, 13, "#4b5563", family=EN)
        chips_right(s, RX + RW - 12, y + 12, [("✓ 已确认", GREEN, "#dcfce7"), (info, MUTED, "#f3f4f6"), ("▸ 展开", BLUE, "#eef4ff")])
        return y + 44 + 8

    marks["compact"] = (RX, y + 22)
    y = compact(y, "§1", "U03-P0001", "人生苦旅  〔标题〕", "Life’s Bitter Journey", "意见 1 已采纳")
    y = compact(y, "§2", "U03-P0002", "佛陀，是证得万事万物及所有生命本质的觉悟者。他明白…",
                "The Buddha is an enlightened one who has…", "意见 4 已采纳 · 7 句组")

    def expanded(y, sec, bid, meta, chip_items, cn_groups, en_groups, focus=None, issue=None, active=False,
                 footer_note=None):
        cn_runs = group_runs(cn_groups, focus=focus)
        en_runs = group_runs(en_groups, focus=focus)
        cn_h = len(wrap(cn_runs, CNW, 15, CN)) * 25
        en_h = len(wrap(en_runs, ENW, 13.5, EN)) * 21
        body_h = max(cn_h, en_h) + 18
        issue_h = 40 if issue else 0
        total = 30 + body_h + issue_h + 40
        s.rect(RX, y, RW, total, fill="#ffffff", stroke=BLUE if active else LINE, sw=1.6 if active else 1, rx=8)
        s.rect(RX + 1, y + 1, RW - 2, 29, fill="#eef4ff" if active else "#f8fafc", rx=7)
        s.text(RX + 20, y + 20, sec, 13, INK, weight="bold")
        s.text(RX + 48, y + 20, f"{bid} · {meta}", 11.5, MUTED)
        chips_right(s, RX + RW - 12, y + 5, chip_items)
        s.line(MID, y + 30, MID, y + 30 + body_h)
        _, a_cn = rich(s, CNX, y + 38, cn_runs, CNW, 15, 25, CN)
        _, a_en = rich(s, ENX, y + 39, en_runs, ENW, 13.5, 21, EN)
        if focus is not None and a_cn.get("focus") and a_en.get("focus"):
            c0, e0 = a_cn["focus"][0], a_en["focus"][0]
            s.path(f"M{MID - 6},{c0[1] - 5} C{MID + 2},{c0[1] - 5} {MID - 2},{e0[1] - 5} {MID + 6},{e0[1] - 5}",
                   stroke=BLUE, sw=1.5, dash="3,2")
            s.circle(MID, (c0[1] + e0[1]) / 2 - 5, 9, BLUE)
            s.text(MID, (c0[1] + e0[1]) / 2 - 1, "③", 11, "#ffffff", weight="bold", anchor="middle")
        yb = y + 30 + body_h
        if issue:
            s.rect(RX + 10, yb, RW - 20, 32, fill="#fef2f2", stroke="#fca5a5", rx=6)
            s.text(RX + 22, yb + 21, issue, 12.5, "#991b1b", weight="bold")
            bx2 = RX + 22 + tw(issue, 12.5, bold=True) + 14
            w1 = button(s, bx2, yb + 4, "✦ AI 补译", "purple", size=12, h=24, pad=10)
            s.text(bx2 + w1 + 6, yb + 20, "测试端点", 10.5, PURPLE)
            bx3 = bx2 + w1 + 62
            bx3 += button(s, bx3, yb + 4, "✎ 手动改写", "ghost", size=12, h=24, pad=10) + 6
            button(s, bx3, yb + 4, "移除标记", "ghost", size=12, h=24, pad=10)
            marks["ai"] = (bx2 + w1 / 2, yb - 4)
            yb += issue_h
        s.line(RX + 1, yb, RX + RW - 1, yb, stroke="#eceff4")
        buttons(s, RX + 12, yb + 7, [("✎ 编辑英文  Enter", "ghost"), ("整段编辑", "ghost"), ("✐ 笔记", "ghost"),
                                       ("⚑ 标记问题", "ghost"), ("⇄ 对比 step3", "ghost")], gap=6, size=11.5, h=26, pad=10)
        cw = tw("✓ 确认本段  ⌘⇧↵", 12) + 24
        button(s, RX + RW - 12 - cw, yb + 7, "✓ 确认本段  ⌘⇧↵", "disabled", size=12, h=26)
        if footer_note:
            s.text(RX + RW - 20 - cw, yb + 24, footer_note, 11, ORANGE, anchor="end")
        return y + total + 8, a_cn, a_en, (RX + RW - 12 - cw / 2, yb + 4), (RX, y + 15)

    y, c3, a3, confirm_pos, hdr3 = expanded(
        y, "§3", "U03-P0003", "正文 · 6 句组 · 对齐已核验 ✓",
        [("AI 意见 1 · 未决定", ORANGE, "#fff1e6"), ("术语 ⚠ 2", AMBER, "#fef3c7"), ("待处理", MUTED, "#f3f4f6")],
        P3_CN, P3_EN, focus=2, active=True, footer_note="1 条意见未决定")
    marks["row"] = hdr3
    marks["confirm"] = confirm_pos
    if c3.get("focus"):
        marks["focus"] = (RX, c3["focus"][0][1] - 5)
    if a3.get("term"):
        marks["term"] = (RX + RW, a3["term"][0][1] - 5)
    y, _, a4, _, _ = expanded(
        y, "§4", "U03-P0004", "正文 · 4 句组 · 对齐已核验 ✓",
        [("人工标记 1", RED, "#fee2e2"), ("AI 意见 4 · 未决定", ORANGE, "#fff1e6"), ("⚠ 英文含「」", AMBER, "#fef3c7"),
         ("待处理", MUTED, "#f3f4f6")],
        P4_CN, P4_EN, issue="⚑ 漏译（人工标记）· 句组① · 中文「至上」在英文中没有对应",
        footer_note="4 条意见未决定")
    expanded(y, "§5", "U03-P0005", "正文 · 3 句组 · 对齐已核验 ✓",
             [("AI 意见 6 · 未决定", ORANGE, "#fff1e6"), ("待处理", MUTED, "#f3f4f6")], P5_CN, P5_EN)
    s.raw("</g>")
    s.rect(CX0, SB - 46, CX1 - CX0 - 8, 46, fill="url(#fade)")
    s.rect(CX1 - 7, rows_top + 8, 4, 300, fill="#c3cad6", rx=2)
    s.text(CX0 + (CX1 - CX0) / 2, SB - 10, "↓ 继续滚动：§5–§7", 11.5, MUTED, anchor="middle")

    # ── 状态栏 ──
    s.rect(X0, SB, FW, 32, fill="#1f2937")
    s.path(f"M{X0},{SB} L{X0 + FW},{SB} L{X0 + FW},{SB + 20} Q{X0 + FW},{SB + 32} {X0 + FW - 12},{SB + 32} "
           f"L{X0 + 12},{SB + 32} Q{X0},{SB + 32} {X0},{SB + 20} Z", fill="#1f2937")
    items = ["结构台账 r2 · 705 段", "流水线 V0.3.2 · 契约检查通过", "台账：accepted 5 · generated 2",
             "本地检查：⚠ 3", "草稿已自动保存 19:52", "作业：无运行中", "单人模式 · 仅本机 127.0.0.1"]
    sx = X0 + 18
    for i, t in enumerate(items):
        s.text(sx, SB + 21, t, 11.5, "#e5e7eb" if i != 3 else "#fcd34d")
        sx += tw(t, 11.5) + 18
        if i < len(items) - 1:
            s.text(sx - 10, SB + 21, "│", 11.5, "#6b7280")

    # ── 标注 ──
    badge(s, bx - 14, TY + 29, 1)
    badge(s, LX + 236, BY + 26, 2)
    badge(s, *marks["compact"], 3)
    badge(s, marks["row"][0], marks["row"][1], 4)
    if "focus" in marks:
        badge(s, *marks["focus"], 5)
    if "term" in marks:
        badge(s, *marks["term"], 6)
    badge(s, *marks["ai"], 7)
    badge(s, marks["confirm"][0] - 70, marks["confirm"][1], 8)
    badge(s, DX + 8, BY + 30, 9)
    badge(s, X0 + 8, SB + 16, 10)

    # ── 图例 ──
    legend = [
        ("顶栏", "书目路径、批次、候选 A / B / 对比、视图（审前 step3 / AI 修订稿 / 当前稿）、确认进度；全部段确认后「核定落稿」才可用。"),
        ("目录与筛选", "按卷、单元显示段数与进度；本章筛选可只看有意见、红线、未确认、术语告警、人工标记的段。"),
        ("折叠摘要行", "已确认的段自动折叠成一行摘要，点击展开，减少长章节滚动。"),
        ("当前段", "一行一段：左中文（只读）右英文（可编辑），行高取两侧较高者，天然对齐，只有一个滚动条。"),
        ("句组联动", "同组中英同色并编号；光标所在句组加深并连线；橙色下划线是 AI 意见指向的问题片段。"),
        ("术语告警", "中文命中术语表而英文未用规定译法时，英文用波浪线标出（例：行苦 → suffering of conditioning）。"),
        ("AI 补译按钮", "人工发现问题并「⚑ 标记问题」后，段内出现问题条，「AI 补译」只在此时出现；默认测试端点，结果以差异预览返回。"),
        ("段落操作条", "编辑当前句组、整段编辑、笔记、标记问题、对比；意见全部有决定后「确认本段」才可点。"),
        ("详情抽屉", "当前段的 AI 意见卡片（含一致性检查与三版对比）、术语、笔记、版本历史；可收起，让工作区占满。"),
        ("状态栏", "结构台账版本、流水线版本与契约检查、台账状态、本地检查、自动保存、作业；单人版只监听本机。"),
    ]
    ly = Y0 + FH + 26
    colw = (FW) / 5
    for i, (title, desc) in enumerate(legend):
        col, row = i % 5, i // 5
        x = X0 + col * colw
        yy = ly + row * 88
        badge(s, x + 12, yy + 10, i + 1)
        s.text(x + 32, yy + 15, title, 13.5, INK, weight="bold")
        para(s, x + 32, yy + 22, desc, colw - 48, 11.5, 17, "#4b5563")
    s.save(OUT1)


# ── 原型 2：页面切换与状态说明 ──────────────────────────────────────────────

def frame(s, x, y, w, h, title):
    s.rect(x, y, w, h, fill="#ffffff", stroke="#cfd5df", rx=10, filt="sh2")
    s.path(f"M{x},{y + 24} L{x},{y + 10} Q{x},{y} {x + 10},{y} L{x + w - 10},{y} Q{x + w},{y} {x + w},{y + 10} "
           f"L{x + w},{y + 24} Z", fill="#eef1f5")
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        s.circle(x + 12 + i * 12, y + 12, 3.6, c)
    s.text(x + 52, y + 16.5, title, 11.5, "#374151", weight="bold")


def panel(s, x, y, w, h, code, title, trigger, caption):
    s.rect(x, y, w, h, fill="#ffffff", stroke="#cfd5df", rx=12, filt="sh2")
    s.rect(x + 14, y + 13, tw(code, 12, bold=True) + 14, 22, fill="#0f172a", rx=6)
    s.text(x + 21, y + 28.5, code, 12, "#ffffff", weight="bold")
    s.text(x + 30 + tw(code, 12, bold=True), y + 29, title, 15, INK, weight="bold")
    chips_right(s, x + w - 14, y + 14, [("触发：" + trigger, BLUE, "#eef4ff")], size=11)
    s.line(x + 14, y + 46, x + w - 14, y + 46, stroke="#eceff4")
    s.rect(x + 1, y + h - 62, w - 2, 61, fill="#f8fafc", rx=11)
    s.line(x + 1, y + h - 62, x + w - 1, y + h - 62, stroke="#eceff4")
    para(s, x + 16, y + h - 54, caption, w - 32, 12, 18, "#4b5563")


def arrow(s, x1, y1, x2, y2, label=None, color="#475569", marker="arw", dash=None, lx=None, ly=None, size=11.5,
          anchor="middle", curve=None):
    if curve is None:
        s.line(x1, y1, x2, y2, stroke=color, sw=1.6, dash=dash, marker=marker)
    else:
        s.path(f"M{x1},{y1} Q{curve[0]},{curve[1]} {x2},{y2}", stroke=color, sw=1.6, dash=dash, marker=marker)
    if label:
        if curve is None:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2 - 8
        else:
            mx = 0.25 * x1 + 0.5 * curve[0] + 0.25 * x2
            my = 0.25 * y1 + 0.5 * curve[1] + 0.25 * y2 + (18 if curve[1] > max(y1, y2) else -8)
        tx = lx if lx is not None else mx
        ty = ly if ly is not None else my
        tw_ = tw(label, size)
        bx = tx - tw_ / 2 if anchor == "middle" else (tx if anchor == "start" else tx - tw_)
        s.rect(bx - 5, ty - size - 2, tw_ + 10, size + 9, fill="#f4f6fa", rx=4)
        s.text(tx, ty, label, size, color, anchor=anchor, weight="bold")


def build_prototype2():
    W, H = 1800, 1700
    s = Svg(W, H, "原型2 页面切换与交互状态说明 · 网页版中英对照翻译编辑工具（单人版 V1）")
    s.rect(0, 0, W, H, fill="#f4f6fa")
    s.text(40, 44, "原型 ②  页面切换与交互状态说明 · 单人版 V1", 24, INK, weight="bold")
    s.text(40, 70, "A 为一级页面之间的切换；B 为对照工作区内不跳页的状态切换；C 为段落状态机；"
           "D 为《快乐之源》首批任务规划（假设数据）与后续协作版预留。", 13.5, MUTED)

    # ── A. 页面地图 ──
    s.text(40, 112, "A. 页面地图（一级页面切换）", 17, INK, weight="bold")
    TW_, TH = 380, 232
    xs = [40, 487, 934, 1381]
    ty = 132
    # A1 首页
    x = xs[0]
    frame(s, x, ty, TW_, TH, "首页 · 我的审校计划")
    s.text(x + 16, ty + 50, "快乐之源", 15, INK, weight="bold")
    s.text(x + 16, ty + 68, "结构台账 r2 · 62 单元 · 705 段", 10.5, MUTED)
    button(s, x + 200, ty + 36, "继续：卷一·人生苦旅 §3 →", "primary", size=10.5, h=24, pad=8)
    rows = [("序", 9, 9), ("卷一", 6, 134), ("卷二", 0, 183), ("卷三", 0, 168), ("卷四", 0, 211)]
    yy = ty + 86
    for name, done, total in rows:
        s.text(x + 16, yy + 11, name, 11.5, "#374151")
        s.rect(x + 56, yy + 3, 200, 9, fill="#e5e7eb", rx=4.5)
        if done:
            s.rect(x + 56, yy + 3, max(200 * done / total, 6), 9, fill=GREEN if done == total else BLUE, rx=4.5)
        s.text(x + 266, yy + 11, f"{done}/{total} 段", 10.5, MUTED)
        yy += 20
    s.rect(x + 12, ty + 192, TW_ - 24, 30, fill="#f8fafc", stroke=LINE, rx=6)
    s.text(x + 22, ty + 211, "今日（目标 12 段）：人生苦旅 余 5 段 · 苦从何来 10 段", 11, "#374151")
    # A2 工作区
    x = xs[1]
    frame(s, x, ty, TW_, TH, "对照工作区 · 卷一 › 人生苦旅 · 候选 A")
    s.rect(x + 8, ty + 32, 56, TH - 40, fill="#f1f5f9", rx=4)
    for i in range(9):
        s.rect(x + 14, ty + 42 + i * 18, 40 - (i % 3) * 8, 6, fill="#cbd5e1" if i != 3 else BLUE, rx=3)
    mx, mw = x + 72, 226
    for i, (hgt, act) in enumerate(((16, False), (16, False), (86, True), (52, False))):
        yb = ty + 34 + sum(h + 6 for h, _ in ((16, 0), (16, 0), (86, 0), (52, 0))[:i])
        s.rect(mx, yb, mw, hgt, fill="#ffffff", stroke=BLUE if act else LINE, sw=1.4 if act else 1, rx=4)
        if hgt > 20:
            for j in range((hgt - 12) // 10):
                c = GROUP_BG[j % 6]
                s.rect(mx + 6, yb + 7 + j * 10, 96 - (j % 2) * 18, 6, fill=FOCUS_BG if (act and j == 2) else c, rx=2)
                s.rect(mx + 118, yb + 7 + j * 10, 100 - (j % 3) * 14, 6, fill=FOCUS_BG if (act and j == 2) else c, rx=2)
            s.line(mx + mw / 2, yb + 4, mx + mw / 2, yb + hgt - 4)
        else:
            s.rect(mx + 6, yb + 5, 80, 6, fill="#d1d5db", rx=3)
            s.rect(mx + 118, yb + 5, 80, 6, fill="#d1d5db", rx=3)
            s.rect(mx + mw - 28, yb + 4, 22, 8, fill="#dcfce7", rx=4)
    s.rect(x + 306, ty + 32, 66, TH - 40, fill="#fbfcfe", stroke=LINE, rx=4)
    for i in range(3):
        s.rect(x + 312, ty + 40 + i * 58, 54, 50, fill="#ffffff", stroke="#f0c49a" if i == 0 else LINE, rx=4)
        for j in range(3):
            s.rect(x + 318, ty + 48 + i * 58 + j * 12, 40 - j * 8, 5, fill="#d1d5db", rx=2)
    # A3 落稿向导
    x = xs[2]
    frame(s, x, ty, TW_, TH, "核定落稿 · 卷一 › 人生苦旅 · 候选 A")
    steps = ["预检", "差异", "依据", "执行", "检查"]
    for i, t in enumerate(steps):
        cx = x + 40 + i * 75
        s.circle(cx, ty + 48, 10, GREEN if i < 2 else ("#ffffff"), BLUE if i == 2 else ("#cbd5e1" if i > 2 else None), 2)
        s.text(cx, ty + 52, "✓" if i < 2 else str(i + 1), 10.5, "#ffffff" if i < 2 else (BLUE if i == 2 else FAINT),
               weight="bold", anchor="middle")
        s.text(cx, ty + 74, t, 10.5, INK if i == 2 else MUTED, anchor="middle", weight="bold" if i == 2 else None)
        if i < 4:
            s.line(cx + 12, ty + 48, cx + 63, ty + 48, stroke=GREEN if i < 1 else "#cbd5e1", sw=2)
    s.rect(x + 12, ty + 84, TW_ - 24, 98, fill="#f8fafc", stroke=LINE, rx=6)
    s.text(x + 22, ty + 102, "依据（自动汇总，可修改）", 10.5, MUTED, weight="bold")
    para(s, x + 22, ty + 108, "AI 意见 26 条：采纳 19 · 部分采纳 3 · 不采纳 4（均有理由）；人工标记 1 条已补译并确认；"
         "术语告警 2 条已处理。", TW_ - 44, 11, 16, "#374151")
    s.text(x + 22, ty + 172, "将执行：manual_revision prepare → apply → refresh（卷一）", 10, MUTED)
    button(s, x + TW_ - 190, ty + 192, "上一步", "ghost", size=11, h=26, pad=10)
    button(s, x + TW_ - 118, ty + 192, "提交落稿", "primary", size=11, h=26, pad=12)
    # A4 发布门禁
    x = xs[3]
    frame(s, x, ty, TW_, TH, "发布门禁 · 卷一（P5）")
    gates = [("PASS", GREEN, "#dcfce7", "合订稿与审核表 H 列逐句一致"), ("PASS", GREEN, "#dcfce7", "Step4 证据覆盖 134/134 块"),
             ("WARN", AMBER, "#fef3c7", "疑似 you/one 口吻 2 处"), ("PASS", GREEN, "#dcfce7", "批准指纹与合订稿一致")]
    yy = ty + 36
    for tag, fg, bg, t in gates:
        chip(s, x + 14, yy, tag, fg, bg, size=10, h=18)
        s.text(x + 70, yy + 13, t, 11, "#374151")
        yy += 26
    s.rect(x + 70, yy - 4, TW_ - 86, 24, fill="#ffffff", stroke="#fcd34d", rx=5)
    s.text(x + 78, yy + 12, "WARN 接受理由：引文中的 you 为直接引语…", 10.5, MUTED)
    yy += 32
    s.text(x + 14, yy + 14, "批准人：本人（单人版）", 11, "#374151")
    button(s, x + TW_ - 214, yy, "批准", "green", size=11, h=26, pad=12)
    button(s, x + TW_ - 152, yy, "导出交付 Word", "ghost", size=11, h=26, pad=10)
    s.text(x + TW_ - 14, ty + TH - 8, "（示意结果）", 9.5, FAINT, anchor="end")

    caps = [
        "打开即进入计划页：按卷显示进度与今日目标，一键回到上次停留的段落。",
        "主要工作页（见原型 ①）。审校、编辑、意见决策、AI 补译、候选对比都在此页内完成，不跳页。",
        "本章全部段确认后进入：预检 → 差异预览 → 填写依据 → 后台执行流水线命令 → 交付形式检查。",
        "整卷各章落稿后可用（P5）：展示 release_gate 结果，WARN 须写接受理由，批准后才可导出交付 Word。",
    ]
    for x, c in zip(xs, caps):
        para(s, x + 4, ty + TH + 10, c, TW_ - 8, 12, 18, "#4b5563")
    my = ty + TH / 2
    arrow(s, xs[0] + TW_ + 6, my, xs[1] - 6, my, "点单元", BLUE, "arwB", ly=my - 10, size=11)
    arrow(s, xs[1] + TW_ + 6, my, xs[2] - 6, my, "核定落稿", BLUE, "arwB", ly=my - 10, size=11)
    arrow(s, xs[2] + TW_ + 6, my, xs[3] - 6, my, "整卷落稿", BLUE, "arwB", ly=my - 10, size=11)
    y0b = ty + TH + 52
    arrow(s, xs[2] + 40, y0b, xs[1] + 300, y0b, "预检不通过 → 回到问题段", RED, "arwR", dash="5,4",
          curve=((xs[2] + 40 + xs[1] + 300) / 2, y0b + 40), lx=xs[1] + 288, ly=y0b + 22, anchor="end")
    arrow(s, xs[3] + 40, y0b, xs[1] + 340, y0b + 2, "门禁 FAIL → 回到对应段修改", RED, "arwR", dash="5,4",
          curve=((xs[3] + 40 + xs[1] + 340) / 2, y0b + 96))
    s.text(xs[0] + 4, ty + TH + 66, "状态栏「作业」可打开作业中心抽屉：", 11.5, MUTED)
    s.text(xs[0] + 4, ty + TH + 84, "落稿、补译、刷新、门禁检查的进度与日志。", 11.5, MUTED)

    # ── B. 工作区内状态切换 ──
    BYT = 512
    s.text(40, BYT, "B. 对照工作区内的状态切换（同一页面，不跳转）", 17, INK, weight="bold")
    PW, PH = 553, 318
    px = [40, 623, 1206]
    py = [BYT + 20, BYT + 20 + PH + 26]

    # B1 句组编辑
    x, y = px[0], py[0]
    panel(s, x, y, PW, PH, "B1", "阅读 → 句组编辑", "点击英文句组 / Enter",
          "编辑只作用于当前句组，中英句组映射保持有效；拆句、并句改用「整段编辑」，保存后该段对齐变为“待核验”。"
          "停止输入 2 秒自动保存，保存时统一引号、配平 <u>。")
    rich(s, x + 16, y + 60, [("③", {"fill": GROUP_FG[2], "bold": True}),
                              ("苦苦，就是前苦未尽，后苦又来的痛苦，", {"bg": FOCUS_BG}),
                              ("或说是", {"bg": FOCUS_BG, **SPAN_OP}),
                              ("“得到了”就会感受到的苦，例如生病、遇上天灾人祸等等。", {"bg": FOCUS_BG})], 176, 13.5, 22, CN)
    s.line(x + 204, y + 58, x + 204, y + 236)
    ex, ew = x + 216, PW - 232
    s.rect(ex, y + 56, ew, 140, fill="#ffffff", stroke=BLUE, sw=2, rx=6)
    rich(s, ex + 10, y + 64, [("The suffering of pain means that before one pain ends, another arrives, or ", None),
                              ("we might say it’s", {"strike": True, "fill": RED, "bg": "#fee2e2"}), (" ", None),
                              ("in other words, it is", {"bg": "#dcfce7", "fill": "#166534"}),
                              (" the suffering we feel when we “gain something”—for example, falling ill, encountering "
                               "natural disasters or man-made calamities.", None)], ew - 20, 12.5, 19, EN)
    s.text(ex + 4, y + 214, "对比基准：AI 修订稿 ▾", 11, MUTED)
    s.text(ex + 4, y + 234, "● 已自动保存 19:52", 11, GREEN)
    buttons(s, ex + ew - 132, y + 202, [("撤销", "ghost"), ("完成 Esc", "primary")], gap=6, size=11, h=24, pad=9)
    chip(s, x + 16, y + 206, "草稿 ✎", ORANGE, "#fff1e6", size=11)

    # B2 意见决策
    x, y = px[1], py[0]
    panel(s, x, y, PW, PH, "B2", "AI 意见决策", "抽屉意见卡片 / A · R",
          "每条 AI 意见都要有决定：采纳 / 部分采纳 / 不采纳（须写理由）/ 待定。"
          "红线意见（1.1.1、1.1.3）未决定时，「确认本段」不可用。决定写入审核表 Q 列。")
    cx_, cw_ = x + 16, 262
    s.rect(cx_, y + 58, cw_, 176, fill="#ffffff", stroke="#f0c49a", rx=8)
    s.text(cx_ + 12, y + 80, "①  2.1.1 第一人称保留", 12.5, INK, weight="bold")
    s.text(cx_ + 12, y + 100, "句组 ③ · 问题片段：we might say", 11, MUTED)
    para(s, cx_ + 12, y + 108, "应为 “or it could be said” 或 “or in other words”。", cw_ - 24, 11.5, 17, "#374151")
    bxx = cx_ + 12
    yb = y + 150
    w1 = button(s, bxx, yb, "采纳并改写", "primary", size=11, h=24, pad=8)
    w2 = button(s, bxx + w1 + 6, yb, "不采纳…", "ghost", size=11, h=24, pad=8)
    button(s, bxx, yb + 32, "部分采纳", "ghost", size=11, h=24, pad=8)
    button(s, bxx + 74, yb + 32, "待定", "ghost", size=11, h=24, pad=8)
    ox = x + 300
    s.rect(ox, y + 58, PW - 316, 74, fill="#eef4ff", stroke="#bfd3ff", rx=8)
    para(s, ox + 10, y + 64, "采纳并改写 → 跳到 B1 编辑态，句组 ③ 预填 “or in other words, it is”，意见标记“采纳”。",
         PW - 336, 11.5, 17, "#1e3a8a")
    s.rect(ox, y + 146, PW - 316, 88, fill="#ffffff", stroke="#cfd5df", rx=8, filt="sh2")
    s.text(ox + 10, y + 166, "不采纳理由（必填）", 11, MUTED, weight="bold")
    s.rect(ox + 10, y + 174, PW - 336, 26, fill="#ffffff", stroke=BLUE, rx=5)
    s.text(ox + 16, y + 191, "保留 we，与全书第一人称口径一致", 11, INK)
    button(s, ox + PW - 376, y + 205, "保存决定", "primary", size=10.5, h=22, pad=8)
    arrow(s, cx_ + cw_ + 2, yb + 12, ox - 4, y + 96, None, BLUE, "arwB")
    arrow(s, cx_ + cw_ + 2, yb + 12, ox - 4, y + 186, None, BLUE, "arwB")

    # B3 漏译 → AI 补译
    x, y = px[2], py[0]
    panel(s, x, y, PW, PH, "B3", "标记问题 → AI 补译", "⚑ 标记问题 → ✦ AI 补译",
          "「AI 补译」只在人工标记问题后出现。模型只返回最小替换 old → new，old 须在英文中唯一出现；"
          "采用后成为草稿，仍需人工确认本段。默认测试端点，切正式端点须在作业设置里显式确认。")
    sw_ = (PW - 32 - 24) / 3
    xs3 = [x + 16 + i * (sw_ + 12) for i in range(3)]
    for i, t in enumerate(("① 人工标记", "② 补译作业", "③ 补丁预览")):
        s.text(xs3[i], y + 70, t, 12, INK, weight="bold")
    # 步骤 1
    rich(s, xs3[0], y + 80, [("放弃世间", None), ("至上的", MISS_CN), ("权力与财富", None)], sw_, 13, 20, CN)
    s.rect(xs3[0], y + 112, sw_, 96, fill="#ffffff", stroke="#cfd5df", rx=6, filt="sh2")
    s.text(xs3[0] + 10, y + 130, "⚑ 标记问题 ▸", 11, MUTED)
    for j, t in enumerate(("漏译", "错译", "术语", "其他")):
        if j == 0:
            s.rect(xs3[0] + 4, y + 137, sw_ - 8, 18, fill="#fee2e2", rx=4)
        s.text(xs3[0] + 14, y + 150 + j * 17, t, 11.5, RED if j == 0 else "#374151", weight="bold" if j == 0 else None)
    # 步骤 2
    button(s, xs3[1], y + 80, "✦ AI 补译", "purple", size=11.5, h=26, pad=10)
    s.rect(xs3[1], y + 116, sw_, 92, fill="#f5f3ff", stroke="#ddd6fe", rx=6)
    s.text(xs3[1] + 10, y + 136, "作业运行中…", 11.5, PURPLE, weight="bold")
    s.text(xs3[1] + 10, y + 154, "测试端点 · 单段 · 1 次调用", 10.5, MUTED)
    s.rect(xs3[1] + 10, y + 166, sw_ - 20, 6, fill="#ede9fe", rx=3)
    s.rect(xs3[1] + 10, y + 166, (sw_ - 20) * 0.6, 6, fill=PURPLE, rx=3)
    s.text(xs3[1] + 10, y + 194, "可继续审其他段", 10.5, MUTED)
    # 步骤 3
    s.rect(xs3[2], y + 80, sw_, 128, fill="#ffffff", stroke="#cfd5df", rx=6)
    s.text(xs3[2] + 8, y + 97, "old", 10.5, MUTED, weight="bold")
    rich(s, xs3[2] + 36, y + 85, [("worldly power and wealth", {"fill": RED, "strike": True})], sw_ - 44, 11.5, 16, EN)
    s.text(xs3[2] + 8, y + 133, "new", 10.5, MUTED, weight="bold")
    rich(s, xs3[2] + 36, y + 121, [("the highest", {"bg": "#dcfce7", "fill": "#166534"}),
                                   (" worldly power and wealth", None)], sw_ - 44, 11.5, 16, EN)
    s.text(xs3[2] + 8, y + 170, "✓ old 唯一出现", 10.5, GREEN)
    buttons(s, xs3[2] + 6, y + 180, [("采用为草稿", "primary"), ("放弃", "ghost")], gap=4, size=10, h=22, pad=6)
    arrow(s, xs3[0] + sw_ - 8, y + 146, xs3[1] - 2, y + 93, None, PURPLE, "arwP")
    arrow(s, xs3[1] + sw_ + 1, y + 160, xs3[2] - 3, y + 160, None, PURPLE, "arwP")

    # B4 候选对比
    x, y = px[0], py[1]
    panel(s, x, y, PW, PH, "B4", "候选对比 A | B", "顶栏候选切到「对比」",
          "右栏分成 A | B 两列并标出差异；可逐句借用另一候选的写法（成为草稿），或把整章选定为某一候选。")
    rich(s, x + 16, y + 60, [("③", {"fill": GROUP_FG[2], "bold": True}),
                              ("苦苦，就是前苦未尽，后苦又来的痛苦，或说是“得到了”就会感受到的苦…", {"bg": FOCUS_BG})],
         136, 13, 21, CN)
    s.line(x + 162, y + 56, x + 162, y + 230)
    colw = (PW - 192) / 2
    for i, (cand, runs, tag) in enumerate((
        ("候选 A", [("…another arrives, or ", None), ("we might say", SPAN_OP),
                    (" it’s the suffering we feel when we “gain something”…", None)], None),
        ("候选 B", [("…another arrives, or the suffering we feel when we “gain something”…", None)],
         ("已规避 2.1.1", GREEN, "#dcfce7")),
    )):
        cx3 = x + 174 + i * (colw + 6)
        s.rect(cx3, y + 56, colw, 136, fill="#ffffff" if i == 0 else "#f6fffa", stroke=LINE, rx=6)
        s.text(cx3 + 10, y + 75, cand, 12, INK, weight="bold")
        if tag:
            chip(s, cx3 + colw - tw(tag[0], 10.5) - 26, y + 62, tag[0], tag[1], tag[2], size=10.5, h=18)
        rich(s, cx3 + 10, y + 84, runs, colw - 20, 12.5, 19, EN)
    buttons(s, x + 174, y + 204, [("借用 B 的此句（成为草稿）", "ghost"), ("选定候选 B 为本章交付候选", "ghost")],
            gap=6, size=11, h=24, pad=8)

    # B5 版本历史
    x, y = px[1], py[1]
    panel(s, x, y, PW, PH, "B5", "版本历史与差异", "抽屉「历史」页",
          "同一段 step1 → step4 → 人工草稿 → 已落稿的时间线；任选两版做词级差异。落稿后旧版本仍可查看，不可直接编辑。")
    tl = [("step1 翻译", "11-12", False), ("step2 复核", "11-12", False), ("step3 易读性", "11-12", True),
          ("step4 AI 修订", "11-12", False), ("人工草稿", "今天 19:52", True), ("已落稿", "—", False)]
    for i, (t, d, sel) in enumerate(tl):
        yy = y + 66 + i * 28
        if i < len(tl) - 1:
            s.line(x + 26, yy + 6, x + 26, yy + 34, stroke="#cbd5e1", sw=2)
        s.circle(x + 26, yy + 6, 6, BLUE if sel else "#ffffff", BLUE if sel else "#94a3b8", 2)
        s.text(x + 40, yy + 10, t, 12, INK if sel else "#374151", weight="bold" if sel else None)
        s.text(x + 176, yy + 10, d, 10.5, MUTED, anchor="end")
    dx = x + 196
    s.rect(dx, y + 58, PW - 212, 176, fill="#ffffff", stroke=LINE, rx=6)
    s.text(dx + 10, y + 78, "step3 ⇄ 人工草稿", 12, INK, weight="bold")
    rich(s, dx + 10, y + 88, [("The suffering of pain means that before one pain ends, another arrives, or ", None),
                              ("we might say it’s", {"strike": True, "fill": RED, "bg": "#fee2e2"}), (" ", None),
                              ("in other words, it is", {"bg": "#dcfce7", "fill": "#166534"}),
                              (" the suffering we feel when we “gain something”…", None)], PW - 232, 12.5, 19, EN)
    s.text(dx + 10, y + 222, "删除 4 词 · 新增 4 词", 10.5, MUTED)

    # B6 视图切换
    x, y = px[2], py[1]
    panel(s, x, y, PW, PH, "B6", "视图切换", "顶栏「视图」",
          "视图只切换右栏显示的版本，不改数据；编辑始终作用于「当前稿」（= 已落稿正文 + 未落稿草稿）。"
          "「显示修订标记」开关控制 <u> 下划线是否可见。")
    s.rect(x + 16, y + 58, 252, 26, fill="#f1f5f9", rx=6)
    for i, t in enumerate(("审前 step3", "AI 修订稿", "当前稿")):
        if i == 2:
            s.rect(x + 19 + i * 83, y + 61, 80, 20, fill="#ffffff", stroke="#cfd5df", rx=5)
        s.text(x + 59 + i * 83, y + 75.5, t, 11, INK if i == 2 else MUTED, anchor="middle", weight="bold" if i == 2 else None)
    s.rect(x + PW - 150, y + 61, 28, 16, fill=BLUE, rx=8)
    s.circle(x + PW - 130, y + 69, 6, "#ffffff")
    s.text(x + PW - 116, y + 74, "显示修订标记", 11, "#374151")
    vy = y + 98
    for label, runs, extra in (
        ("审前 step3", [("…another arrives, or ", None), ("we might say it’s the suffering", {"ul": "#64748b", "ulw": 1.2}),
                        (" we feel when we “gain something”…", None)], None),
        ("AI 修订稿", [("…another arrives, or ", None), ("we might say", SPAN_OP),
                       (" it’s the suffering we feel when we “gain something”…", None)], None),
        ("当前稿", [("…another arrives, or ", None), ("in other words, it is", {"ul": "#64748b", "ulw": 1.2}),
                   (" the suffering we feel when we “gain something”…", None)], ("草稿 ✎", ORANGE, "#fff1e6")),
    ):
        bg = "#eef4ff" if label == "当前稿" else "#ffffff"
        s.rect(x + 16, vy, PW - 32, 42, fill=bg, stroke=LINE, rx=6)
        s.text(x + 26, vy + 25, label, 11, MUTED, weight="bold")
        rich(s, x + 100, vy + 6, runs, PW - 210, 12.5, 18, EN)
        if extra:
            chip(s, x + PW - 90, vy + 11, extra[0], extra[1], extra[2], size=10.5, h=20)
        vy += 48

    # ── C. 段落状态机 ──
    CY = py[1] + PH + 50
    s.text(40, CY, "C. 段落状态机", 17, INK, weight="bold")
    nodes = {
        "todo": (44, CY + 70, "未处理", "#f3f4f6", "#9ca3af", "尚无草稿与决定"),
        "doing": (296, CY + 70, "处理中", "#fff7ed", "#fb923c", "有草稿 / 意见待决定"),
        "ok": (548, CY + 70, "已确认", "#ecfdf5", "#22c55e", "意见全部有决定"),
        "done": (800, CY + 70, "已落稿", "#eff6ff", "#3b82f6", "写回 step4 并重签证书"),
        "ai": (296, CY + 220, "AI 补译预览", "#f5f3ff", "#a78bfa", "补丁待采用"),
        "stale": (800, CY + 220, "需重新审核", "#fef2f2", "#f87171", "上游 step3 / 源段已变"),
    }
    NW, NH = 160, 56
    for key, (nx, ny, t, bg, bd, sub) in nodes.items():
        s.rect(nx, ny, NW, NH, fill=bg, stroke=bd, sw=1.6, rx=10)
        s.text(nx + NW / 2, ny + 24, t, 14, INK, weight="bold", anchor="middle")
        s.text(nx + NW / 2, ny + 43, sub, 11, MUTED, anchor="middle")

    def c(key, side):
        nx, ny = nodes[key][:2]
        return {"r": (nx + NW, ny + NH / 2), "l": (nx, ny + NH / 2), "t": (nx + NW / 2, ny), "b": (nx + NW / 2, ny + NH)}[side]

    a, b = c("todo", "r"), c("doing", "l")
    arrow(s, a[0] + 2, a[1], b[0] - 4, b[1], "编辑 / 决定", size=11)
    a, b = c("doing", "r"), c("ok", "l")
    arrow(s, a[0] + 2, a[1], b[0] - 4, b[1], "确认本段", size=11)
    a, b = c("ok", "r"), c("done", "l")
    arrow(s, a[0] + 2, a[1], b[0] - 4, b[1], "核定落稿", BLUE, "arwB", size=11)
    a, b = c("ok", "t"), c("doing", "t")
    arrow(s, a[0], a[1] - 2, b[0] + 10, b[1] - 4, "再改正文 → 确认失效", RED, "arwR", dash="5,4",
          curve=((a[0] + b[0]) / 2, a[1] - 60), size=11)
    a, b = c("doing", "b"), c("ai", "t")
    arrow(s, a[0] - 30, a[1] + 2, b[0] - 30, b[1] - 4, None, PURPLE, "arwP")
    s.text(a[0] - 40, (a[1] + b[1]) / 2 + 4, "✦ AI 补译", 11, PURPLE, anchor="end", weight="bold")
    arrow(s, b[0] + 30, b[1] - 2, a[0] + 30, a[1] + 4, None, PURPLE, "arwP")
    s.text(a[0] + 40, (a[1] + b[1]) / 2 + 4, "采用为草稿 / 放弃", 11, PURPLE, anchor="start", weight="bold")
    a, b = c("done", "b"), c("stale", "t")
    arrow(s, a[0], a[1] + 2, b[0], b[1] - 4, None, RED, "arwR", dash="5,4")
    s.text(a[0] - 10, (a[1] + b[1]) / 2 + 4, "流水线重跑后指纹变化", 11, RED, anchor="end", weight="bold")
    a = c("stale", "l")
    db = c("doing", "b")
    turn_x, turn_y = a[0] - 120, db[1] + 34
    s.path(f"M{a[0] - 2},{a[1]} L{turn_x},{a[1]} L{turn_x},{turn_y} L{db[0] + 60},{turn_y} L{db[0] + 60},{db[1] + 5}",
           stroke=RED, sw=1.6, dash="5,4", marker="arwR")
    s.text(turn_x + 8, a[1] - 8, "重新进入审校", 11, RED, anchor="start", weight="bold")

    # ── D. 任务规划 ──
    DX0 = 1000
    s.text(DX0, CY, "D. 首批任务规划：《快乐之源》（假设数据）", 17, INK, weight="bold")
    cols = [("顺序", 54), ("范围", 268), ("段数", 64), ("计划", 112), ("状态", 262)]
    tx0, ty0 = DX0, CY + 22
    tw_all = sum(w for _, w in cols)
    s.rect(tx0, ty0, tw_all, 30, fill="#e9edf3", rx=6)
    xx = tx0
    for t, w in cols:
        s.text(xx + 10, ty0 + 20, t, 12, "#374151", weight="bold")
        xx += w
    data = [
        ("0", "序", "9", "已完成", ("✓ 已落稿（示例）", GREEN, "#dcfce7")),
        ("1", "卷一 我们的困惑：不快乐（12 单元）", "134", "第 1–3 周", ("进行中 6 / 134", BLUE, "#e0ebff")),
        ("2", "卷二 寻找快乐并不难（15 单元）", "183", "第 4–6 周", ("未开始", MUTED, "#f3f4f6")),
        ("3", "卷三 快乐的真谛（12 单元）", "168", "第 7–9 周", ("未开始", MUTED, "#f3f4f6")),
        ("4", "卷四 快乐前行（22 单元）", "211", "第 10–12 周", ("未开始", MUTED, "#f3f4f6")),
    ]
    yy = ty0 + 30
    for i, row in enumerate(data):
        s.rect(tx0, yy, tw_all, 30, fill="#ffffff" if i % 2 == 0 else "#fafbfc")
        xx = tx0
        for j, (_, w) in enumerate(cols):
            v = row[j]
            if j == 4:
                chip(s, xx + 8, yy + 5, v[0], v[1], v[2], size=11, h=20)
            else:
                s.text(xx + 10, yy + 20, v, 12, INK if j == 1 else "#374151")
            xx += w
        yy += 30
    s.line(tx0, yy, tx0 + tw_all, yy, stroke="#cbd5e1")
    s.text(tx0 + 10, yy + 22, "合计 705 段 · 按 12 段/天、每周 5 天估算约 12 周；每卷各章都确认后做一次整卷 refresh。", 11.5, MUTED)
    vy = yy + 40
    s.rect(tx0, vy, tw_all, 132, fill="#ffffff", stroke="#94a3b8", sw=1.4, rx=10, dash="6,4")
    s.text(tx0 + 16, vy + 26, "后续协作版（V2）预留 — V1 界面不显示这些入口", 13.5, INK, weight="bold")
    for i, t in enumerate(("任务分发：按单元派给二审 / 三审，首页变为「我的任务」",
                           "角色与权限：二审只批注、三审改稿、裁决人落稿、批准人批准",
                           "段级软锁与心跳；他人正在编辑时只读并提示",
                           "批注流转与 @ 提醒；多人进度看板")):
        s.text(tx0 + 20, vy + 50 + i * 20, "·  " + t, 12, "#374151")

    # ── 快捷键 ──
    s.rect(40, H - 54, W - 80, 34, fill="#ffffff", stroke=LINE, rx=8)
    s.text(56, H - 32, "快捷键：J / K 上下段 · Enter 编辑当前句组 · Esc 退出编辑 · A 采纳 · R 不采纳 · N 下一条未决定意见 · "
           "⌘⇧↵ 确认本段 · / 搜索 · ⌘K 跳转单元", 12.5, "#374151")
    s.save(OUT2)


if __name__ == "__main__":
    build_prototype1()
    build_prototype2()
    print(OUT1)
    print(OUT2)

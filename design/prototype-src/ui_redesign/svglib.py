"""新版 UI 设计稿 SVG 绘制库：配色令牌、文本度量/换行、通用组件。

只依赖标准库。文字宽度为近似度量（CJK=1em，拉丁≈0.54em），
渲染后以浏览器截图复核，不追求排版引擎级精度。
"""
from __future__ import annotations

import re
from pathlib import Path
from xml.sax.saxutils import escape

# ── 配色令牌 ────────────────────────────────────────────────────────────────
# 浅色主题「纸白 · 雾灰 · 靛墨」
L = dict(
    canvas="#F2F3EF", surface="#FFFFFF", sunken="#F7F8F5", src="#F5F5F0",
    line="#E2E4DD", line2="#CCD0C6",
    ink="#1E2330", ink2="#4B5366", ink3="#656D82",
    primary="#3647A6", primary_h="#2B3A8A", primary_soft="#E9ECFA", primary_bd="#C6CEF0",
    rail="#171C2E", rail_ink="#AEB6CF", rail_on="#2A3354",
    danger="#C23B2E", danger_bg="#FCECEA", danger_bd="#F0C4BE",
    warn="#9A5F0C", warn_bg="#FFF3DA", warn_bd="#EBCF9A",
    ok="#23704F", ok_bg="#E4F4EB", ok_bd="#B6DEC8",
    ai="#6B42C9", ai_bg="#F0EAFC", ai_bd="#D4C6F2",
    term="#0A7074", term_bg="#DFF3F2", term_bd="#AEDBDA",
    park="#5F6B7E", park_bg="#ECEFF3", park_bd="#CDD3DC",
)
# 夜读主题
D = dict(
    canvas="#10131D", surface="#1A1F2D", sunken="#151926", src="#161A27",
    line="#2A3042", line2="#3A4260",
    ink="#E6E9F2", ink2="#AEB6CA", ink3="#8089A0",
    primary="#8EA0FF", primary_h="#A9B7FF", primary_soft="#232B52", primary_bd="#3B4682",
    rail="#0C0F18", rail_ink="#8E97B3", rail_on="#232A45",
    danger="#FF8A7D", danger_bg="#3A1E1F", danger_bd="#6B3434",
    warn="#F0B85A", warn_bg="#3A2D14", warn_bd="#6B5222",
    ok="#6FD0A0", ok_bg="#16342A", ok_bd="#27604B",
    ai="#B79BFF", ai_bg="#2B2250", ai_bd="#4B3C86",
    term="#5FD6D6", term_bg="#12363A", term_bd="#22666B",
    park="#9AA5B8", park_bg="#232937", park_bd="#3A4358",
)
# 句组 6 色（背景 / 下划线）
GROUPS = [
    ("#FFF0C2", "#E0A800"), ("#DCEBFF", "#4A86E8"), ("#E1F5DA", "#4CAF50"),
    ("#FBE0EC", "#D6568A"), ("#E8E2FB", "#8A6BDB"), ("#D9F1F0", "#2AA7A3"),
]

UI = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','Microsoft YaHei',-apple-system,sans-serif"
SERIF = "'Songti SC','Noto Serif SC','Iowan Old Style','Source Serif 4',Georgia,serif"
MONO = "'SF Mono','JetBrains Mono',Menlo,Consolas,monospace"

TONES = ["danger", "warn", "ok", "ai", "term", "park"]


def tone(T, name):
    """返回 (fg, bg, bd)。name 可为 danger/warn/ok/ai/term/park/primary/neutral。"""
    if name == "primary":
        return T["primary"], T["primary_soft"], T["primary_bd"]
    if name == "neutral":
        return T["ink2"], T["sunken"], T["line"]
    return T[name], T[name + "_bg"], T[name + "_bd"]


# ── 度量 ────────────────────────────────────────────────────────────────────
def _w(ch, mono=False, serif=False):
    o = ord(ch)
    if 0x2190 <= o <= 0x2BFF or o >= 0x1F000:
        return 1.02 if o < 0x1F000 else 1.25
    if mono:
        return 0.62 if o < 0x2E80 else 1.0
    if o >= 0x2E80 or ch in "“”‘’—…·「」『』（）【】《》":
        if ch in "“”‘’":
            return 0.42 if serif else 0.5
        if ch == "—":
            return 0.9 if serif else 1.0
        return 1.0
    if ch == "%":
        return 0.86
    if ch == " ":
        return 0.30 if serif else 0.3
    if ch in "il.,:;|!'`Ijtf()[]":
        if ch in "()[]":
            return 0.33 if serif else 0.34
        return 0.285 if serif else 0.3
    if ch in "mwMW@":
        return 0.78 if serif else 0.82
    if ch.isupper():
        return 0.60 if serif else 0.63
    if ch.isdigit():
        return 0.54 if serif else 0.56
    return 0.495 if serif else 0.53


def tw(s, size, bold=False, mono=False, serif=False):
    k = 1.05 if bold else 1.0
    return sum(_w(c, mono, serif) for c in s) * size * k


_TOK = re.compile(r"[A-Za-z0-9'’\-\.,:;/\(\)“”]+| |.", re.S)
_KINSOKU = set("，。；：、！？）》」”’·")


def wrap(s, width, size, bold=False, mono=False, serif=False):
    lines, cur, cw = [], "", 0.0
    for t in _TOK.findall(s):
        w = tw(t, size, bold, mono, serif)
        if cur and cw + w > width and t != " ":
            if t in _KINSOKU:
                cur += t
                lines.append(cur.rstrip())
                cur, cw = "", 0.0
                continue
            lines.append(cur.rstrip())
            cur, cw = "", 0.0
            if t == " ":
                continue
        if not cur and t == " ":
            continue
        if not cur and t in _KINSOKU and lines:
            lines[-1] += t
            continue
        cur += t
        cw += w
    if cur.strip():
        lines.append(cur.rstrip())
    return lines or [""]


_VEC_ICONS = {
    "🔒": "lock", "⛓": "chain", "↻": "refresh", "⚑": "flag",
    "✦": "spark", "⇄": "swap", "←": "arrow_l", "＋": "plus", "⚙": "gear",
}


# ── 画布 ────────────────────────────────────────────────────────────────────
class S:
    def __init__(self, w, h, title, T=L, bg=None):
        self.w, self.h, self.title, self.T = w, h, title, T
        self.o = []
        self.bg = bg or "#E9EAE5"
        self.uid = 0

    # 基础元素
    def raw(self, s):
        self.o.append(s)

    def rect(self, x, y, w, h, fill="none", stroke=None, sw=1, r=0, dash=None, op=None, sh=None, extra=""):
        a = f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}"'
        if r:
            a += f' rx="{r:g}"'
        a += f' fill="{fill}"'
        if stroke:
            a += f' stroke="{stroke}" stroke-width="{sw:g}"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        if op is not None:
            a += f' opacity="{op:g}"'
        if sh:
            a += f' filter="url(#{sh})"'
        self.o.append(a + f" {extra}/>")

    def text(self, x, y, s, size=13, fill=None, weight=None, anchor=None, family=UI, italic=False,
             deco=None, ls=None, op=None):
        fill = fill or self.T["ink"]
        a = f'<text x="{x:g}" y="{y:g}" font-size="{size:g}" fill="{fill}" font-family="{family}"'
        if weight:
            a += f' font-weight="{weight}"'
        if anchor:
            a += f' text-anchor="{anchor}"'
        if italic:
            a += ' font-style="italic"'
        if deco:
            a += f' text-decoration="{deco}"'
        if ls:
            a += f' letter-spacing="{ls}"'
        if op is not None:
            a += f' opacity="{op:g}"'
        self.o.append(a + f' xml:space="preserve">{escape(s)}</text>')

    def line(self, x1, y1, x2, y2, stroke=None, sw=1, dash=None, marker=None, op=None):
        stroke = stroke or self.T["line"]
        a = f'<line x1="{x1:g}" y1="{y1:g}" x2="{x2:g}" y2="{y2:g}" stroke="{stroke}" stroke-width="{sw:g}"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        if marker:
            a += f' marker-end="url(#{marker})"'
        if op is not None:
            a += f' opacity="{op:g}"'
        self.o.append(a + "/>")

    def circle(self, cx, cy, r, fill="none", stroke=None, sw=1, extra=""):
        a = f'<circle cx="{cx:g}" cy="{cy:g}" r="{r:g}" fill="{fill}"'
        if stroke:
            a += f' stroke="{stroke}" stroke-width="{sw:g}"'
        self.o.append(a + f" {extra}/>")

    def path(self, d, stroke="none", sw=1, fill="none", dash=None, marker=None, cap="round", extra=""):
        a = f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{sw:g}" stroke-linecap="{cap}" stroke-linejoin="round"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        if marker:
            a += f' marker-end="url(#{marker})"'
        self.o.append(a + f" {extra}/>")

    def g_open(self, extra=""):
        self.o.append(f"<g {extra}>")

    def g_close(self):
        self.o.append("</g>")

    def clip_open(self, x, y, w, h, r=0):
        self.uid += 1
        cid = f"c{self.uid}"
        self.o.append(f'<clipPath id="{cid}"><rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="{r:g}"/></clipPath><g clip-path="url(#{cid})">')

    def clip_close(self):
        self.o.append("</g>")

    # ── 复合组件 ──
    def chip(self, x, y, label, tn="neutral", size=11.5, h=22, T=None, dot=False, icon=None, strong=False):
        T = T or self.T
        fg, bg, bd = tone(T, tn)
        pad = 9
        ic = (icon + " ") if icon else ""
        lw = tw(ic + label, size, strong)
        w = lw + pad * 2 + (12 if dot else 0)
        self.rect(x, y, w, h, fill=bg, stroke=bd, r=h / 2)
        tx = x + pad
        if dot:
            self.circle(x + pad + 3, y + h / 2, 3.2, fill=fg)
            tx += 12
        self.text(tx, y + h / 2 + size * 0.35, ic + label, size, fg, weight="600" if strong else None)
        return w

    def chips(self, x, y, items, gap=6, **kw):
        for it in items:
            if isinstance(it, str):
                it = (it, "neutral")
            x += self.chip(x, y, it[0], it[1], **{**kw, **(it[2] if len(it) > 2 else {})}) + gap
        return x

    def chips_right(self, right, y, items, gap=6, **kw):
        ws = []
        for it in items:
            lab = it[0]
            ws.append(tw((kw.get("icon") or "") + lab, kw.get("size", 11.5)) + 18 + (12 if (len(it) > 2 and it[2].get("dot")) else 0))
        x = right - sum(ws) - gap * (len(items) - 1)
        return self.chips(x, y, items, gap=gap, **kw)

    def button(self, x, y, label, kind="secondary", size=13, h=32, pad=14, icon=None, T=None, w=None, kbd=None, anchor_right=False):
        T = T or self.T
        vicon = None
        if icon:
            if icon.startswith("vec:"):
                vicon = icon[4:]
            elif icon in _VEC_ICONS:
                vicon = _VEC_ICONS[icon]
        ic = "" if vicon else ((icon + " ") if icon else "")
        iw = (size + 6) if vicon else 0
        lw = iw + tw(ic + label, size, kind == "primary")
        kw = (tw(kbd, size - 2, mono=True) + 14) if kbd else 0
        bw = w or (lw + pad * 2 + kw)
        if anchor_right:
            x = x - bw
        if kind == "primary":
            fill, bd, fg = T["primary"], T["primary"], "#FFFFFF" if T is L else "#10131D"
        elif kind == "secondary":
            fill, bd, fg = T["surface"], T["line2"], T["ink"]
        elif kind == "ghost":
            fill, bd, fg = "none", "none", T["ink2"]
        elif kind == "danger":
            fill, bd, fg = T["surface"], T["danger_bd"], T["danger"]
        elif kind == "ai":
            fill, bd, fg = T["ai_bg"], T["ai_bd"], T["ai"]
        elif kind == "ok":
            fill, bd, fg = T["ok"], T["ok"], "#FFFFFF"
        elif kind == "disabled":
            fill, bd, fg = T["sunken"], T["line"], T["ink3"]
        else:
            fill, bd, fg = T["surface"], T["line2"], T["ink"]
        self.rect(x, y, bw, h, fill=fill, stroke=None if bd == "none" else bd, r=7)
        tx = x + pad
        if vicon:
            self.icon(vicon, tx + size * 0.45, y + h / 2, fg, sz=size + 1, sw=1.7)
            tx += iw
        self.text(tx, y + h / 2 + size * 0.36, ic + label, size, fg, weight="600" if kind in ("primary", "ok") else "500")
        if kbd:
            kx = x + bw - pad - tw(kbd, size - 2, mono=True) - 4
            kfg = "#DDE2FF" if kind == "primary" else T["ink3"]
            self.text(kx + 4, y + h / 2 + (size - 2) * 0.36, kbd, size - 2, kfg, family=MONO)
        return bw

    def kbd(self, x, y, label, size=11, T=None):
        T = T or self.T
        w = max(tw(label, size, mono=True) + 12, 22)
        self.rect(x, y, w, 20, fill=T["surface"], stroke=T["line2"], r=5)
        self.rect(x, y + 17, w, 3, fill=T["line"], r=1.5, op=0.9)
        self.text(x + w / 2, y + 14, label, size, T["ink2"], anchor="middle", family=MONO)
        return w

    def badge_n(self, cx, cy, n, r=11, fill=None):
        fill = fill or "#1E2330"
        self.circle(cx, cy, r, fill=fill, stroke="#FFFFFF", sw=2)
        self.text(cx, cy + 4.2, str(n), 12, "#FFFFFF", weight="700", anchor="middle")

    def progress(self, x, y, w, frac, h=6, color=None, track=None, r=None):
        color = color or self.T["primary"]
        track = track or self.T["line"]
        r = h / 2 if r is None else r
        self.rect(x, y, w, h, fill=track, r=r)
        if frac > 0:
            self.rect(x, y, max(h, w * min(frac, 1)), h, fill=color, r=r)

    def seg_progress(self, x, y, w, parts, h=8):
        """parts: [(frac, color)]，叠加条。"""
        self.rect(x, y, w, h, fill=self.T["line"], r=h / 2)
        self.clip_open(x, y, w, h, h / 2)
        cx = x
        for f, c in parts:
            self.rect(cx, y, w * f, h, fill=c)
            cx += w * f
        self.clip_close()

    def avatar(self, cx, cy, ch, r=14, fill=None, fg="#FFFFFF"):
        self.circle(cx, cy, r, fill=fill or self.T["primary"])
        self.text(cx, cy + r * 0.36, ch, r * 0.95, fg, weight="600", anchor="middle")

    # 图标（线性，16px 网格，中心 cx,cy）
    def icon(self, name, cx, cy, color, sz=18, sw=1.7):
        k = sz / 18
        x, y = cx - 9 * k, cy - 9 * k

        def P(d):
            self.path(d, stroke=color, sw=sw)

        def pt(a, b):
            return f"{x + a * k:g} {y + b * k:g}"

        def hx(a):
            return f"{x + a * k:g}"

        def vy(b):
            return f"{y + b * k:g}"
        if name == "home":
            P(f"M{pt(2.5,8.5)} L{pt(9,3)} L{pt(15.5,8.5)} M{pt(4,7.5)} V{vy(15)} H{hx(14)} V{vy(7.5)}")
        elif name == "grid":
            for a, b in [(3, 3), (10.5, 3), (3, 10.5), (10.5, 10.5)]:
                self.rect(x + a * k, y + b * k, 4.5 * k, 4.5 * k, stroke=color, sw=sw, r=1.2)
        elif name == "columns":
            self.rect(x + 2 * k, y + 3 * k, 6 * k, 12 * k, stroke=color, sw=sw, r=1.5)
            self.rect(x + 10 * k, y + 3 * k, 6 * k, 12 * k, stroke=color, sw=sw, r=1.5)
        elif name == "shield":
            P(f"M{pt(9,2)} L{pt(15,4.5)} V{vy(9)} C{pt(15,12.5)} {pt(12,15)} {pt(9,16.3)} C{pt(6,15)} {pt(3,12.5)} {pt(3,9)} V{vy(4.5)} Z M{pt(6.2,9.2)} L{pt(8.2,11.2)} L{pt(12,7.2)}")
        elif name == "pulse":
            P(f"M{pt(2,9)} H{hx(5.5)} L{pt(7.5,4)} L{pt(10.5,14)} L{pt(12.5,9)} H{hx(16)}")
        elif name == "search":
            self.circle(x + 8 * k, y + 8 * k, 4.8 * k, stroke=color, sw=sw)
            P(f"M{pt(11.6,11.6)} L{pt(15.5,15.5)}")
        elif name == "check":
            P(f"M{pt(3.5,9.5)} L{pt(7.5,13.5)} L{pt(14.5,5)}")
        elif name == "x":
            P(f"M{pt(4,4)} L{pt(14,14)} M{pt(14,4)} L{pt(4,14)}")
        elif name == "lock":
            self.rect(x + 3.5 * k, y + 8 * k, 11 * k, 7.5 * k, stroke=color, sw=sw, r=2)
            P(f"M{pt(6,8)} V{vy(6)} C{pt(6,3)} {pt(12,3)} {pt(12,6)} V{vy(8)}")
        elif name == "warn":
            P(f"M{pt(9,2.8)} L{pt(16,15)} H{hx(2)} Z M{pt(9,7.5)} V{vy(10.8)} M{pt(9,12.8)} V{vy(13)}")
        elif name == "chev":
            P(f"M{pt(6,3.5)} L{pt(11.5,9)} L{pt(6,14.5)}")
        elif name == "chevd":
            P(f"M{pt(3.5,6.5)} L{pt(9,12)} L{pt(14.5,6.5)}")
        elif name == "arrow":
            P(f"M{pt(3,9)} H{hx(15)} M{pt(10,4)} L{pt(15,9)} L{pt(10,14)}")
        elif name == "plus":
            P(f"M{pt(9,3.5)} V{vy(14.5)} M{pt(3.5,9)} H{hx(14.5)}")
        elif name == "spark":
            P(f"M{pt(9,2)} L{pt(10.6,7.4)} L{pt(16,9)} L{pt(10.6,10.6)} L{pt(9,16)} L{pt(7.4,10.6)} L{pt(2,9)} L{pt(7.4,7.4)} Z")
        elif name == "flag":
            P(f"M{pt(4,16)} V{vy(2.5)} M{pt(4,3.5)} H{hx(14)} L{pt(11.5,6.5)} L{pt(14,9.5)} H{hx(4)}")
        elif name == "pause":
            P(f"M{pt(6.5,4)} V{vy(14)} M{pt(11.5,4)} V{vy(14)}")
        elif name == "doc":
            P(f"M{pt(4.5,2.5)} H{hx(11)} L{pt(14.5,6)} V{vy(15.5)} H{hx(4.5)} Z M{pt(11,2.5)} V{vy(6)} H{hx(14.5)}")
        elif name == "focus":
            P(f"M{pt(3,6)} V{vy(3)} H{hx(6)} M{pt(12,3)} H{hx(15)} V{vy(6)} M{pt(15,12)} V{vy(15)} H{hx(12)} M{pt(6,15)} H{hx(3)} V{vy(12)}")
        elif name == "download":
            P(f"M{pt(9,2.5)} V{vy(11)} M{pt(5.5,7.8)} L{pt(9,11.3)} L{pt(12.5,7.8)} M{pt(3,14.5)} H{hx(15)}")
        elif name == "clock":
            self.circle(x + 9 * k, y + 9 * k, 6.5 * k, stroke=color, sw=sw)
            P(f"M{pt(9,5.5)} V{vy(9)} L{pt(11.5,10.5)}")
        elif name == "dot":
            self.circle(cx, cy, 3.5 * k, fill=color)
        elif name == "ring":
            self.circle(cx, cy, 5 * k, stroke=color, sw=sw)
        elif name == "half":
            self.circle(cx, cy, 5 * k, stroke=color, sw=sw)
            self.path(f"M{pt(9,4)} A{5*k:g} {5*k:g} 0 0 1 {pt(9,14)} Z", fill=color, stroke="none")
        elif name == "bolt":
            P(f"M{pt(10,2)} L{pt(4.5,10)} H{hx(9)} L{pt(8,16)} L{pt(13.5,8)} H{hx(9)} Z")
        elif name == "swap":
            P(f"M{pt(3,6)} H{hx(14)} M{pt(11,3)} L{pt(14,6)} L{pt(11,9)} M{pt(15,12)} H{hx(4)} M{pt(7,9)} L{pt(4,12)} L{pt(7,15)}")
        elif name == "book":
            P(f"M{pt(3,3.5)} H{hx(8)} Q{pt(9,3.5)} {pt(9,4.5)} V{vy(15)} Q{pt(9,14)} {pt(8,14)} H{hx(3)} Z M{pt(15,3.5)} H{hx(10)} Q{pt(9,3.5)} {pt(9,4.5)} V{vy(15)} Q{pt(9,14)} {pt(10,14)} H{hx(15)} Z")
        elif name == "user":
            self.circle(x + 9 * k, y + 6 * k, 3 * k, stroke=color, sw=sw)
            P(f"M{pt(3,15.5)} C{pt(3,11.5)} {pt(15,11.5)} {pt(15,15.5)}")
        elif name == "globe":
            self.circle(x + 9 * k, y + 9 * k, 6.5 * k, stroke=color, sw=sw)
            P(f"M{pt(2.5,9)} H{hx(15.5)} M{pt(9,2.5)} C{pt(5.5,6)} {pt(5.5,12)} {pt(9,15.5)} C{pt(12.5,12)} {pt(12.5,6)} {pt(9,2.5)}")
        elif name == "chain":
            P(f"M{pt(7.5,10.5)} L{pt(10.5,7.5)} M{pt(8,5.5)} L{pt(9.5,4)} A{2.4*k:g} {2.4*k:g} 0 0 1 {pt(13,7.5)} L{pt(11.5,9)} M{pt(10,12.5)} L{pt(8.5,14)} A{2.4*k:g} {2.4*k:g} 0 0 1 {pt(5,10.5)} L{pt(6.5,9)}")
        elif name == "refresh":
            P(f"M{pt(14.5,7.5)} A{5.8*k:g} {5.8*k:g} 0 1 0 {pt(14.2,11.8)} M{pt(14.8,4)} V{vy(7.8)} H{hx(11)}")
        elif name == "arrow_l":
            P(f"M{pt(15,9)} H{hx(3)} M{pt(8,4)} L{pt(3,9)} L{pt(8,14)}")
        elif name == "gear":
            self.circle(x + 9 * k, y + 9 * k, 3.2 * k, stroke=color, sw=sw)
            P(f"M{pt(9,2.2)} V{vy(4.2)} M{pt(9,13.8)} V{vy(15.8)} M{pt(2.2,9)} H{hx(4.2)} M{pt(13.8,9)} H{hx(15.8)} M{pt(4.2,4.2)} L{pt(5.6,5.6)} M{pt(12.4,12.4)} L{pt(13.8,13.8)} M{pt(13.8,4.2)} L{pt(12.4,5.6)} M{pt(5.6,12.4)} L{pt(4.2,13.8)}")
        else:
            self.circle(cx, cy, 3, fill=color)

    # ── 富文本（带高亮的段落） ──
    def rich(self, x, y, runs, width, size, lh, family=UI, fill=None):
        """runs: [(text, style)]；style: bg, fg, wavy, ul, dot, bold。
        y 为第一行基线。返回总高度。"""
        fill = fill or self.T["ink"]
        is_serif = family == SERIF
        toks = []
        for t, st in runs:
            for p in _TOK.findall(t):
                toks.append((p, st or {}))
        lines, cur, cw = [], [], 0.0
        for p, st in toks:
            w = tw(p, size, st.get("bold", False), serif=is_serif)
            if cur and cw + w > width and p != " ":
                lines.append(cur)
                cur, cw = [], 0.0
            if not cur and p == " ":
                continue
            cur.append((p, st, w))
            cw += w
        if cur:
            lines.append(cur)
        for li, ln in enumerate(lines):
            by = y + li * lh
            # 合并同样式相邻 token
            segs = []
            for p, st, w in ln:
                if segs and segs[-1][1] is st:
                    segs[-1][0] += p
                    segs[-1][2] += w
                else:
                    segs.append([p, st, w])
            cx = x
            for p, st, w in segs:
                txt = p.rstrip() if p.endswith(" ") and p is segs[-1][0] else p
                vis_w = tw(txt.rstrip(), size, st.get("bold", False), serif=is_serif)
                if st.get("bg") and vis_w > 0:
                    bg_w = w if (p is not segs[-1][0] and st.get("bg")) else vis_w
                    self.rect(cx - 1, by - size * 0.9, bg_w + 2, size * 1.32, fill=st["bg"], r=3)
                fg = st.get("fg", fill)
                self.text(cx, by, txt, size, fg,
                          weight="600" if st.get("bold") else None, family=family)
                if st.get("ul") and vis_w > 0:
                    self.line(cx, by + 3.5, cx + vis_w, by + 3.5, stroke=st["ul"], sw=st.get("ulw", 1.8))
                if st.get("dot") and vis_w > 0:
                    self.line(cx, by + 3.5, cx + vis_w, by + 3.5, stroke=st["dot"], sw=1.4, dash="1.5 2.5")
                if st.get("wavy") and vis_w > 0:
                    d = f"M{cx:g} {by+4:g}"
                    xx = cx
                    up = True
                    while xx < cx + vis_w:
                        xx2 = min(xx + 3.5, cx + vis_w)
                        d += f" Q{(xx+xx2)/2:g} {by+4+(-1.8 if up else 1.8):g} {xx2:g} {by+4:g}"
                        xx, up = xx2, not up
                    self.path(d, stroke=st["wavy"], sw=1.2)
                cx += w
        return len(lines) * lh

    # 输出
    def save(self, path):
        T = self.T
        head = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}">\n'
            f"<title>{escape(self.title)}</title>\n"
            "<defs>"
            '<filter id="sh" x="-5%" y="-5%" width="110%" height="115%"><feDropShadow dx="0" dy="1" stdDeviation="1.6" flood-color="#1E2330" flood-opacity="0.08"/></filter>'
            '<filter id="sh2" x="-10%" y="-10%" width="120%" height="130%"><feDropShadow dx="0" dy="8" stdDeviation="10" flood-color="#1E2330" flood-opacity="0.16"/></filter>'
            '<filter id="sh3" x="-4%" y="-4%" width="108%" height="110%"><feDropShadow dx="0" dy="14" stdDeviation="18" flood-color="#1E2330" flood-opacity="0.18"/></filter>'
            '<marker id="arw" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M1 1 L9 5 L1 9 Z" fill="#4B5366"/></marker>'
            '<marker id="arwp" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M1 1 L9 5 L1 9 Z" fill="#3647A6"/></marker>'
            "</defs>\n"
            f'<rect width="{self.w}" height="{self.h}" fill="{self.bg}"/>\n'
        )
        Path(path).write_text(head + "\n".join(self.o) + "\n</svg>\n", encoding="utf-8")


# ── 对比度 ──────────────────────────────────────────────────────────────────
def _lin(c):
    c /= 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def lum(hexs):
    h = hexs.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast(a, b):
    la, lb = lum(a), lum(b)
    if la < lb:
        la, lb = lb, la
    return (la + 0.05) / (lb + 0.05)

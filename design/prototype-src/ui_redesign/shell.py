"""应用外壳：左侧导航轨 + 顶部上下文栏 + 底部真相条，以及设计稿通用页眉/说明区。"""
from svglib import S, L, UI, SERIF, MONO, tw, wrap

W = 1760          # 画布宽
WX, WW = 40, 1680  # 应用窗口 x / 宽
RAIL = 72
TOP = 56
STATUS = 30

NAV = [("grid", "计划", "plan"), ("columns", "工作区", "work"), ("shield", "发布", "release"), ("pulse", "观测", "observe")]


def page_header(s, code, title, sub):
    T = s.T
    s.rect(40, 34, 46, 26, fill=T["primary"], r=13)
    s.text(63, 52, code, 13, "#FFFFFF", weight="700", anchor="middle", family=MONO)
    s.text(100, 54, title, 26, T["ink"], weight="700")
    s.text(40, 86, sub, 13.5, T["ink2"])


def window(s, y, h, active, crumbs, stage=None, chips=None, status=None, T=None, x=WX, w=WW, search=True):
    """绘制应用窗口。返回内容区 (cx, cy, cw, ch)。stage=(current_idx, [labels])。"""
    T = T or s.T
    s.rect(x, y, w, h, fill=T["canvas"], stroke=T["line2"], r=14, sh="sh3")
    s.clip_open(x, y, w, h, 14)
    # 导航轨
    s.rect(x, y, RAIL, h, fill=T["rail"])
    s.rect(x + 16, y + 14, 40, 40, fill=T["primary"] if T is L else "#8EA0FF", r=11)
    s.text(x + 36, y + 41, "译", 21, "#FFFFFF" if T is L else "#10131D", weight="700", anchor="middle", family=SERIF)
    ny = y + 78
    for ic, lab, key in NAV:
        on = key == active
        if on:
            s.rect(x + 8, ny - 8, RAIL - 16, 58, fill=T["rail_on"], r=10)
            s.rect(x, ny + 6, 3, 28, fill="#8EA0FF", r=1.5)
        s.icon(ic, x + RAIL / 2, ny + 12, "#FFFFFF" if on else T["rail_ink"], sz=22, sw=1.8)
        s.text(x + RAIL / 2, ny + 40, lab, 11.5, "#FFFFFF" if on else T["rail_ink"], anchor="middle", weight="600" if on else None)
        ny += 68
    s.icon("globe", x + RAIL / 2, y + h - 78, T["rail_ink"], sz=20)
    s.text(x + RAIL / 2, y + h - 52, "中/EN", 10.5, T["rail_ink"], anchor="middle")
    s.avatar(x + RAIL / 2, y + h - 24, "林", r=13, fill="#4B5A9E")
    # 顶栏
    bx = x + RAIL
    s.rect(bx, y, w - RAIL, TOP, fill=T["surface"])
    s.line(bx, y + TOP, x + w, y + TOP, T["line"])
    cx = bx + 20
    for i, c in enumerate(crumbs):
        last = i == len(crumbs) - 1
        sz = 14 if last else 13
        s.text(cx, y + 34, c, sz, T["ink"] if last else T["ink2"], weight="700" if last else None)
        cx += tw(c, sz, last) + 8
        if not last:
            s.icon("chev", cx + 3, y + 29, T["ink3"], sz=11, sw=1.5)
            cx += 16
    # 阶段步进器
    rx = x + w - 16
    if chips:
        for lab, tn, *rest in reversed(chips):
            opt = rest[0] if rest else {}
            cw = tw(lab, 11.5) + 18 + (12 if opt.get("dot") else 0)
            rx -= cw
            s.chip(rx, y + 17, lab, tn, T=T, **opt)
            rx -= 8
    if search:
        sw_ = 214
        rx -= sw_
        s.rect(rx, y + 12, sw_, 32, fill=T["sunken"], stroke=T["line"], r=8)
        s.icon("search", rx + 18, y + 28, T["ink3"], sz=16)
        s.text(rx + 34, y + 33, "搜索 / 跳转 / 命令", 12.5, T["ink3"])
        s.kbd(rx + sw_ - 46, y + 18, "⌘K", T=T)
        rx -= 14
    if stage:
        idx, labs = stage
        widths = [tw(f"{i+1}  {l}", 12.5, True) + 30 for i, l in enumerate(labs)]
        total = sum(widths) + 22 * (len(labs) - 1)
        sx = rx - total
        for i, l in enumerate(labs):
            st = "done" if i < idx else ("cur" if i == idx else "todo")
            ww = widths[i]
            if st == "done":
                fg, bg, bd = T["ok"], T["ok_bg"], T["ok_bd"]
            elif st == "cur":
                fg, bg, bd = "#FFFFFF" if T is L else "#10131D", T["primary"], T["primary"]
            else:
                fg, bg, bd = T["ink3"], T["surface"], T["line2"]
            s.rect(sx, y + 14, ww, 28, fill=bg, stroke=bd, r=14)
            lab = ("✓ " if st == "done" else f"{i+1}  ") + l
            s.text(sx + ww / 2, y + 33, lab, 12.5, fg, weight="600", anchor="middle")
            if i < len(labs) - 1:
                s.line(sx + ww + 4, y + 28, sx + ww + 18, y + 28, T["line2"], 1.5)
            sx += ww + 22
    # 真相条
    ch = h - TOP - (STATUS if status else 0)
    if status:
        sy = y + h - STATUS
        s.rect(bx, sy, w - RAIL, STATUS, fill=T["sunken"])
        s.line(bx, sy, x + w, sy, T["line"])
        px = bx + 16
        for it in status:
            if it == "|":
                s.line(px, sy + 8, px, sy + 22, T["line2"])
                px += 12
                continue
            lab, *o = it
            col = o[0] if o else T["ink2"]
            s.text(px, sy + 19.5, lab, 11.5, col, family=MONO if (len(o) > 1 and o[1] == "mono") else UI)
            px += tw(lab, 11.5) + 12
    s.clip_close()
    return bx, y + TOP, w - RAIL, ch


def notes(s, y, items, cols=3, x=WX, w=WW, title="设计说明"):
    """底部编号说明。items: [(n, 标题, 正文)]。返回结束 y。"""
    T = s.T
    s.text(x, y + 20, title, 17, T["ink"], weight="700")
    s.line(x, y + 32, x + w, y + 32, T["line2"])
    gap = 32
    cw = (w - gap * (cols - 1)) / cols
    ys = [y + 56] * cols
    for i, (n, t, body) in enumerate(items):
        c = i % cols
        px, py = x + c * (cw + gap), ys[c]
        s.badge_n(px + 11, py + 6, n, r=11)
        s.text(px + 30, py + 11, t, 14, T["ink"], weight="700")
        lines = wrap(body, cw - 30, 12.5)
        for j, ln in enumerate(lines):
            s.text(px + 30, py + 34 + j * 19, ln, 12.5, T["ink2"])
        ys[c] = py + 34 + len(lines) * 19 + 16
    return max(ys)

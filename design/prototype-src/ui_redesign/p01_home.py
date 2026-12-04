"""页面 01：审校计划首页"""
import math
from svglib import S, L, UI, SERIF, MONO, tw, wrap
from shell import window, notes, page_header, W, WX, WW


def ring(s, cx, cy, r, frac, color, track, sw=9):
    s.circle(cx, cy, r, stroke=track, sw=sw)
    c = 2 * math.pi * r
    s.circle(cx, cy, r, stroke=color, sw=sw,
             extra=f'stroke-dasharray="{c*frac:.1f} {c:.1f}" stroke-linecap="round" transform="rotate(-90 {cx:g} {cy:g})"')


def build(path):
    s = S(W, 1400, "新版 UI · 审校计划首页")
    T = s.T
    page_header(s, "01", "审校计划首页 · 一键续接 + 例外入口",
                "进来先看到「今天从哪继续、哪里卡住」；批次表用阶段与分段进度替代纯数字；系统状态与登记批次退到侧栏")
    wy, wh = 110, 872
    cx, cy, cw, ch = window(
        s, wy, wh, "plan", ["审校计划"],
        chips=[("草稿已保存", "ok", {"dot": True}), ("引擎 就绪 · V0.3.2", "neutral", {"dot": True})],
    )
    s.rect(cx, cy, cw, ch, fill=T["canvas"])
    lx, lw = cx + 28, 1088
    rx, rw = cx + 1140, cw - 1140 - 28

    s.text(lx, cy + 46, "我的审校计划", 24, weight="700")
    s.text(lx, cy + 68, "2026-12-02 周三 · 单人本机模式 · 今日目标 30 段", 12.5, T["ink3"])
    s.button(lx + lw, cy + 24, "登记批次", "secondary", h=34, size=12.5, icon="＋", anchor_right=True)

    # 继续卡
    hy = cy + 90
    hh = 200
    s.rect(lx, hy, lw, hh, fill=T["surface"], stroke=T["line"], r=16, sh="sh")
    s.rect(lx, hy + 18, 5, hh - 36, fill=T["primary"], r=2.5)
    s.text(lx + 32, hy + 36, "继续上次位置", 11.5, T["ink3"], weight="700", ls="1.5")
    s.text(lx + 32, hy + 76, "快乐之源", 30, T["ink"], weight="700", family=SERIF)
    s.text(lx + 32, hy + 102, "卷一 · 人生苦旅 · §3 · U03-P0003 · 昨天 19:52 停留", 13.5, T["ink2"])
    s.chips(lx + 32, hy + 118, [("正式批次", "primary"), ("台账轨", "neutral"), ("门禁锁定", "warn", {"dot": True}), ("705 段 · 62 单元", "neutral"), ("批次体检 →", "term")])
    # 三个统计
    sx = lx + 32
    for n, lab, col in [("12", "未决意见", T["ai"]), ("0", "阻断段", T["ok"]), ("2/7", "本章已确认", T["primary"])]:
        s.text(sx, hy + 170, n, 22, col, weight="700")
        s.text(sx + tw(n, 22, True) + 8, hy + 170, lab, 12, T["ink3"])
        sx += tw(n, 22, True) + tw(lab, 12) + 44
    # 今日环
    rcx, rcy = lx + 700, hy + 84
    ring(s, rcx, rcy, 44, 12 / 30, T["primary"], T["line"], sw=10)
    s.text(rcx, rcy + 8, "40%", 20, T["ink"], weight="700", anchor="middle")
    s.text(rcx + 64, rcy - 12, "今日进度", 12, T["ink3"])
    s.text(rcx + 64, rcy + 12, "12 / 30 段", 20, T["ink"], weight="700")
    s.text(rcx + 64, rcy + 34, "约 2h 10m 可完成", 11.5, T["ink3"])
    s.button(lx + lw - 28, hy + hh - 76, "继续审校 §3", "primary", h=42, size=14, w=230, kbd="⏎", anchor_right=True)
    s.text(lx + lw - 28 - 115, hy + hh - 13, "一键回到上次停留的章与段", 11, T["ink3"], anchor="middle")

    # 待你处理
    ay = hy + hh + 32
    s.text(lx, ay + 6, "待你处理", 15, weight="700")
    s.text(lx + 76, ay + 6, "例外优先 · 点击直达对应筛选", 12, T["ink3"])
    cw4 = (lw - 3 * 16) / 4
    cards = [("danger", "lock", "5", "阻断段", "分布在 3 个单元"), ("warn", "clock", "3", "待重看", "文本变动后需复核"),
             ("ai", "swap", "4", "外部校对提案", "来自 Word 导入"), ("warn", "shield", "1", "签收已失效", "快乐之源 · 序言与卷一")]
    for i, (tn, ic, n, lab, sub) in enumerate(cards):
        x0 = lx + i * (cw4 + 16)
        fg, bg, bd = T[tn], T[tn + "_bg"], T[tn + "_bd"]
        s.rect(x0, ay + 22, cw4, 100, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
        s.circle(x0 + 34, ay + 56, 19, fill=bg, stroke=bd)
        s.icon(ic, x0 + 34, ay + 56, fg, sz=18)
        s.text(x0 + 66, ay + 62, n, 30, fg, weight="700")
        s.text(x0 + 66 + tw(n, 30, True) + 8, ay + 62, lab, 14, T["ink"], weight="600")
        s.text(x0 + 20, ay + 98, sub, 12, T["ink3"])
        s.text(x0 + cw4 - 20, ay + 98, "去处理 →", 12, T["primary"], weight="600", anchor="end")
        s.rect(x0, ay + 22 + 100 - 3, cw4, 3, fill=fg, op=0.0)

    # 批次表
    by = ay + 146
    s.text(lx, by + 16, "批次", 15, weight="700")
    tx = lx + 56
    for lab, n, on in [("正式", 3, True), ("测试", 1, False), ("归档", 4, False)]:
        w_ = tw(lab, 13, on) + 40
        if on:
            s.rect(tx, by, w_, 30, fill=T["primary_soft"], r=15)
        s.text(tx + 14, by + 20, lab, 13, T["primary"] if on else T["ink2"], weight="700" if on else None)
        s.text(tx + 14 + tw(lab, 13, on) + 6, by + 20, str(n), 11.5, T["primary"] if on else T["ink3"], family=MONO)
        tx += w_ + 4
    s.text(lx + lw, by + 20, "按最近停留排序 ▾", 12, T["ink3"], anchor="end")
    ty = by + 42
    s.rect(lx, ty, lw, 36 + 64 * 4 + 6, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
    s.rect(lx + 1, ty + 1, lw - 2, 36, fill=T["sunken"], r=13)
    cols = [("书目 / 批次", lx + 24), ("阶段", lx + 380), ("复核进度", lx + 560), ("意见", lx + 800), ("状态", lx + 870)]
    for lab, x in cols:
        s.text(x, ty + 23, lab, 11.5, T["ink3"], weight="700")
    rows = [
        ("快乐之源", "20261112-正式-序言与卷一", (1, 0), [(0.29, T["ok"]), (0.08, T["warn"]), (0.0, T["danger"])], "2/7 段", 12, ("审校中", "primary"), True),
        ("佛法生活", "20261113-佛法生活-正式", (2, 0), [(0.62, T["ok"]), (0.05, T["warn"]), (0.0, T["danger"])], "318/513", 4, ("待签收", "warn"), False),
        ("用好你的富缘", "20261112-用好你的富缘-正式审校", (0, 0), [(0.1, T["ok"]), (0.0, T["warn"]), (0.04, T["danger"])], "22/201", 21, ("审校中", "primary"), False),
        ("快乐之源", "20261120-全书测试（证据只读）", None, [], "—", 0, ("测试 · 只读", "park"), False),
    ]
    for i, (bk, bt, stg, parts, cnt, op, st, cur) in enumerate(rows):
        y0 = ty + 36 + i * 64
        if i:
            s.line(lx + 16, y0, lx + lw - 16, y0, T["line"])
        if cur:
            s.rect(lx + 1, y0 + 1, lw - 2, 62, fill=T["primary_soft"], op=0.45)
            s.rect(lx + 1, y0 + 12, 3, 40, fill=T["primary"], r=1.5)
        muted = stg is None
        s.text(lx + 24, y0 + 28, bk, 14.5, T["ink2"] if muted else T["ink"], weight="700", family=SERIF)
        s.text(lx + 24, y0 + 48, bt, 12, T["ink3"])
        if stg is not None:
            idx = stg[0]
            for k, lab in enumerate(["审校", "核定", "发布"]):
                px = lx + 384 + k * 52
                col = T["ok"] if k < idx else (T["primary"] if k == idx else T["line2"])
                if k < idx:
                    s.circle(px, y0 + 30, 7, fill=col)
                    s.icon("check", px, y0 + 30, "#FFFFFF", sz=9, sw=1.8)
                elif k == idx:
                    s.circle(px, y0 + 30, 7, fill="none", stroke=col, sw=2.2)
                    s.circle(px, y0 + 30, 2.6, fill=col)
                else:
                    s.circle(px, y0 + 30, 7, fill="none", stroke=col, sw=1.8)
                s.text(px, y0 + 52, lab, 10.5, T["ink3"], anchor="middle")
                if k < 2:
                    s.line(px + 9, y0 + 30, px + 43, y0 + 30, T["ok"] if k < idx else T["line2"], 1.6)
            s.seg_progress(lx + 560, y0 + 22, 200, parts, h=9)
            s.text(lx + 560, y0 + 50, cnt, 11.5, T["ink2"], family=MONO)
            s.text(lx + 560 + 200, y0 + 50, "确认 · 待复核 · 阻断", 10.5, T["ink3"], anchor="end")
        else:
            s.text(lx + 384, y0 + 36, "无阶段（测试批次不可落稿）", 12, T["ink3"])
            s.text(lx + 560, y0 + 36, "证据只读，不统计", 12, T["ink3"])
        s.text(lx + 800, y0 + 36, str(op) if op else "—", 14, T["ai"] if op else T["ink3"], weight="700")
        s.chip(lx + 870, y0 + 21, st[0], st[1], size=11.5, h=24, dot=not muted)
        s.button(lx + lw - 20, y0 + 16, "打开", "secondary" if not cur else "primary", h=32, size=12.5, w=74, anchor_right=True)

    # ── 右栏 ──
    y = cy + 24
    s.rect(rx, y, rw, 232, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
    s.text(rx + 20, y + 30, "系统状态", 14.5, weight="700")
    s.chip(rx + rw - 20 - 58, y + 14, "正常", "ok", dot=True)
    items = [("引擎网关", "就绪 · 流水线 V0.3.2", "ok"), ("契约检查", "5 / 5 通过", "ok"), ("正式批次门禁", "默认锁定 · 按需解锁", "warn"),
             ("审计哈希链", "1,284 条 · 完整", "ok"), ("数据范围", "仅本机 127.0.0.1", "park")]
    for i, (a, b, tn) in enumerate(items):
        yy = y + 62 + i * 33
        s.circle(rx + 26, yy - 4, 4.5, fill=T[tn])
        s.text(rx + 42, yy, a, 12.8, T["ink2"])
        s.text(rx + rw - 20, yy, b, 12.5, T["ink"], anchor="end", weight="600")
    y2 = y + 232 + 16
    s.rect(rx, y2, rw, 296, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
    s.text(rx + 20, y2 + 30, "最近动作", 14.5, weight="700")
    s.text(rx + rw - 20, y2 + 30, "全部审计 →", 12, T["primary"], anchor="end", weight="600")
    ev = [("19:52", "确认 §2", "人生苦旅 · 单段确认", "ok"), ("19:40", "采纳 AI 意见 ①", "§2 · 术语替换", "ai"),
          ("昨天", "导入外部校对 Word", "生成 4 条提案", "primary"), ("昨天", "门禁检查", "通过 18 · 警告 3 · 阻断 0", "warn"),
          ("周一", "核定落稿 · 序", "cert 3fa2c1…", "ok")]
    s.line(rx + 33, y2 + 58, rx + 33, y2 + 58 + 4 * 46, T["line2"], 1.5)
    for i, (t, a, b, tn) in enumerate(ev):
        yy = y2 + 62 + i * 46
        s.circle(rx + 33, yy, 6, fill=T["surface"], stroke=T[tn], sw=2.4)
        s.text(rx + 52, yy + 4, a, 13, T["ink"], weight="600")
        s.text(rx + 52, yy + 22, b, 11.5, T["ink3"])
        s.text(rx + rw - 20, yy + 4, t, 11.5, T["ink3"], anchor="end", family=MONO)
    y3 = y2 + 296 + 16
    s.rect(rx, y3, rw, 150, fill=T["surface"], stroke=T["line2"], r=14, dash="6 5")
    s.icon("plus", rx + rw / 2, y3 + 30, T["primary"], sz=22, sw=2)
    s.text(rx + rw / 2, y3 + 62, "登记批次", 14, T["ink"], weight="700", anchor="middle")
    s.text(rx + rw / 2, y3 + 82, "拖入或粘贴批次目录路径", 12, T["ink3"], anchor="middle")
    s.rect(rx + 20, y3 + 96, rw - 40 - 74, 32, fill=T["sunken"], stroke=T["line"], r=8)
    s.text(rx + 32, y3 + 117, "/path/to/批次目录", 12, T["ink3"], family=MONO)
    s.button(rx + rw - 20, y3 + 96, "登记", "primary", h=32, size=12.5, w=66, anchor_right=True)

    for n, x, yv in [(1, lx - 18, hy + 20), (2, lx - 18, ay + 2), (3, lx - 18, by + 15), (4, rx - 14, cy + 28), (5, rx - 14, y2 + 20), (6, rx - 14, y3 + 16)]:
        s.badge_n(x, yv, n)

    ny = notes(s, wy + wh + 40, [
        (1, "继续卡：回到上次位置只需一次点击", "保留旧版最受欢迎的「继续」，放大为首屏主角：书目 · 章段 · 上次停留时间，右侧今日目标环与「继续审校 §3」主按钮（Enter 即可）。"),
        (2, "待你处理：数字即入口", "把「阻断 / 待重看 / 外部提案 / 签收失效」四类例外提到首页，点击直达工作区对应筛选；没有例外时整行收起，不制造空洞待办。"),
        (3, "批次表：阶段 + 分段进度", "新增 审校 → 核定 → 发布 三点阶段条与「已确认 / 待复核 / 阻断」分段条（绿 / 琥珀 / 红），一眼看出每个批次卡在哪；测试与归档批次降饱和并标注只读。"),
        (4, "系统状态移到右栏", "引擎、契约、门禁、审计链、数据范围 5 项以「点 + 值」呈现；异常时整卡变琥珀并给出处置入口，平时保持安静。"),
        (5, "最近动作：可追溯的轻量时间线", "取最近 5 条审计事件，点击进入审计页对应行；让「我刚才做了什么」不依赖记忆。"),
        (6, "登记批次退到虚线投放区", "不再占用主流程一块输入框；拖入或粘贴路径即可，输入框保持折叠语义，提示「仅接受已配置输出容器内的批次目录」。"),
    ], cols=3)
    s.h = int(ny + 30)
    s.save(path)
    return s.h

"""页面 02：对照工作区（核心页）"""
from svglib import S, L, UI, SERIF, MONO, tw, wrap, GROUPS
from shell import window, notes, page_header, W, WX, WW

CN = [
    "①“苦”，是指身体和心灵感受的种种痛苦，这一切的苦，也就是佛法所说的六道轮回之苦。",
    "②轮回主要有三种根本大苦——苦苦、变苦、行苦，这是不变的真理。",
    "③苦苦，就是前苦未尽，后苦又来的痛苦，或说是“得到了”就会感受到的苦，例如生病、遇上天灾人祸等等。",
]
EN = [
    "①“Suffering” refers to all the various pains experienced by body and mind. All these sufferings are what the Dharma calls the suffering of samsara.",
]


def build(path):
    s = S(W, 1560, "新版 UI · 对照工作区")
    T = s.T
    page_header(s, "02", "对照工作区 · 三栏常驻 + 例外优先",
                "左目录与问题导航 · 中间左中右英按段成行（宽度占比 ≥ 60%）· 右侧意见栏常驻不遮挡正文 · 当前段自带就地操作条")
    wy, wh = 110, 996
    cx, cy, cw, ch = window(
        s, wy, wh, "work",
        ["快乐之源", "20261112-正式-序言与卷一", "人生苦旅"],
        stage=(0, ["审校", "核定落稿", "门禁发布"]),
        chips=[("草稿已保存 19:52", "ok", {"dot": True}), ("引擎 就绪", "neutral", {"dot": True})],
        status=[("台账 r2 · 705 段", T["ink2"]), "|", ("流水线 V0.3.2 · 契约 5/5 ✓", T["ok"]), "|",
                ("轨道：台账 · 候选 A", T["ink2"]), "|", ("生产门禁：默认锁定", T["warn"]), "|",
                ("审计链 ✓ 1,284 条", T["ok"]), "|", ("单人模式 · 127.0.0.1", T["ink3"]), "|",
                ("§3 · 3/7  ↑ ↓", T["ink"], "mono")],
    )
    bottom = cy + ch
    OUTW, INSW = 236, 364
    mx, mw = cx + OUTW, cw - OUTW - INSW  # mw = 1008px (60.0% 窗口宽，62.7% 内容宽)
    ix = cx + cw - INSW

    # ── 左：目录与问题导航 ──
    s.rect(cx, cy, OUTW, ch, fill=T["surface"])
    s.line(cx + OUTW, cy, cx + OUTW, bottom, T["line"])
    s.rect(cx + 10, cy + 12, OUTW - 20, 56, fill=T["sunken"], stroke=T["line"], r=10)
    s.text(cx + 22, cy + 34, "快乐之源", 14.5, weight="700", family=SERIF)
    s.chip(cx + OUTW - 76, cy + 18, "体检 →", "term", size=10.5, h=20)
    s.text(cx + 22, cy + 55, "台账 r2 · 62 单元 · 705 段", 11.5, T["ink3"])
    s.rect(cx + 10, cy + 78, OUTW - 20, 34, fill=T["surface"], stroke=T["line2"], r=8)
    s.icon("search", cx + 28, cy + 95, T["ink3"], sz=15)
    s.text(cx + 44, cy + 100, "检索本章 / 全批…", 12, T["ink3"])
    s.kbd(cx + OUTW - 40, cy + 85, "/", T=T)

    s.text(cx + 14, cy + 136, "问题导航", 11.5, T["ink3"], weight="700", ls="1.5")
    s.text(cx + OUTW - 14, cy + 136, "例外优先", 11, T["ink3"], anchor="end")
    nav = [("dot", "全部", 7, "primary", True), ("lock", "阻断", 1, "danger", False), ("flag", "红线", 1, "danger", False),
           ("bolt", "被拦补丁", 1, "ai", False), ("clock", "待重看", 1, "warn", False), ("ring", "未确认", 5, "ink2", False)]
    ny = cy + 148
    for ic, lab, n, tn, on in nav:
        col = T[tn] if tn in T else T["ink2"]
        if on:
            s.rect(cx + 8, ny, OUTW - 16, 32, fill=T["primary_soft"], r=8)
        s.icon(ic, cx + 26, ny + 16, col, sz=16)
        s.text(cx + 44, ny + 21, lab, 12.5, T["ink"] if on else T["ink2"], weight="700" if on else None)
        if n and tn in ("danger", "warn", "ai"):
            cw_ = tw(str(n), 11) + 18
            s.chip(cx + OUTW - 16 - cw_, ny + 5, str(n), tn, size=11, h=22)
        else:
            s.text(cx + OUTW - 20, ny + 21, str(n), 12, T["ink2"] if n else T["ink3"], anchor="end", weight="600" if n else None)
        ny += 34

    s.text(cx + 14, ny + 26, "目录", 11.5, T["ink3"], weight="700", ls="1.5")
    ty = ny + 38
    tree = [(0, "序", "✓", "9/9", "ok"), (0, "卷一 · 我们的困惑", "▾", "6/134", None),
            (1, "章扉页", "✓", "2/2", "ok"), (1, "卷首语", "✓", "2/2", "ok"), (1, "人生苦旅", "◐", "2/7", "primary"),
            (1, "苦从何来", "○", "0/10", None), (1, "狂心如醉象", "○", "0/12", None), (1, "秘密储藏室", "○", "0/9", None),
            (1, "可怕的心浪", "○", "0/17", None), (1, "自找苦吃", "○", "0/16", None),
            (0, "卷二 · 寻找快乐并不难", "▸", "0/183", None), (0, "卷三 · 快乐的真谛", "▸", "0/168", None)]
    for ind, lab, mark, cnt, tn in tree:
        on = lab == "人生苦旅"
        if on:
            s.rect(cx + 8, ty - 3, OUTW - 16, 30, fill=T["primary_soft"], r=7)
            s.rect(cx + 8, ty + 4, 3, 16, fill=T["primary"], r=1.5)
        mcol = T["ok"] if tn == "ok" else (T["primary"] if tn == "primary" else T["ink3"])
        s.text(cx + 18 + ind * 14, ty + 17, mark, 11.5, mcol)
        s.text(cx + 34 + ind * 14, ty + 17.5, lab, 12, T["ink"] if on or ind == 0 else T["ink2"], weight="700" if on else None)
        if cnt:
            s.text(cx + OUTW - 14, ty + 17.5, cnt, 11, T["primary"] if on else T["ink3"], anchor="end", family=MONO)
        ty += 29
    # 今日目标
    gy = bottom - 90
    s.rect(cx + 10, gy, OUTW - 20, 78, fill=T["sunken"], stroke=T["line"], r=10)
    s.text(cx + 22, gy + 24, "今日目标", 12, T["ink2"], weight="600")
    s.text(cx + OUTW - 22, gy + 24, "12 / 30 段", 12, T["ink"], weight="700", anchor="end")
    s.progress(cx + 22, gy + 36, OUTW - 44, 12 / 30, h=7)
    s.text(cx + 22, gy + 62, "按当前节奏约 2h 10m 完成", 11.5, T["ink3"])

    # ── 中：主舞台 ──
    s.rect(mx, cy, mw, ch, fill=T["canvas"])
    # 子工具栏
    s.rect(mx, cy, mw, 54, fill=T["surface"])
    s.line(mx, cy + 54, mx + mw, cy + 54, T["line"])
    s.text(mx + 18, cy + 33, "人生苦旅", 16, weight="700")
    px = mx + 18 + tw("人生苦旅", 16, True) + 10
    px = s.chips(px, cy + 16, [("候选 A ▾", "primary"), ("台账轨", "neutral"), ("门禁锁定", "warn", {"dot": True})])

    def seg(x, y, items, on, h=30, size=12):
        tot = sum(tw(i, size, True) + 20 for i in items)
        s.rect(x, y, tot + 6, h, fill=T["sunken"], stroke=T["line"], r=9)
        xx = x + 3
        for i, it in enumerate(items):
            w_ = tw(it, size, True) + 20
            if i == on:
                s.rect(xx, y + 3, w_, h - 6, fill=T["surface"], stroke=T["line2"], r=7, sh="sh")
            s.text(xx + w_ / 2, y + h / 2 + 4.2, it, size, T["ink"] if i == on else T["ink2"], anchor="middle", weight="600" if i == on else None)
            xx += w_
        return tot + 6

    sx = mx + mw - 16
    ex_w = s.button(sx, cy + 12, "往返·导出 ▾", "secondary", h=30, size=12, pad=11, icon="⇄", anchor_right=True)
    # 外部提案角标
    s.circle(sx - 4, cy + 13, 8.5, fill=T["ai"], stroke="#FFFFFF", sw=1.5)
    s.text(sx - 4, cy + 16.5, "4", 10, "#FFFFFF", weight="700", anchor="middle")
    sx_cur = sx - ex_w - 10
    w2_ = sum(tw(i, 12, True) + 20 for i in ["当前稿", "Step3", "差异"]) + 6
    seg(sx_cur - w2_, cy + 12, ["当前稿", "Step3", "差异"], 0)
    w1_ = sum(tw(i, 12, True) + 20 for i in ["对照", "通读", "专注"]) + 6
    seg(sx_cur - w2_ - 10 - w1_, cy + 12, ["对照", "通读", "专注"], 0)

    # 列头
    hy = cy + 54
    colw = mw / 2
    s.rect(mx, hy, mw, 34, fill=T["sunken"])
    s.line(mx, hy + 34, mx + mw, hy + 34, T["line"])
    s.line(mx + colw, hy, mx + colw, hy + 34, T["line"])
    s.text(mx + 18, hy + 22, "中文", 13, weight="700")
    s.text(mx + 54, hy + 22, "冻结源文 · 只读", 11.5, T["ink3"])
    s.icon("lock", mx + colw - 22, hy + 17, T["ink3"], sz=14)
    s.text(mx + colw + 18, hy + 22, "English", 13, weight="700")
    s.text(mx + colw + 74, hy + 22, "候选 A · 按句组编辑", 11.5, T["ink3"])
    s.text(mx + mw - 106, hy + 22, "7 段 · 全部", 11.5, T["ink3"], anchor="end")
    s.chip(mx + mw - 98, hy + 6, "区间确认 ▾", "neutral", size=11, h=22)

    ry = hy + 34

    def collapsed(y, sec, cn, en, tn="ok", note="已确认"):
        s.rect(mx, y, mw, 44, fill=T["surface"])
        s.line(mx, y + 44, mx + mw, y + 44, T["line"])
        s.rect(mx, y, 3, 44, fill=T[tn] if tn != "park" else T["park"], op=0.55)
        s.text(mx + 16, y + 27, sec, 11.5, T["ink3"], family=MONO)
        s.text(mx + 48, y + 27, cn, 13, T["ink2"])
        s.line(mx + colw, y, mx + colw, y + 44, T["line"])
        s.text(mx + colw + 18, y + 27, en, 14, T["ink2"], family=SERIF)
        s.chip(mx + mw - 122, y + 11, note, tn, size=11.5, icon="✓" if tn == "ok" else None)
        s.icon("chev", mx + mw - 20, y + 22, T["ink3"], sz=12)
        return y + 44

    ry = collapsed(ry, "§1", "人生苦旅〔标题〕", "Life’s Bitter Journey")
    ry = collapsed(ry, "§2", "佛陀，是证得万事万物及所有生命本质的觉悟者……", "The Buddha is an enlightened one who has…")

    # ── 当前段 §3 ──
    ay = ry + 10
    top = ay
    hh = 36
    fs, lh = 14.5, 25
    pad = 18
    cw_text = colw - pad * 2 - 12

    def runs_cn():
        return [(t, {"bg": GROUPS[i][0]}) for i, t in enumerate(CN)]

    tmp = S(10, 10, "t")
    h_cn = tmp.rich(0, 0, runs_cn(), cw_text, fs, lh, family=SERIF)
    st1, st2, st3 = {"bg": GROUPS[0][0]}, {"bg": GROUPS[1][0]}, {"bg": GROUPS[2][0]}
    red = {"bg": GROUPS[2][0], "wavy": T["danger"], "fg": T["ink"]}
    termst = {"bg": GROUPS[1][0], "dot": T["term"]}
    en_runs = [
        (EN[0], st1),
        (" ", None),
        ("②Samsara has three fundamental kinds of suffering—the suffering of pain, the suffering of change, and ", st2),
        ("all-pervasive suffering", termst),
        (". This is an unchanging truth.", st2),
        (" ", None),
        ("③The suffering of pain means that before one pain ends, another arrives, or ", st3),
        ("we might say", red),
        (" it’s the suffering we feel when we “gain something”—for example, falling ill or encountering natural disasters.", st3),
    ]
    h_en = tmp.rich(0, 0, en_runs, cw_text, fs, lh, family=SERIF)
    # 预留底部空间承接锁定原因气泡，绝不遮挡英文正文
    body_h = max(h_cn, h_en) + 80
    bar_h = 54
    card_h = hh + body_h + bar_h
    s.rect(mx + 10, top, mw - 20, card_h, fill=T["surface"], stroke=T["primary"], sw=1.6, r=12, sh="sh2")
    s.rect(mx + 10, top + 10, 4, card_h - 20, fill=T["primary"], r=2)
    # 头
    s.text(mx + 28, top + 23, "§3", 12, T["primary"], weight="700", family=MONO)
    s.text(mx + 58, top + 23, "U03-P0003 · 正文 · 3 句组 · 对齐已核验 ✓", 11.5, T["ink3"])
    s.chips_right(mx + mw - 24, top + 7, [("红线 1 · 未决", "danger"), ("一般意见 1", "ai"), ("术语 2", "term")])
    s.line(mx + 10, top + hh, mx + mw - 10, top + hh, T["line"])
    # 左右栏
    s.rect(mx + 11, top + hh, colw - 11, body_h, fill=T["src"])
    s.line(mx + colw, top + hh, mx + colw, top + hh + body_h, T["line"])
    s.rich(mx + pad + 8, top + hh + 24, runs_cn(), cw_text - 8, fs, lh, family=SERIF)
    s.rich(mx + colw + pad, top + hh + 24, en_runs, cw_text, fs, lh, family=SERIF)
    # 左栏底部句组映射轻提示
    s.text(mx + 26, top + hh + body_h - 18, "句组 3:3 联动着色 · 悬停任一句组两侧同步加深", 11.5, T["ink3"])

    # 操作条
    by = top + hh + body_h
    s.line(mx + 10, by, mx + mw - 10, by, T["line"])
    bx = mx + 22
    bx += s.button(bx, by + 11, "编辑英文", "secondary", h=32, size=12, pad=12, kbd="⏎") + 6
    bx += s.button(bx, by + 11, "句级表", "secondary", h=32, size=12, pad=11) + 6
    bx += s.button(bx, by + 11, "标记问题 ▾", "secondary", h=32, size=12, pad=11, icon="⚑") + 6
    bx += s.button(bx, by + 11, "等待答复", "ghost", h=32, size=12, pad=10) + 4
    bx += s.button(bx, by + 11, "对比 Step3", "ghost", h=32, size=12, pad=10) + 4
    conf_w = 158
    s.text(mx + mw - 24 - conf_w - 12, by + 31, "1 条红线未决", 12, T["danger"], weight="700", anchor="end")
    s.button(mx + mw - 24, by + 11, "确认本段", "disabled", h=32, size=12, pad=12, w=conf_w, icon="🔒", kbd="⌘⇧⏎", anchor_right=True)

    # 锁定气泡（位于英文末行下方留白区，尖端精准指向确认按钮，零遮挡正文）
    tipw, tiph = 278, 54
    tx0 = mx + mw - 24 - tipw
    ty0 = by - tiph - 4
    bcx = mx + mw - 24 - conf_w / 2
    s.rect(tx0, ty0, tipw, tiph, fill="#1E2330", r=10, sh="sh2")
    s.path(f"M{bcx-7:g} {ty0+tiph:g} L{bcx:g} {ty0+tiph+9:g} L{bcx+7:g} {ty0+tiph:g} Z", fill="#1E2330")
    s.text(tx0 + 14, ty0 + 22, "已锁定：还有 1 条红线意见未裁决", 12, "#FFFFFF", weight="600")
    s.text(tx0 + 14, ty0 + 41, "先在右侧裁决红线意见", 11.5, "#B9C2E6")
    s.text(tx0 + tipw - 14, ty0 + 41, "⌘J 直达", 11.5, "#8EA0FF", anchor="end", weight="600")
    anchors = {"active": (mx + 10, top), "bar": (mx + 22, by), "lock": (tx0 - 14, ty0 + 18)}

    # ── §4 漏译标记行 ──
    y4 = top + card_h + 12
    h4 = 172
    s.rect(mx + 10, y4, mw - 20, h4, fill=T["surface"], stroke=T["danger_bd"], r=12, sh="sh")
    s.rect(mx + 10, y4 + 10, 4, h4 - 20, fill=T["danger"], r=2)
    s.text(mx + 28, y4 + 23, "§4", 12, T["danger"], weight="700", family=MONO)
    s.text(mx + 58, y4 + 23, "U03-P0004 · 正文 · 4 句组", 11.5, T["ink3"])
    s.chips_right(mx + mw - 24, y4 + 7, [("人工标记 1", "danger"), ("英文含「」", "warn")])
    s.line(mx + 10, y4 + 36, mx + mw - 10, y4 + 36, T["line"])
    s.rect(mx + 11, y4 + 37, colw - 11, 80, fill=T["src"])
    s.rich(mx + 26, y4 + 61, [("①为什么释迦牟尼佛会放弃世间", {"bg": GROUPS[0][0]}),
                              ("至上的", {"bg": GROUPS[0][0], "ul": T["danger"]}),
                              ("权力与财富，去寻找解脱的道路呢？", {"bg": GROUPS[0][0]})], cw_text, 14.5, 24, family=SERIF)
    s.rich(mx + colw + pad, y4 + 61, [("①Why did Shakyamuni Buddha abandon worldly power and wealth to seek the path of liberation?", {"bg": GROUPS[0][0]})],
           cw_text, 14.5, 24, family=SERIF)
    s.line(mx + colw, y4 + 37, mx + colw, y4 + 117, T["line"])
    s.rect(mx + 22, y4 + 124, mw - 44, 38, fill=T["danger_bg"], stroke=T["danger_bd"], r=9)
    s.text(mx + 36, y4 + 148, "⚑ 漏译（人工标记）· 句组① · 中文「至上的」在英文中没有对应", 12, T["danger"], weight="600")
    bw = s.button(mx + mw - 34, y4 + 128, "手动改写", "secondary", h=30, size=12, pad=12, anchor_right=True)
    bw2 = s.button(mx + mw - 34 - bw - 8, y4 + 128, "AI 补译", "ai", h=30, size=12, pad=12, icon="✦", anchor_right=True)
    anchors["ai"] = (mx + mw - 34 - bw - 8 - bw2 - 8, y4 + 130)

    # §5 露头
    y5 = y4 + h4 + 12
    s.rect(mx + 10, y5, mw - 20, 72, fill=T["surface"], stroke=T["line"], r=12)
    s.text(mx + 28, y5 + 23, "§5", 12, T["ink3"], weight="700", family=MONO)
    s.text(mx + 58, y5 + 23, "U03-P0005 · 正文 · 3 句组 · 待处理", 11.5, T["ink3"])
    s.rect(mx, bottom - 34, mw, 34, fill=T["canvas"], op=0.93)
    s.text(mx + mw / 2, bottom - 12, "↓ 继续滚动：§5 – §7 · 共 7 段（虚拟列表按需挂载）", 11.5, T["ink3"], anchor="middle")

    # ── 右：常驻意见栏 ──
    s.rect(ix, cy, INSW, ch, fill=T["surface"])
    s.line(ix, cy, ix, bottom, T["line"])
    s.text(ix + 18, cy + 33, "§3", 14, T["primary"], weight="700", family=MONO)
    s.text(ix + 46, cy + 33, "U03-P0003", 12.5, T["ink2"], family=MONO)
    s.text(ix + INSW - 18, cy + 33, "收起 ⇥", 12, T["ink3"], anchor="end")
    tabs = [("意见", 2), ("术语", 2), ("批注", 0), ("候选", 3), ("版本", 0), ("原书", 0)]
    tx = ix + 18
    for i, (t, n) in enumerate(tabs):
        w_ = tw(t, 12.5, i == 0)
        s.text(tx, cy + 70, t, 12.5, T["primary"] if i == 0 else T["ink2"], weight="700" if i == 0 else None)
        if n:
            col_b = T["danger"] if i == 0 else (T["term"] if i == 1 else T["primary"])
            s.circle(tx + w_ + 11, cy + 65.5, 8, fill=col_b)
            s.text(tx + w_ + 11, cy + 69.5, str(n), 10.5, "#FFFFFF", anchor="middle", weight="700")
            w_ += 21
        if i == 0:
            s.rect(tx - 2, cy + 80, w_ + 4, 3, fill=T["primary"], r=1.5)
        tx += w_ + 15
    s.line(ix, cy + 83, ix + INSW, cy + 83, T["line"])

    # 红线意见卡（强制逐条裁决）
    oy = cy + 96
    oh = 382
    s.rect(ix + 12, oy, INSW - 24, oh, fill=T["surface"], stroke=T["danger_bd"], r=12, sh="sh")
    s.rect(ix + 12, oy + 12, 4, oh - 24, fill=T["danger"], r=2)
    s.text(ix + 26, oy + 28, "① 1.1.3 法义逻辑链", 13.5, weight="700")
    s.chip(ix + INSW - 12 - 12 - 74, oy + 11, "红线 · 未决", "danger", size=11, h=22, strong=True)
    s.text(ix + 26, oy + 50, "句组 ③ · S5 · 问题片段", 11.5, T["ink3"])
    s.chip(ix + 26 + tw("句组 ③ · S5 · 问题片段 ", 11.5), oy + 35, "we might say", "danger", size=11, h=20)
    ln = wrap("原文无第一人称「我们」说话主体，此处为「或说是」的客观阐释，改为“we might say”改变法义主语；建议改为“or in other words”。", INSW - 52, 12)
    for i, t in enumerate(ln):
        s.text(ix + 26, oy + 75 + i * 18.5, t, 12, T["ink2"])
    cy2 = oy + 75 + len(ln) * 18.5 + 8
    s.rect(ix + 24, cy2, INSW - 48, 50, fill=T["warn_bg"], stroke=T["warn_bd"], r=8)
    s.icon("warn", ix + 39, cy2 + 17, T["warn"], sz=14)
    s.text(ix + 53, cy2 + 21, "一致性检查", 12, T["warn"], weight="700")
    s.text(ix + 36, cy2 + 40, "意见建议改写，但当前修订句仍保留“we might say”", 11.5, T["warn"])
    dy = cy2 + 62
    for lab, txt, col in [("Step3", "…another arrives, or we might say it’s the…", T["ink3"]),
                          ("当前稿", "…another arrives, or we might say it’s the…", T["ink3"]),
                          ("建议稿", "…or in other words, it is the suffering…", T["ok"])]:
        s.text(ix + 26, dy + 13, lab, 11, T["ink3"], weight="600")
        s.text(ix + 76, dy + 13, txt, 11.5, col, family=SERIF)
        dy += 23
    by2 = dy + 8
    w1 = s.button(ix + 24, by2, "同意采纳", "primary", h=32, size=12, pad=12, kbd="A")
    w2 = s.button(ix + 24 + w1 + 8, by2, "不同意…", "secondary", h=32, size=12, pad=12, kbd="R")
    s.text(ix + 26, by2 + 48, "红线须显式同意或填理由驳回 · 编辑态自动停用单键", 11, T["ink3"])

    # 一般意见折叠行（例外填写制）
    gy2 = oy + oh + 10
    s.rect(ix + 12, gy2, INSW - 24, 44, fill=T["sunken"], stroke=T["ai_bd"], r=10)
    s.rect(ix + 12, gy2 + 8, 3, 28, fill=T["ai"], r=1.5)
    s.text(ix + 24, gy2 + 19, "② 2.1.1 句式顺畅度", 12, T["ink"], weight="600")
    s.chip(ix + 150, gy2 + 6, "一般 · 例外制", "ai", size=10.5, h=19)
    s.text(ix + 24, gy2 + 36, "不锁确认；无异议随段确认自动记为已阅", 11, T["ink3"])
    s.icon("chev", ix + INSW - 26, gy2 + 22, T["ink3"], sz=12)

    # 术语卡
    ty2 = gy2 + 54
    s.rect(ix + 12, ty2, INSW - 24, 186, fill=T["surface"], stroke=T["line"], r=12)
    s.text(ix + 26, ty2 + 25, "术语雷达 · 本段 4 项", 13, weight="700")
    s.chip(ix + INSW - 12 - 12 - 66, ty2 + 9, "2 待核对", "term", size=11, h=22)
    items = [("warn", "行苦 → 术语表 #231", "suffering of conditioning", "替换为规范译法"),
             ("ok", "苦苦 → suffering of pain", "", ""), ("ok", "变苦 → suffering of change", "", ""),
             ("ok", "轮回 → samsara", "", "")]
    yy = ty2 + 42
    for st, a, b, c in items:
        s.icon("warn" if st == "warn" else "check", ix + 30, yy + 8, T["warn"] if st == "warn" else T["ok"], sz=13)
        s.text(ix + 46, yy + 12, a, 12, T["ink"] if st == "warn" else T["ink2"], weight="600" if st == "warn" else None)
        yy += 21
        if b:
            s.text(ix + 46, yy + 4, "当前用 all-pervasive suffering（S3、S8）", 11.5, T["ink3"])
            yy += 21
            bw_t = s.button(ix + 46, yy - 2, c, "secondary", h=26, size=11.5, pad=10)
            s.button(ix + 46 + bw_t + 6, yy - 2, "保留并说明", "ghost", h=26, size=11.5, pad=8)
            yy += 33

    # 原书参照快捷条
    py2 = ty2 + 196
    s.rect(ix + 12, py2, INSW - 24, 46, fill=T["sunken"], stroke=T["line"], r=10)
    s.icon("doc", ix + 30, py2 + 23, T["ink2"], sz=15)
    s.text(ix + 46, py2 + 28, "原书 PDF 参照 · 第 18 页（Range 分片秒开）", 11.5, T["ink2"])
    s.text(ix + INSW - 24, py2 + 28, "展开 ▸", 11.5, T["primary"], anchor="end", weight="600")

    # 徽标（定位在干净留白处，不压字、不越界）
    badges = [
        (1, WX + 62, wy + 70),
        (2, WX + WW - 778, wy + 28),
        (3, cx + 100, cy + 131),
        (4, mx + 10, top + card_h / 2 - 20),
        (5, mx + 22, by + 3),
        (6, anchors["lock"][0], anchors["lock"][1]),
        (7, ix + 4, oy + 20),
        (8, anchors["ai"][0], anchors["ai"][1]),
        (9, cx + cw - 156, bottom + 15),
    ]
    for n, x, y in badges:
        s.badge_n(x, y, n)

    end = wy + wh + 40
    ny = notes(s, end, [
        (1, "导航轨取代顶栏文字菜单", "四个一级入口（计划 / 工作区 / 发布 / 观测）常驻左侧 72px 深靛轨；顶栏只放面包屑、三段阶段步进器与 ⌘K，切页自动保留锚点。"),
        (2, "阶段进度即下一步", "审校 → 核定落稿 → 门禁发布 三段步进器取代散落的动作按钮；外部 Word/Excel 校对往返与预览导出收敛为子栏「⇄ 往返·导出 ▾（带提案角标）」，不再常驻挤压正文。"),
        (3, "问题导航与批次体检归入左栏", "6 类筛选移入左栏并配「形状+颜色」图标与计数，例外优先；书目卡右上直达「批次体检」，列头右侧提供通读「区间确认」。"),
        (4, "当前段唯一高亮 + 正文占比 ≥ 60%", "三栏常驻下双栏主舞台宽度仍达 60%+（收起右栏达 85%）；句组 6 色联动着色，已确认段自动折叠为单行摘要。"),
        (5, "段落操作条下沉贴合当前段", "编辑英文 / 句级表 / 标记问题 / 等待答复 / 对比 Step3 / 确认本段 仅在当前激活段底部展开，告别 14 按钮拥挤顶栏。"),
        (6, "锁定直白解释原因（零遮挡）", "红线或被拦补丁未决时锁住「确认本段」，在段落专属留白区浮现原因气泡并提供 ⌘J 直达；绝不遮挡译文正文。"),
        (7, "意见栏常驻 + 红线/一般分级", "取消全屏遮罩抽屉，改为 364px 常驻并排栏；红线（1.1.1/1.1.3）强制逐条裁决，一般意见（2.x–4.x）按例外填写制随段确认记为已阅。"),
        (8, "AI 补译严守主动性纪律", "人工标记漏译/误译/术语后才出现段内问题条与紫色「✦ AI 补译」；迟到异步结果进入待审区，绝不静默覆盖草稿。"),
        (9, "结构化真相条 + 跳段器", "单行集成台账版本、契约自检、生产写入闸门、审计链完整性与段号跳转，正常态克制安静，异常态即时变色预警。"),
    ], cols=3)
    s.h = int(ny + 30)
    s.save(path)
    return s.h

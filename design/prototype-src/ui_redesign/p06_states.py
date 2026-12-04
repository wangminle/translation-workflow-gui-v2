"""页面 06：关键交互状态与流转"""
from svglib import S, L, D, GROUPS, UI, SERIF, MONO, tw, wrap, tone
from shell import notes, page_header, W, WX, WW

DG = ["#4B3F12", "#17355E", "#18431F", "#5B2040", "#34285F", "#12403F"]


def panel(s, x, y, w, h, code, title, sub=None, T=None):
    T = T or s.T
    s.rect(x, y, w, h, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
    s.rect(x + 20, y + 18, 26, 22, fill=T["primary_soft"], r=7)
    s.text(x + 33, y + 34, code, 12, T["primary"], weight="700", anchor="middle", family=MONO)
    s.text(x + 56, y + 36, title, 15, T["ink"], weight="700")
    if sub:
        s.text(x + w - 20, y + 36, sub, 11.5, T["ink3"], anchor="end")


def node(s, x, y, w, h, title, sub, tn="primary", icon=None, dashed=False):
    T = s.T
    fg, bg, bd = tone(T, tn)
    s.rect(x, y, w, h, fill=bg, stroke=bd, sw=1.6, r=12, dash="5 4" if dashed else None, sh=None if dashed else "sh")
    s.text(x + w / 2, y + h / 2 - 2, title, 14, fg, weight="700", anchor="middle")
    s.text(x + w / 2, y + h / 2 + 18, sub, 11.5, T["ink2"], anchor="middle")


def arrow(s, x1, y1, x2, y2, label=None, color=None, dash=None, lx=None, ly=None):
    T = s.T
    s.line(x1, y1, x2, y2, color or T["ink2"], 1.8, dash=dash, marker="arw")
    if label:
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        lw = tw(label, 11) + 14
        s.rect((lx or mx) - lw / 2, (ly or my) - 11 - 8, lw, 20, fill=T["surface"], stroke=T["line2"], r=10)
        s.text(lx or mx, (ly or my) - 4, label, 11, T["ink2"], anchor="middle")


def build(path):
    s = S(W, 1900, "新版 UI · 关键交互状态与流转")
    T = s.T
    page_header(s, "06", "关键交互状态与流转",
                "页面流转、段落状态机、键盘流、反馈分层、专注夜读、命令面板与保存冲突态——把「怎么动」讲清楚")

    # ── A 页面流转 ──
    fy = 110
    fh_ = 250
    panel(s, 40, fy, 1680, fh_, "A", "页面流转", "任何页面都可回到「继续上次位置」；观测中心是旁路，只读审计所有节点")
    ny_ = fy + 92
    nodes = [("计划", "首页 · 继续卡", "primary"), ("工作区", "三栏常驻 · 审校", "primary"), ("核定落稿", "五步向导", "warn"),
             ("门禁发布", "WARN 就地签收", "warn"), ("导出正式 Word", "批准有效后解锁", "ok")]
    nw, nh = 208, 66
    gap = 72
    xs = [70 + i * (nw + gap) for i in range(5)]
    for (t, sub, tn), x in zip(nodes, xs):
        node(s, x, ny_, nw, nh, t, sub, tn)
    labs = ["继续审校 ⏎", "阶段 ② 落稿", "无 FAIL → ③", "批准有效"]
    for i in range(4):
        x1, x2 = xs[i] + nw + 4, xs[i + 1] - 4
        s.line(x1, ny_ + nh / 2, x2, ny_ + nh / 2, T["ink2"], 1.8, marker="arw")
        lab = labs[i]
        lw_ = tw(lab, 11) + 14
        mx = (x1 + x2) / 2
        s.rect(mx - lw_ / 2, ny_ - 30, lw_, 20, fill=T["surface"], stroke=T["line2"], r=10)
        s.text(mx, ny_ - 15.5, lab, 11, T["ink2"], anchor="middle")
        s.line(mx, ny_ - 10, mx, ny_ + nh / 2 - 4, T["line2"], 1, dash="2 3")
    c1, c2, c3 = xs[1] + nw / 2, xs[2] + nw / 2, xs[3] + nw / 2
    s.path(f"M{c2:g} {ny_+nh+2:g} C{c2:g} {ny_+nh+40:g} {c1+20:g} {ny_+nh+40:g} {c1+20:g} {ny_+nh+8:g}", stroke=T["ink3"], sw=1.6, dash="5 4", marker="arw")
    s.path(f"M{c3:g} {ny_+nh+2:g} C{c3:g} {ny_+nh+62:g} {c1-20:g} {ny_+nh+62:g} {c1-20:g} {ny_+nh+8:g}", stroke=T["ink3"], sw=1.6, dash="5 4", marker="arw")
    s.text((c1 + c3) / 2, ny_ + nh + 74, "覆盖不足 / 门禁 FAIL：带锚点回到该段", 11.5, T["ink2"], anchor="middle")
    ox = xs[4] + nw + 56
    s.rect(ox, ny_, 1700 - ox, nh, fill=T["park_bg"], stroke=T["park_bd"], sw=1.6, r=12, dash="5 4")
    s.text((ox + 1700) / 2, ny_ + 30, "观测中心（旁路）", 14, T["park"], weight="700", anchor="middle")
    s.text((ox + 1700) / 2, ny_ + 50, "审计日志 · 注意力体检", 11.5, T["ink2"], anchor="middle")
    s.text(1700, ny_ + nh + 30, "所有节点的动作追加写入审计链", 11.5, T["ink3"], anchor="end")
    s.text(1700, ny_ + nh + 48, "（只读回看，不参与流转）", 11.5, T["ink3"], anchor="end")

    # ── 左列 A 段落状态机 ──
    lx, lw = 40, 830
    ay = fy + fh_ + 18
    ah = 632
    panel(s, lx, ay, lw, ah, "B", "段落状态机", "形状 + 颜色 + 文字；状态变化必须有可见原因")
    rows = [
        ("未确认", "ring", "ink2", "待处理", "park", "初始状态。进入章节自动聚焦首个未确认段。", "default"),
        ("当前段", "dot", "primary", "AI 意见 1 · 未决", "ai", "点击 / J K 选中：描边 + 阴影，展开操作条。", "active"),
        ("已确认", "check", "ok", "已确认", "ok", "确认后折叠为一行；文本变动自动转「待重看」并说明。", "done"),
        ("阻断", "lock", "danger", "阻断 · 红线未裁决", "danger", "确认键置灰，气泡写明原因并给 ⌘J 直达。", "block"),
        ("被拦补丁", "bolt", "ai", "补丁被拦 · span_not_unique", "ai", "展开「补丁手动救援」；AI 重试仅此处出现。", "guard"),
        ("暂挂", "pause", "park", "等待答复", "park", "不计入阻断，可「取消等待」恢复；首页计数单列。", "park"),
    ]
    ry = ay + 60
    rhh = 82
    for i, (nm, ic, ck, chip, ctn, note, kind) in enumerate(rows):
        y0 = ry + i * (rhh + 8)
        col = T[ck]
        bd = T["primary"] if kind == "active" else (T["danger_bd"] if kind == "block" else (T["ai_bd"] if kind == "guard" else T["line"]))
        s.rect(lx + 20, y0, lw - 40, rhh, fill=T["surface"] if kind != "done" else T["sunken"], stroke=bd, sw=1.6 if kind == "active" else 1, r=11,
               dash="5 4" if kind == "park" else None, sh="sh2" if kind == "active" else None)
        s.rect(lx + 20, y0 + 10, 4, rhh - 20, fill=col, r=2, op=0.4 if kind in ("default", "done") else 1)
        s.circle(lx + 52, y0 + 24, 14, fill=T["sunken"] if ck in ("ink2",) else tone(T, ck if ck != "ink2" else "neutral")[1], stroke=T["line2"] if ck == "ink2" else tone(T, ck)[2])
        s.icon(ic, lx + 52, y0 + 24, col, sz=15)
        s.text(lx + 76, y0 + 29, nm, 14, T["ink"], weight="700")
        s.chip(lx + 76 + tw(nm, 14, True) + 12, y0 + 13, chip, ctn, size=11, h=22)
        s.text(lx + 76, y0 + 56, note, 12.5, T["ink2"])
        # 迷你文本
        if kind == "done":
            s.text(lx + lw - 40, y0 + 29, "§2 · 佛陀，是证得万事万物……  ✓", 12, T["ink3"], anchor="end", family=SERIF)
        elif kind == "block":
            s.button(lx + lw - 40, y0 + 12, "确认本段", "disabled", h=28, size=11.5, icon="🔒", anchor_right=True)
            s.text(lx + lw - 40, y0 + 62, "先处理意见  ⌘J 转到", 11.5, T["primary"], anchor="end", weight="600")
        elif kind == "guard":
            s.button(lx + lw - 40, y0 + 12, "展开补丁手动救援", "ai", h=28, size=11.5, anchor_right=True)
            s.text(lx + lw - 40, y0 + 62, "或  AI 重试 (--select)", 11.5, T["ai"], anchor="end")
        elif kind == "park":
            s.button(lx + lw - 40, y0 + 12, "取消等待", "secondary", h=28, size=11.5, anchor_right=True)
        elif kind == "active":
            s.button(lx + lw - 40, y0 + 12, "编辑英文", "secondary", h=28, size=11.5, kbd="⏎", anchor_right=True)
    s.text(lx + 24, ay + ah - 16, "转换：未确认 →（处理完意见）→ 可确认 →（确认）→ 已确认 →（文本变动）→ 待重看 →（再确认）→ 已确认", 11.5, T["ink3"])

    # ── 左列 D 专注夜读 ──
    dy = ay + ah + 16
    dh = 420
    s.rect(lx, dy, lw, dh, fill=D["canvas"], stroke=D["line2"], r=14, sh="sh")
    old = s.T
    s.T = D
    s.rect(lx + 20, dy + 18, 26, 22, fill=D["primary_soft"], r=7)
    s.text(lx + 33, dy + 34, "E", 12, D["primary"], weight="700", anchor="middle", family=MONO)
    s.text(lx + 56, dy + 36, "专注模式 · 夜读主题", 15, D["ink"], weight="700")
    s.text(lx + lw - 20, dy + 36, "F 进入 / Esc 退出 · 自动隐藏导航轨、目录、意见栏", 11.5, D["ink3"], anchor="end")
    # 顶条
    s.rect(lx + 24, dy + 56, lw - 48, 40, fill=D["surface"], stroke=D["line"], r=10)
    s.chip(lx + 38, dy + 65, "专注", "primary", size=11, h=22, T=D)
    s.text(lx + 100, dy + 81, "人生苦旅 · §3 / 7", 12.5, D["ink2"])
    s.progress(lx + 300, dy + 73, 200, 3 / 7, h=6, color=D["primary"], track=D["line"])
    s.text(lx + lw - 38, dy + 81, "☾ 夜读   Esc 退出", 12, D["ink3"], anchor="end")
    # 内容
    cwid = (lw - 48 - 40) / 2
    xL, xR = lx + 24 + 10, lx + 24 + 10 + cwid + 20
    # 暗化上一行
    s.text(xL, dy + 124, "①“苦”，是指身体和心灵感受的种种痛苦……", 13, D["ink3"], family=SERIF, op=0.6)
    s.text(xR, dy + 124, "①“Suffering” refers to all the various pains…", 13, D["ink3"], family=SERIF, op=0.6)
    s.rect(lx + 24, dy + 140, lw - 48, 210, fill=D["surface"], stroke=D["primary"], sw=1.6, r=12, sh="sh2")
    s.rect(lx + 24, dy + 152, 4, 186, fill=D["primary"], r=2)
    cn_runs = [("②轮回主要有三种根本大苦——苦苦、变苦、行苦，这是不变的真理。", {"bg": DG[1]}),
               ("③苦苦，就是前苦未尽，后苦又来的痛苦，或说是“得到了”就会感受到的苦，例如生病、遇上天灾人祸等等。", {"bg": DG[2]})]
    s.rich(xL + 8, dy + 176, cn_runs, cwid - 24, 15, 27, family=SERIF, fill=D["ink"])
    en_runs = [("②Samsara has three fundamental kinds of suffering—the suffering of pain, the suffering of change, and ", {"bg": DG[1]}),
               ("all-pervasive suffering", {"bg": DG[1], "dot": D["term"]}),
               (". This is an unchanging truth. ", {"bg": DG[1]}),
               ("③The suffering of pain means that before one pain ends, another arrives, or ", {"bg": DG[2]}),
               ("we might say", {"bg": DG[2], "wavy": D["danger"]}),
               (" it’s the suffering we feel…", {"bg": DG[2]})]
    s.rich(xR, dy + 176, en_runs, cwid - 24, 15, 27, family=SERIF, fill=D["ink"])
    s.line(lx + 24 + (lw - 48) / 2, dy + 140, lx + 24 + (lw - 48) / 2, dy + 350, D["line"])
    # 悬浮操作胶囊
    pw_ = 470
    px_ = lx + (lw - pw_) / 2
    s.rect(px_, dy + 362, pw_, 40, fill=D["surface"], stroke=D["line2"], r=20, sh="sh2")
    s.text(px_ + 24, dy + 387, "A 采纳", 12.5, D["ink2"])
    s.text(px_ + 100, dy + 387, "R 不采纳", 12.5, D["ink2"])
    s.text(px_ + 190, dy + 387, "⏎ 编辑", 12.5, D["ink2"])
    s.rect(px_ + 270, dy + 368, 188, 28, fill=D["primary"], r=14)
    s.text(px_ + 364, dy + 387, "确认并下一段  ⌘⇧⏎", 12, "#10131D", anchor="middle", weight="700")
    s.T = old

    # ── 右列 ──
    rx, rw = 890, 830
    # B 键盘流
    by = ay
    bh = 284
    panel(s, rx, by, rw, bh, "C", "键盘流", "编辑英文时单键快捷键自动停用，避免误触")
    groups = [("导航", [("J / K", "下一段 / 上一段"), ("⌘J", "跳到当前段意见"), ("/", "搜索本章 / 全批"), ("⌘K", "命令面板")]),
              ("审校", [("A", "采纳意见"), ("R", "不采纳（须填理由）"), ("U", "待定 / 存疑"), ("⌘⇧⏎", "确认并跳下一待办")]),
              ("视图", [("F", "专注模式"), ("G", "对照 / 通读"), ("⏎", "进入编辑"), ("Esc", "退出编辑（自动保存）")])]
    gw = (rw - 40 - 2 * 16) / 3
    for gi, (g, items) in enumerate(groups):
        x0 = rx + 20 + gi * (gw + 16)
        s.text(x0, by + 70, g, 12, T["ink3"], weight="700", ls="1.5")
        for k, (key, desc) in enumerate(items):
            y0 = by + 84 + k * 34
            kw = s.kbd(x0, y0, key)
            s.text(x0 + kw + 10, y0 + 15, desc, 12.5, T["ink2"])
    s.rect(rx + 20, by + bh - 52, rw - 40, 34, fill=T["warn_bg"], stroke=T["warn_bd"], r=9)
    s.icon("lock", rx + 40, by + bh - 35, T["warn"], sz=14)
    s.text(rx + 56, by + bh - 31, "编辑态：单键快捷键已停用 — 仅保留 Esc、⌘⇧⏎、⌘S 等带修饰键的组合", 12.5, T["warn"], weight="600")

    # C 反馈三分法
    cy_ = by + bh + 16
    chh = 262
    panel(s, rx, cy_, rw, chh, "D", "反馈分层：行内 / 并排面板 / 模态", "越不可逆，越重；平时一律不打断")
    cw3 = (rw - 40 - 2 * 14) / 3
    cols = [("行内 · Toast", "保存成功、已确认、已采纳…", "底部居中 3s 自动消失；失败常驻直至处理", "ok"),
            ("并排面板", "意见 / 批注 / 上下文 / 术语", "常驻右栏，随当前段联动；无遮罩，不抢焦点", "primary"),
            ("模态 · 仅 3 类", "开始落稿 · 回滚 · 三方冲突合并", "必须写明影响范围；Esc 等同取消", "danger")]
    for i, (t, ex, rule, tn) in enumerate(cols):
        x0 = rx + 20 + i * (cw3 + 14)
        fg, bg, bd = tone(T, tn)
        s.rect(x0, cy_ + 56, cw3, 188, fill=T["sunken"], stroke=T["line"], r=12)
        # 插图
        if i == 0:
            s.rect(x0 + cw3 / 2 - 70, cy_ + 76, 140, 30, fill="#1E2330", r=9, sh="sh2")
            s.icon("check", x0 + cw3 / 2 - 52, cy_ + 91, "#6FD0A0", sz=14, sw=2)
            s.text(x0 + cw3 / 2 - 38, cy_ + 96, "已确认 §3", 12, "#FFFFFF")
        elif i == 1:
            s.rect(x0 + 18, cy_ + 72, cw3 - 36, 40, fill=T["surface"], stroke=T["line2"], r=7)
            s.rect(x0 + cw3 - 18 - 76, cy_ + 72, 76, 40, fill=T["primary_soft"], stroke=T["primary_bd"], r=7)
            s.text(x0 + cw3 - 18 - 38, cy_ + 97, "意见栏", 11.5, T["primary"], anchor="middle", weight="700")
            s.text(x0 + 30, cy_ + 97, "正文 · 不被遮挡", 11.5, T["ink3"])
        else:
            s.rect(x0 + 18, cy_ + 72, cw3 - 36, 44, fill=T["surface"], stroke=T["line"], r=7, op=0.6)
            s.rect(x0 + 34, cy_ + 80, cw3 - 68, 40, fill=T["surface"], stroke=T["danger_bd"], sw=1.6, r=9, sh="sh2")
            s.text(x0 + cw3 / 2, cy_ + 104, "确认开始落稿？", 12, T["danger"], anchor="middle", weight="700")
        s.text(x0 + 14, cy_ + 140, t, 13.5, fg, weight="700")
        s.text(x0 + 14, cy_ + 162, ex, 11.5, T["ink"])
        for j, ln in enumerate(wrap(rule, cw3 - 28, 11.5)):
            s.text(x0 + 14, cy_ + 184 + j * 17, ln, 11.5, T["ink3"])

    # E 命令面板
    ey = cy_ + chh + 16
    eh = 326
    panel(s, rx, ey, rw, eh, "F", "命令面板 ⌘K", "搜索 + 跳转 + 动作，减少找按钮的时间")
    pw2, px2 = 520, rx + 20
    s.rect(px2, ey + 56, pw2, 254, fill=T["surface"], stroke=T["line2"], r=12, sh="sh2")
    s.icon("search", px2 + 24, ey + 80, T["ink3"], sz=16)
    s.text(px2 + 44, ey + 85, "确认", 14, T["ink"])
    s.rect(px2 + 74, ey + 70, 1.5, 20, fill=T["primary"])
    s.kbd(px2 + pw2 - 50, ey + 70, "Esc")
    s.line(px2, ey + 102, px2 + pw2, ey + 102, T["line"])
    cmds = [("动作", [("check", "确认本段", "⌘⇧⏎", True), ("check", "确认以上已读连续无阻断段", "", False)]),
            ("跳转", [("doc", "跳到 §5 · U03-P0005", "", False), ("shield", "打开：核定与发布", "", False)])]
    yy = ey + 112
    for g, items in cmds:
        s.text(px2 + 18, yy + 12, g, 11, T["ink3"], weight="700", ls="1")
        yy += 20
        for ic, t, k, on in items:
            if on:
                s.rect(px2 + 8, yy, pw2 - 16, 32, fill=T["primary_soft"], r=8)
            s.icon(ic, px2 + 28, yy + 16, T["primary"] if on else T["ink2"], sz=15)
            s.text(px2 + 48, yy + 21, t, 13, T["ink"], weight="600" if on else None)
            if k:
                s.text(px2 + pw2 - 20, yy + 21, k, 11.5, T["ink3"], anchor="end", family=MONO)
            yy += 34
    tx0 = px2 + pw2 + 24
    for i, ln in enumerate(wrap("命令按当前上下文过滤：未满足条件的动作灰显并附原因（如「确认本段 — 还有 1 条意见未决」）；最近使用的命令置顶；支持中英文模糊匹配与段号直达（输入 § 或 P0005）。", rw - 520 - 20 - 24 - 20, 12.5)):
        s.text(tx0, ey + 76 + i * 20, ln, 12.5, T["ink2"])

    # F 保存冲突只读
    fy2 = ey + eh + 16
    fh = 232
    panel(s, rx, fy2, rw, fh, "G", "保存 · 冲突 · 只读", "保存状态永远在同一位置，失败不静默")
    xx = rx + 20
    for lab, tn, ic in [("已保存 19:52", "ok", "check"), ("保存中…", "primary", "clock"), ("有未同步修改", "warn", "warn"), ("保存失败 · 重试", "danger", "x")]:
        xx += s.chip(xx, fy2 + 56, lab, tn, size=12, h=26, icon={"check": "✓", "clock": "◌", "warn": "!", "x": "✕"}[ic]) + 8
    s.rect(rx + 20, fy2 + 98, rw - 40, 40, fill=T["warn_bg"], stroke=T["warn_bd"], r=10)
    s.icon("warn", rx + 42, fy2 + 118, T["warn"], sz=15)
    s.text(rx + 60, fy2 + 123, "检测到浏览器缓存的未同步草稿（19:31）", 12.5, T["warn"], weight="600")
    s.button(rx + rw - 150, fy2 + 104, "恢复草稿", "secondary", h=28, size=11.5, anchor_right=True)
    s.button(rx + rw - 36, fy2 + 104, "丢弃", "ghost", h=28, size=11.5, anchor_right=True)
    s.rect(rx + 20, fy2 + 148, rw - 40, 66, fill=T["park_bg"], stroke=T["park_bd"], r=10)
    s.icon("lock", rx + 42, fy2 + 170, T["park"], sz=15)
    s.text(rx + 60, fy2 + 175, "当前工作区只读（批次已归档或引擎全局降级）", 12.5, T["park"], weight="700")
    s.text(rx + 60, fy2 + 197, "正文与确认不可写；顶栏「引擎」徽章同步变为琥珀「只读降级」，并给出原因", 11.5, T["ink2"])

    end = max(dy + dh, fy2 + fh) + 40
    ny = notes(s, end, [
        (1, "单一真相的流转", "阶段步进器、首页阶段点、向导步骤、发布时间线使用同一套「已完成 / 当前 / 待办」三态，用户在任何页面都能说出自己在哪一步。"),
        (2, "不打断是默认", "仅「开始落稿 / 回滚 / 三方冲突合并」使用模态；其余反馈走行内、并排面板或 Toast。非冲突模态打断次数是注意力体检的核心指标之一。"),
        (3, "错误可见、可恢复", "保存失败常驻并提供重试；未同步草稿给出恢复 / 丢弃；只读降级给出原因；所有失败都有下一步动作而不是只报错。"),
    ], cols=3, title="交互原则")
    s.h = int(ny + 30)
    s.save(path)
    return s.h

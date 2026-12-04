"""页面 03：核定落稿向导"""
from svglib import S, L, UI, SERIF, MONO, tw, wrap
from shell import window, notes, page_header, W, WX, WW


def checkbox(s, x, y, on, T, sz=16):
    if on:
        s.rect(x, y, sz, sz, fill=T["primary"], r=4)
        s.icon("check", x + sz / 2, y + sz / 2, "#FFFFFF", sz=11, sw=2)
    else:
        s.rect(x, y, sz, sz, fill=T["surface"], stroke=T["line2"], sw=1.4, r=4)


def build(path):
    s = S(W, 1500, "新版 UI · 核定落稿向导")
    T = s.T
    page_header(s, "03", "核定落稿向导 · 水平步进 + 常驻摘要",
                "五步受控落稿：覆盖 → 门禁 → 预览 → 执行 → 完成。「不过不写盘」：条件未满足时下一步置灰并说明；右侧摘要实时回显还差什么")
    wy, wh = 110, 1016
    cx, cy, cw, ch = window(
        s, wy, wh, "work",
        ["快乐之源", "20261112-正式-序言与卷一", "人生苦旅", "核定落稿"],
        stage=(1, ["审校", "核定落稿", "门禁发布"]),
        chips=[("草稿已保存", "ok", {"dot": True})],
        status=[("台账 r2 · 705 段", T["ink2"]), "|", ("核定写入 manual_revision 清单 · 落稿前自动备份 Step4", T["ink2"]),
                "|", ("审计链 ✓ 1,284 条", T["ok"])],
    )
    s.rect(cx, cy, cw, ch, fill=T["canvas"])
    px, pw = cx + 28, cw - 56
    # 步进器
    sy = cy + 24
    s.rect(px, sy, pw, 92, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
    steps = [("覆盖检查", "7/7 段已确认", "done"), ("门禁检查", "预检 · 只读不写盘", "cur"),
             ("变更预览", "3 块将被改写", "todo"), ("执行落稿", "备份 → 写入 → 刷新", "todo"), ("完成", "证书指纹 · 可回滚", "todo")]
    sw_ = pw / len(steps)
    for i, (t, sub, st) in enumerate(steps):
        x0 = px + i * sw_ + 28
        cyy = sy + 46
        if i < len(steps) - 1:
            s.line(x0 + 40 + tw(t, 14, True) + 16 if False else px + (i + 1) * sw_ - 40, cyy, px + (i + 1) * sw_ - 4, cyy, T["ok"] if st == "done" else T["line2"], 2)
        if st == "done":
            s.circle(x0 + 16, cyy, 16, fill=T["ok"])
            s.icon("check", x0 + 16, cyy, "#FFFFFF", sz=16, sw=2.2)
        elif st == "cur":
            s.circle(x0 + 16, cyy, 16, fill=T["primary"])
            s.text(x0 + 16, cyy + 5, str(i + 1), 14, "#FFFFFF", weight="700", anchor="middle")
            s.circle(x0 + 16, cyy, 21, stroke=T["primary_bd"], sw=2)
        else:
            s.circle(x0 + 16, cyy, 16, fill=T["surface"], stroke=T["line2"], sw=1.8)
            s.text(x0 + 16, cyy + 5, str(i + 1), 14, T["ink3"], weight="700", anchor="middle")
        s.text(x0 + 44, cyy - 3, t, 14, T["ink"] if st != "todo" else T["ink3"], weight="700")
        s.text(x0 + 44, cyy + 16, sub, 11.5, T["ink3"])

    my = sy + 92 + 20
    mh = 506
    mw = 1000
    s.rect(px, my, mw, mh, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
    s.text(px + 28, my + 38, "② 门禁检查", 18, weight="700", family=SERIF)
    s.text(px + 28, my + 60, "逐项预检，只读不写盘 · 上次运行 19:58", 12.5, T["ink3"])
    s.button(px + mw - 28, my + 24, "重新检查", "secondary", h=34, size=12.5, icon="↻", anchor_right=True)
    checks = [("段落覆盖", "7 / 7 段已确认，无未决阻断"), ("结构契约", "台账 r2 · 705 块与冻结结构一致"),
              ("句级对齐", "全部核验；其中 3 条为人工确认"), ("原文指纹", "与冻结结构指纹一致（3fa2c1…）"),
              ("被拦补丁", "无遗留；上次救援 §P0004 已处理")]
    ry = my + 76
    for i, (a, b) in enumerate(checks):
        y0 = ry + i * 46
        s.line(px + 28, y0, px + mw - 28, y0, T["line"])
        s.circle(px + 44, y0 + 23, 12, fill=T["ok_bg"], stroke=T["ok_bd"])
        s.icon("check", px + 44, y0 + 23, T["ok"], sz=13, sw=2)
        s.text(px + 70, y0 + 28, a, 13.5, weight="600")
        s.text(px + 190, y0 + 28, b, 12.5, T["ink2"])
        s.chip(px + mw - 28 - 56, y0 + 12, "PASS", "ok", size=11, h=22, strong=True)
    wy_ = ry + 5 * 46 + 12
    s.rect(px + 28, wy_, mw - 56, 118, fill=T["warn_bg"], stroke=T["warn_bd"], r=12)
    s.icon("warn", px + 48, wy_ + 22, T["warn"], sz=16)
    s.text(px + 66, wy_ + 27, "3 条警告须逐条知悉", 13.5, T["warn"], weight="700")
    s.text(px + mw - 48, wy_ + 27, "已知悉 2 / 3", 12, T["warn"], anchor="end", weight="600")
    warns = [("术语未落实 × 2：suffering of conditioning（S3、S8）", True), ("平庸词 1 处：very（§4 ③）", True),
             ("英文用词偏离规范：all-pervasive 连字符不一致（§3 ②）", False)]
    for i, (t, on) in enumerate(warns):
        yy = wy_ + 44 + i * 25
        checkbox(s, px + 48, yy, on, T)
        s.text(px + 74, yy + 13, t, 12.5, T["ink"] if not on else T["ink2"], family=UI)
        if not on:
            s.text(px + mw - 48, yy + 13, "回到该段 →", 12, T["primary"], anchor="end", weight="600")
    # 底部操作条
    ay = my + mh - 64
    s.line(px, ay, px + mw, ay, T["line"])
    s.button(px + 28, ay + 15, "上一步", "ghost", h=34, size=13, icon="←")
    s.text(px + mw - 28 - 200, ay + 37, "还差 1 条警告未知悉", 12.5, T["warn"], weight="600", anchor="end")
    s.button(px + mw - 28, ay + 15, "下一步：变更预览", "disabled", h=34, size=13, icon="🔒", anchor_right=True)

    # 右：核定摘要
    rx = px + mw + 24
    rw = pw - mw - 24
    s.rect(rx, my, rw, mh, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
    s.text(rx + 24, my + 38, "核定摘要", 16, weight="700")
    s.chip(rx + rw - 24 - 62, my + 22, "草拟中", "park", size=11, h=22)
    kv = [("单元", "U03 · 人生苦旅"), ("候选 / 轨道", "A · 台账轨"), ("本次改动", "3 块改写 · 4 块不变")]
    for i, (a, b) in enumerate(kv):
        yy = my + 66 + i * 28
        s.text(rx + 24, yy + 14, a, 12.5, T["ink3"])
        s.text(rx + rw - 24, yy + 14, b, 12.5, T["ink"], anchor="end", weight="600")
    fy = my + 66 + 3 * 28 + 10
    s.text(rx + 24, fy + 12, "核定人", 12, weight="700")
    s.text(rx + 24 + 44, fy + 12, "写入 manual_revision 清单", 11, T["ink3"])
    s.rect(rx + 24, fy + 20, rw - 48, 34, fill=T["surface"], stroke=T["line2"], r=8)
    s.text(rx + 36, fy + 42, "林编辑", 13)
    s.text(rx + 24, fy + 78, "核定依据", 12, weight="700")
    s.text(rx + 24 + 50, fy + 78, "必填", 11, T["danger"], weight="700")
    s.rect(rx + 24, fy + 86, rw - 48, 70, fill=T["surface"], stroke=T["danger_bd"], sw=1.4, r=8)
    s.text(rx + 36, fy + 110, "例：逐段复核完成，术语按术语表统一；", 12, T["ink3"])
    s.text(rx + 36, fy + 130, "WARN 已逐条核对。", 12, T["ink3"])
    cy2 = fy + 172
    s.text(rx + 24, cy2 + 12, "开始前须满足", 12, T["ink3"], weight="700", ls="1")
    req = [("覆盖率 7 / 7", "ok"), ("门禁无 FAIL", "ok"), ("警告已知悉 2 / 3", "half"), ("核定人与依据已填写", "ring")]
    for i, (t, st) in enumerate(req):
        yy = cy2 + 28 + i * 24
        col = T["ok"] if st == "ok" else (T["warn"] if st == "half" else T["ink3"])
        s.icon("check" if st == "ok" else st, rx + 34, yy + 9, col, sz=14, sw=2)
        s.text(rx + 54, yy + 14, t, 12.5, T["ink2"] if st == "ok" else T["ink"], weight=None if st == "ok" else "600")

    # 后续步骤预览
    py = my + mh + 24
    pw2 = (pw - 24) / 2
    ph = 232
    for k, (title, tag) in enumerate([("③ 变更预览", "后续步骤预览"), ("④ 执行落稿", "后续步骤预览")]):
        x0 = px + k * (pw2 + 24)
        s.rect(x0, py, pw2, ph, fill=T["surface"], stroke=T["line2"], r=14, dash="6 5")
        s.text(x0 + 24, py + 34, title, 15, weight="700", family=SERIF)
        s.chip(x0 + pw2 - 24 - 82, py + 18, tag, "park", size=11, h=22)
    # 变更预览内容
    x0 = px
    diffs = [("P0003", "苦苦，就是前苦未尽…", [("or we might say", "del"), ("or in other words,", "ins"), ("it is the suffering…", "")]),
             ("P0004", "为什么释迦牟尼佛会放弃…", [("worldly power and wealth", ""), ("— supreme", "ins")]),
             ("P0006", "所以我们最难以察觉…", [("all-pervasive suffering", ""), ("(hardest to detect)", "ins")])]
    for i, (bid, cn, parts) in enumerate(diffs):
        yy = py + 52 + i * 58
        s.rect(x0 + 24, yy, pw2 - 48, 50, fill=T["sunken"], stroke=T["line"], r=9)
        s.chip(x0 + 34, yy + 8, bid, "neutral", size=10.5, h=20)
        s.text(x0 + 100, yy + 22, cn, 11.5, T["ink3"])
        cxp = x0 + 34
        for t, kind in parts:
            w_ = tw(t, 12.5, serif=True)
            if kind == "ins":
                s.rect(cxp - 2, yy + 28, w_ + 4, 17, fill=T["ok_bg"], r=3)
                s.text(cxp, yy + 41, t, 12.5, T["ok"], family=SERIF)
            elif kind == "del":
                s.text(cxp, yy + 41, t, 12.5, T["danger"], family=SERIF, deco="line-through")
            else:
                s.text(cxp, yy + 41, t, 12.5, T["ink2"], family=SERIF)
            cxp += w_ + 6
    # 执行进度内容
    x1 = px + pw2 + 24
    st4 = [("备份 Step4 与证书", "ok", "3fa2c1…"), ("写入核定稿 · 校验字节", "run", "写入中…"), ("刷新证书与体检", "todo", ""), ("回写台账 · 解除锁定", "todo", "")]
    s.chip(x1 + 24, py + 50, "作业 job-7f3a · 运行中", "warn", size=11, h=22, dot=True)
    s.progress(x1 + 24, py + 86, pw2 - 48, 0.38, h=6, color=T["warn"])
    for i, (t, st, d) in enumerate(st4):
        yy = py + 104 + i * 26
        if st == "ok":
            s.circle(x1 + 36, yy + 9, 9, fill=T["ok"])
            s.icon("check", x1 + 36, yy + 9, "#FFFFFF", sz=11, sw=2.2)
        elif st == "run":
            s.circle(x1 + 36, yy + 9, 9, stroke=T["warn"], sw=2.2)
            s.path(f"M{x1+36:g} {yy:g} A9 9 0 0 1 {x1+45:g} {yy+9:g}", stroke=T["warn"], sw=2.6)
        else:
            s.circle(x1 + 36, yy + 9, 9, stroke=T["line2"], sw=1.6)
        s.text(x1 + 56, yy + 14, t, 12.5, T["ink"] if st != "todo" else T["ink3"], weight="600" if st == "run" else None)
        if d:
            s.text(x1 + pw2 - 28, yy + 14, d, 11.5, T["ink3"], anchor="end", family=MONO)
    s.text(x1 + 24, py + ph - 14, "失败时：显示 [回滚到落稿前] 与 [重试刷新]；回滚需二次确认", 11.5, T["danger"])

    for n, x, yv in [(1, px + 6, sy + 6), (2, px + 6, my + 6), (3, px + mw - 8, ay + 6),
                     (4, rx + 6, my + 6), (5, px + 6, py + 6), (6, x1 + pw2 - 12, py + ph - 16)]:
        s.badge_n(x, yv, n)

    ny = notes(s, wy + wh + 40, [
        (1, "水平步进器取代左侧步骤栏", "五步横向排开，含「已完成 / 当前 / 待办」三态与一行说明；当前步骤带外圈，已完成步骤可点击回看。省出的左栏宽度还给内容区。"),
        (2, "门禁结果「先结论、后细节」", "每项检查一行：图标 + 名称 + 一句结论 + PASS/FAIL 徽章；警告用琥珀卡集中，逐条勾选「已知悉」，未知悉的行直接给「回到该段」入口。"),
        (3, "下一步的置灰必须说明原因", "禁用按钮左侧常驻原因文案（「还差 1 条警告未知悉」），不依赖悬停；满足后按钮变为靛墨主色。"),
        (4, "核定摘要常驻", "单元、改动量、核定人、依据和「开始前须满足」清单一屏看全；必填项用红色描边，勾选状态实时回显（✓ / ◐ / ○ 三态，不只靠颜色）。"),
        (5, "后续步骤可预览", "③ 变更预览用绿增红删的行内 diff；④ 执行进度用作业步骤清单 + 进度条，并在失败时预告「回滚到落稿前 / 重试刷新」两条恢复路径。"),
        (6, "危险操作的层级", "开始落稿用二次确认模态（不可逆）；回滚同样模态并说明影响范围；其余步骤切换不弹模态，保护注意力。"),
    ], cols=3)
    s.h = int(ny + 30)
    s.save(path)
    return s.h

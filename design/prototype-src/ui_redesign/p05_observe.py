"""页面 05：审计与注意力观测"""
from svglib import S, L, UI, SERIF, MONO, tw, wrap
from shell import window, notes, page_header, W, WX, WW


def spark(s, x, y, w, h, pts, color):
    mx = max(pts) or 1
    mn = min(pts)
    rng = (mx - mn) or 1
    n = len(pts)
    d = ""
    for i, v in enumerate(pts):
        px = x + w * i / (n - 1)
        py = y + h - (v - mn) / rng * h
        d += ("M" if i == 0 else " L") + f"{px:.1f} {py:.1f}"
    s.path(d, stroke=color, sw=1.8)
    s.circle(x + w, y + h - (pts[-1] - mn) / rng * h, 3, fill=color)


def build(path):
    s = S(W, 1500, "新版 UI · 审计与注意力观测")
    T = s.T
    page_header(s, "05", "观测中心 · 审计日志 + 注意力体检",
                "把「审计」与「注意力试点体检卡」合并为一个入口两个标签；审计页顶部给出 8 项注意力指标的达标摘要；详情面板并排常驻，不再遮罩整页")
    wy, wh = 110, 904
    cx, cy, cw, ch = window(
        s, wy, wh, "observe", ["观测中心", "审计日志"],
        chips=[("审计链 ✓ 完整", "ok", {"dot": True})],
        status=[("审计与指标只写本机 SQLite 与 runtime/logs，零外传", T["ink2"]), "|", ("仅追加 · 哈希链防篡改", T["ink2"]), "|",
                ("保留 365 天", T["ink3"])],
    )
    s.rect(cx, cy, cw, ch, fill=T["canvas"])
    px, pw = cx + 28, cw - 56
    # 标签
    tx = px
    for t, on, n in [("审计日志", True, "1,284"), ("注意力体检卡", False, "8 项")]:
        w_ = tw(t, 14, on) + tw(n, 11.5) + 48
        if on:
            s.rect(tx, cy + 20, w_, 38, fill=T["surface"], stroke=T["line2"], r=10, sh="sh")
        s.text(tx + 18, cy + 44, t, 14, T["primary"] if on else T["ink2"], weight="700" if on else None)
        s.text(tx + 18 + tw(t, 14, on) + 8, cy + 44, n, 11.5, T["ink3"], family=MONO)
        tx += w_ + 6
    s.button(px + pw, cy + 22, "重新校验哈希链", "secondary", h=34, size=12.5, icon="⛓", anchor_right=True)
    s.text(px + pw - 156, cy + 44, "上次校验 19:50 · 无断点", 12, T["ink3"], anchor="end")

    # 注意力 KPI 条
    ky = cy + 76
    kpis = [("正文区占比", "62.7%", "目标 ≥ 60%", "ok", [58, 59, 60, 61, 62, 62.5, 62.7]),
            ("单段确认击键数", "2.0", "目标 ≤ 3", "ok", [3.2, 3.0, 2.6, 2.4, 2.2, 2.1, 2.0]),
            ("非预期滚动位移", "0", "目标 = 0", "ok", [4, 3, 2, 1, 0, 0, 0]),
            ("无解释状态失效", "0", "目标 = 0", "ok", [1, 1, 0, 0, 0, 0, 0]),
            ("非冲突模态打断", "1", "目标 = 0", "warn", [5, 4, 3, 2, 2, 1, 1])]
    kw = (pw - 4 * 14 - 198) / 5
    for i, (lab, val, tgt, tn, pts) in enumerate(kpis):
        x0 = px + i * (kw + 14)
        s.rect(x0, ky, kw, 104, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
        s.rect(x0, ky + 14, 4, 76, fill=T[tn], r=2)
        s.text(x0 + 18, ky + 28, lab, 12.5, T["ink2"], weight="600")
        s.text(x0 + 18, ky + 68, val, 26, T[tn] if tn != "ok" else T["ink"], weight="700")
        s.chip(x0 + 18 + tw(val, 26, True) + 12, ky + 46, "未达标" if tn == "warn" else "达标", tn, size=10.5, h=20, icon="!" if tn == "warn" else "✓")
        s.text(x0 + 18, ky + 92, tgt, 11.5, T["ink3"])
        spark(s, x0 + kw - 84, ky + 58, 66, 28, pts, T[tn])
    x0 = px + 5 * (kw + 14)
    s.rect(x0, ky, 184, 104, fill=T["primary_soft"], stroke=T["primary_bd"], r=14)
    s.text(x0 + 16, ky + 28, "近 7 天 · 全部 8 项", 12.5, T["primary"], weight="700")
    s.text(x0 + 16, ky + 50, "7 达标 · 1 未达标", 12, T["ink"], weight="600")
    s.text(x0 + 16, ky + 70, "续接 1 · 吞吐 38/h · 驳回 8%", 10.5, T["ink2"])
    s.text(x0 + 16, ky + 91, "完整体检卡 →", 12, T["primary"], weight="700")

    # 分类 + 筛选
    fy = ky + 104 + 20
    cats = [("全部", "1,284", "primary", True), ("确认", "612", "ok", False), ("采纳意见", "318", "ai", False), ("编辑", "201", "primary", False),
            ("落稿 ★", "12", "warn", False), ("签收 ★", "6", "warn", False), ("导入导出 ★", "9", "term", False), ("系统", "126", "park", False)]
    xx = px
    for lab, n, tn, on in cats:
        w_ = tw(lab, 12.5, on) + tw(n, 11) + 38
        if on:
            s.rect(xx, fy, w_, 32, fill=T["primary"], r=16)
        else:
            s.rect(xx, fy, w_, 32, fill=T["surface"], stroke=T["line2"], r=16)
            s.circle(xx + 14, fy + 16, 4, fill=T[tn])
        s.text(xx + (16 if on else 26), fy + 21, lab, 12.5, "#FFFFFF" if on else T["ink"], weight="600" if on else None)
        s.text(xx + (16 if on else 26) + tw(lab, 12.5, on) + 6, fy + 21, n, 11, "#DDE2FF" if on else T["ink3"], family=MONO)
        xx += w_ + 8
    # 搜索条
    fy2 = fy + 44
    s.rect(px, fy2, 330, 34, fill=T["surface"], stroke=T["line2"], r=9)
    s.icon("search", px + 20, fy2 + 17, T["ink3"], sz=15)
    s.text(px + 38, fy2 + 22, "搜索动作 / 操作者 / 单元 / 作业…", 12.5, T["ink3"])
    s.rect(px + 342, fy2, 190, 34, fill=T["surface"], stroke=T["line2"], r=9)
    s.text(px + 356, fy2 + 22, "批次：全部", 12.5, T["ink2"])
    s.icon("chevd", px + 516, fy2 + 17, T["ink3"], sz=13)
    s.rect(px + 544, fy2, 240, 34, fill=T["surface"], stroke=T["line2"], r=9)
    s.icon("clock", px + 562, fy2 + 17, T["ink3"], sz=14)
    s.text(px + 580, fy2 + 22, "今天 00:00 – 现在", 12.5, T["ink2"])
    s.button(px + 796, fy2, "更多筛选", "ghost", h=34, size=12.5, icon="⚙")
    s.text(px + 1180 - 0, fy2 + 22, "共 1,284 条 · 已显示 9 条", 12, T["ink3"], anchor="end")

    # 表格
    lw = 1180
    ty = fy2 + 46
    rows = [
        ("19:52:08", "林编辑", "确认", "ok", "block.confirm", "确认 §2 · 单段确认", "U03-P0002", "ok"),
        ("19:50:41", "系统", "系统", "park", "audit.verify", "审计链校验通过 · 1,284 条", "—", "ok"),
        ("19:48:12", "林编辑", "签收 ★", "warn", "release.gate", "运行门禁检查 · 通过 18 / 警告 3", "w-01f3", "warn"),
        ("19:46:03", "林编辑", "采纳意见", "ai", "opinion.accept", "采纳意见 ① · 2.1.1 第一人称", "U03-P0003", "ok"),
        ("19:40:27", "林编辑", "编辑", "primary", "block.save", "保存草稿 · 英文 r8", "U03-P0003", "ok"),
        ("19:33:55", "林编辑", "导入导出 ★", "term", "exchange.import", "导入外部校对 Word · 4 条提案", "w-01f3", "ok"),
        ("19:21:09", "林编辑", "落稿 ★", "warn", "commit.run", "核定落稿 U02 · 3 块改写", "U02", "ok"),
        ("19:20:41", "系统", "落稿 ★", "warn", "backup.step4", "落稿前备份 Step4 与证书", "U02", "ok"),
        ("18:58:02", "林编辑", "签收 ★", "warn", "release.approve", "批准签收（已因 delivery.md 变化失效）", "w-01f3", "warn"),
    ]
    th = 38
    rh_ = 46
    s.rect(px, ty, lw, th + rh_ * len(rows) + 8, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
    s.rect(px + 1, ty + 1, lw - 2, th, fill=T["sunken"], r=13)
    cols = [("时间", 24), ("操作者", 136), ("类别", 218), ("动作", 338), ("摘要", 500), ("目标", 960), ("结果", 1090)]
    for lab, off in cols:
        s.text(px + off, ty + 24, lab, 11.5, T["ink3"], weight="700")
    sel = 6
    for i, (t, a, cat, tn, act, summ, tgt, res) in enumerate(rows):
        y0 = ty + th + i * rh_
        if i:
            s.line(px + 16, y0, px + lw - 16, y0, T["line"])
        if i == sel:
            s.rect(px + 1, y0 + 1, lw - 2, rh_ - 1, fill=T["primary_soft"])
            s.rect(px + 1, y0 + 8, 3, rh_ - 16, fill=T["primary"], r=1.5)
        s.text(px + 24, y0 + 28, t, 12.5, T["ink2"], family=MONO)
        s.text(px + 136, y0 + 28, a, 12.5, T["ink"])
        s.chip(px + 214, y0 + 11, cat, tn, size=11, h=24, dot=True)
        s.text(px + 338, y0 + 28, act, 12, T["ink2"], family=MONO)
        s.text(px + 500, y0 + 28, summ, 13, T["ink"], weight="600" if i == sel else None)
        s.text(px + 960, y0 + 28, tgt, 12, T["ink3"], family=MONO)
        if res == "ok":
            s.icon("check", px + 1098, y0 + 23, T["ok"], sz=15, sw=2)
        else:
            s.icon("warn", px + 1098, y0 + 23, T["warn"], sz=15)

    # 右：并排详情面板
    rx = px + lw + 24
    rw = pw - lw - 24
    ry = fy
    rh = ty + th + rh_ * len(rows) + 8 - ry
    s.rect(rx, ry, rw, rh, fill=T["surface"], stroke=T["line"], r=14, sh="sh2")
    s.text(rx + 20, ry + 34, "事件上下文", 15, weight="700")
    s.text(rx + 20 + 84, ry + 34, "#1281", 12.5, T["ink3"], family=MONO)
    s.icon("x", rx + rw - 28, ry + 28, T["ink3"], sz=14)
    s.text(rx + 20, ry + 56, "前后各 5 条 · 点击切换，无遮罩", 11.5, T["ink3"])
    ctx = [("19:33", "exchange.import", False), ("19:21", "commit.run", True), ("19:20", "backup.step4", False)]
    for i, (t, a, on) in enumerate(ctx):
        y0 = ry + 70 + i * 32
        if on:
            s.rect(rx + 12, y0, rw - 24, 28, fill=T["primary_soft"], r=8)
        s.text(rx + 24, y0 + 19, t, 11.5, T["ink2"], family=MONO)
        s.text(rx + 80, y0 + 19, a, 12, T["ink"] if on else T["ink2"], family=MONO, weight="700" if on else None)
    jy = ry + 70 + 3 * 32 + 14
    s.text(rx + 20, jy + 12, "详情", 12.5, weight="700")
    s.rect(rx + 16, jy + 22, rw - 32, 188, fill=T["sunken"], stroke=T["line"], r=10)
    lines = [("{", None), ('  "action"', '"commit.run"'), ('  "workspace"', '"w-01f3"'), ('  "unit"', '"U02"'),
             ('  "job"', '"job-7f3a"'), ('  "changed"', '["P0003","P0004","P0006"]'),
             ('  "cert_sha256"', '"3fa2c1e9…"'), ('  "result"', '"ok"'), ("}", None)]
    for i, (k, v) in enumerate(lines):
        yy = jy + 44 + i * 19
        if v is None:
            s.text(rx + 28, yy, k, 11, T["ink2"], family=MONO)
        else:
            s.text(rx + 28, yy, k.strip().strip('"'), 11, T["term"], family=MONO)
            s.text(rx + 28 + 116, yy, v, 11, T["ai"] if v.startswith('"') else T["primary"], family=MONO)
    hy = jy + 22 + 188 + 14
    s.icon("chain", rx + 30, hy + 10, T["ok"], sz=16)
    s.text(rx + 48, hy + 14, "哈希链", 12.5, weight="700")
    s.text(rx + 48, hy + 34, "prev  8c1e…a40f  →  this  3b97…d2e1", 11, T["ink3"], family=MONO)
    s.chip(rx + rw - 20 - 58, hy, "有效", "ok", size=11, h=22, dot=True)
    s.button(rx + 20, hy + 52, "复制 JSON", "secondary", h=32, size=12)
    s.button(rx + rw - 20, hy + 52, "跳转到该单元 →", "ghost", h=32, size=12, anchor_right=True)

    for n, x, yv in [(1, px - 14, cy + 40), (2, px - 14, ky + 52), (3, px - 14, fy + 16), (4, px - 14, ty + th + 2 * rh_ + 23),
                     (5, rx - 14, ry + 34), (6, px + pw - 328, cy + 39)]:
        s.badge_n(x, yv, n)

    ny = notes(s, wy + wh + 40, [
        (1, "一个入口，两个标签", "审计日志与注意力体检卡合并为「观测中心」；旧版顶栏里并列的「审计」「注意力」两个文字入口收进左侧「观测」。"),
        (2, "指标先给结论", "审计页顶部展示 5 张注意力 KPI 卡：数值 + 达标徽章（形状 + 颜色）+ 7 日迷你趋势；右侧卡片引导到完整的 8 项体检卡。"),
        (3, "筛选从 8 个输入框收敛为 3 层", "第一层类别芯片（带计数，高敏感类别带 ★）；第二层搜索 + 批次 + 时间范围；其余（单元 / 段 / 作业 / 起止时间）收进「更多筛选」。"),
        (4, "表格行高 46、等宽编号", "时间与动作用等宽字体便于比对；类别用色点芯片；选中行靛墨浅底 + 左条；结果只用 ✓ / ⚠ 图标，避免文字噪声。"),
        (5, "详情面板与表格并排", "替换旧版全屏半透明遮罩 + 抽屉：右侧并排的「事件上下文」面板，前后事件点击即换，不打断浏览；含 JSON 语法着色与哈希链校验结果。"),
        (6, "完整性始终可见", "顶栏「审计链 ✓ 完整」常驻；点击「重新校验哈希链」后在按钮旁回显校验时间与断点（若有则整条链变红并指向首个断点）。"),
    ], cols=3)
    s.h = int(ny + 30)
    s.save(path)
    return s.h

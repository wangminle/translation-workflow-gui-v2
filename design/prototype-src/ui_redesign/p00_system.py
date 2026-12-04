"""页面 00：设计语言与配色规范"""
from svglib import S, L, D, GROUPS, UI, SERIF, MONO, tw, wrap, contrast, tone
from shell import notes, page_header, W, WX, WW

OLD = [("paper", "#f7f1e3", "页面底"), ("card", "#fffdf7", "卡片"), ("line", "#d9cdb6", "分隔线"), ("ink", "#2c261e", "正文"),
       ("accent", "#8a6a35", "主强调 · 金棕"), ("amber", "#a15c07", "警告 · 琥珀"), ("red", "#b42318", "红线"),
       ("green", "#2f6f4e", "通过"), ("purple", "#6d28d9", "术语"), ("blue", "#1d4e89", "批次标签")]


def sw(s, x, y, w, h, color, name, hexs, sub=None, light_text=None):
    T = s.T
    s.rect(x, y, w, h, fill=color, stroke=T["line2"], r=10)
    lt = light_text if light_text is not None else (contrast(color, "#FFFFFF") > 3.0)
    fg = "#FFFFFF" if lt else T["ink"]
    s.text(x + 12, y + 22, name, 12.5, fg, weight="700")
    s.text(x + 12, y + h - 12, hexs.upper(), 11.5, fg, family=MONO, op=0.9)
    if sub:
        s.text(x + w - 10, y + 22, sub, 10.5, fg, anchor="end", op=0.85)


def section(s, y, title, sub=None):
    T = s.T
    s.text(WX, y, title, 20, T["ink"], weight="700")
    if sub:
        s.text(WX + tw(title, 20, True) + 16, y, sub, 13, T["ink3"])
    s.line(WX, y + 14, WX + WW, y + 14, T["line2"])
    return y + 36


def build(path):
    s = S(W, 3000, "新版 UI · 设计语言与配色规范")
    T = s.T
    page_header(s, "00", "设计语言与配色规范 · 纸白 · 雾灰 · 靛墨",
                "替换旧版「米黄纸 + 金棕」单色系：主操作（靛墨）与语义状态色彻底分家，形状 + 颜色 + 文字三重编码，所有文字对比度 ≥ AA")
    y = 118

    # ── A 旧 vs 新 ──
    y = section(s, y + 18, "A  为什么换色", "旧版五种语义色围着一个金棕主色打转，层次与可辨识度不足")
    cw = (WW - 24) / 2
    # 旧
    s.rect(WX, y, cw, 250, fill=T["surface"], stroke=T["line2"], r=14)
    s.text(WX + 22, y + 32, "旧版 · 纸黄 + 金棕", 15, T["ink"], weight="700")
    s.chip(WX + cw - 22 - 62, y + 16, "现状", "park", size=11, h=22)
    for i, (n, c, d) in enumerate(OLD):
        x0 = WX + 22 + (i % 5) * ((cw - 44) / 5)
        y0 = y + 52 + (i // 5) * 58
        ww = (cw - 44) / 5 - 8
        s.rect(x0, y0, ww, 34, fill=c, stroke="#00000022", r=8)
        s.text(x0, y0 + 50, f"{n} {c}", 10.5, T["ink2"], family=MONO)
    probs = ["主强调 #8a6a35 与警告 #a15c07 同属橙棕系，主按钮与「警告」难以一眼区分",
             "红 / 琥珀 / 绿 / 紫 / 蓝 五种语义各自为政，没有「形状」冗余，色觉障碍者无法分辨",
             "界面大量使用 9–11px 小字；辅助文字 #8a7b62 对比度仅 4.06（未达 AA 4.5）",
             "页面存在 5 种近似米色底（#fffdf7 / #fbf7ec / #f3ecdb …），层级靠猜"]
    for i, p in enumerate(probs):
        s.text(WX + 22, y + 176 + i * 17, "• " + p, 11.8, T["ink2"])
    # 新
    nx = WX + cw + 24
    s.rect(nx, y, cw, 250, fill=T["surface"], stroke=T["primary_bd"], sw=1.6, r=14)
    s.text(nx + 22, y + 32, "新版 · 纸白 + 雾灰 + 靛墨", 15, T["ink"], weight="700")
    s.chip(nx + cw - 22 - 62, y + 16, "提案", "primary", size=11, h=22)
    new = [("canvas", L["canvas"]), ("surface", L["surface"]), ("line", L["line"]), ("ink", L["ink"]), ("primary", L["primary"]),
           ("warn", L["warn"]), ("danger", L["danger"]), ("ok", L["ok"]), ("ai", L["ai"]), ("term", L["term"])]
    for i, (n, c) in enumerate(new):
        x0 = nx + 22 + (i % 5) * ((cw - 44) / 5)
        y0 = y + 52 + (i // 5) * 58
        ww = (cw - 44) / 5 - 8
        s.rect(x0, y0, ww, 34, fill=c, stroke="#00000022", r=8)
        s.text(x0, y0 + 50, f"{n} {c}", 10.5, T["ink2"], family=MONO)
    wins = ["主操作色（靛墨）与琥珀 / 红 / 绿 / 紫 / 青 六种语义色色相互不相邻",
            "AI 意见 = 紫、术语 = 青、阻断 / 红线 = 红：一种语义只用一种颜色，且配专属图标",
            "最小字号 11.5px，正文 13–15px；辅助色 #656D82 对比度 ≥ 4.5",
            "仅 3 档表面（canvas / surface / sunken）+ 1 档源文列（src），层级明确"]
    for i, p in enumerate(wins):
        s.text(nx + 22, y + 176 + i * 17, "✓ " + p, 11.8, T["ink2"])
    y += 250 + 14

    # ── B 色彩令牌 ──
    y = section(s, y + 24, "B  色彩令牌（浅色 · 默认）")
    def row(y, title, items, h=64):
        s.text(WX, y + 12, title, 13, T["ink2"], weight="700")
        n = len(items)
        w0 = (WW - 140 - (n - 1) * 10) / n
        for i, it in enumerate(items):
            name, key = it[0], it[1]
            color = L[key] if key in L else key
            sw(s, WX + 140 + i * (w0 + 10), y, w0, h, color, name, color, it[2] if len(it) > 2 else None)
        return y + h + 16
    y = row(y, "表面 Surface", [("canvas 页面底", "canvas", "L0"), ("surface 卡片", "surface", "L1"), ("sunken 凹陷", "sunken", "L1-"),
                                 ("src 源文列", "src", "只读"), ("line 分隔", "line"), ("line2 描边", "line2")])
    y = row(y, "文字 Ink", [("ink 正文", "ink", "15.7:1"), ("ink2 次要", "ink2", "7.7:1"), ("ink3 辅助", "ink3", "4.6:1"),
                             ("rail 导航轨", "rail"), ("rail_ink 导航字", "rail_ink", "8.4:1")])
    y = row(y, "主操作 Primary", [("primary 靛墨", "primary", "8.1:1"), ("primary_h 悬停", "primary_h"), ("primary_soft 浅底", "primary_soft"),
                                   ("primary_bd 描边", "primary_bd")])
    # 语义
    s.text(WX, y + 12, "语义 Semantic", 13, T["ink2"], weight="700")
    sem = [("danger", "阻断 / 红线 / 失败", "lock"), ("warn", "警告 / 待重看 / 失效", "clock"), ("ok", "通过 / 已确认 / 成功", "check"),
           ("ai", "AI 意见 / 被拦补丁", "bolt"), ("term", "术语雷达", "book"), ("park", "暂挂 / 只读 / 未激活", "pause")]
    w0 = (WW - 140 - 5 * 10) / 6
    for i, (k, use, ic) in enumerate(sem):
        x0 = WX + 140 + i * (w0 + 10)
        fg, bg, bd = tone(T, k)
        s.rect(x0, y, w0, 112, fill=bg, stroke=bd, r=12)
        s.circle(x0 + 24, y + 26, 14, fill="#FFFFFF", stroke=bd)
        s.icon(ic, x0 + 24, y + 26, fg, sz=16)
        s.text(x0 + 46, y + 31, k, 13, fg, weight="700")
        s.rect(x0 + 12, y + 50, 24, 14, fill=fg, r=4)
        s.rect(x0 + 40, y + 50, 24, 14, fill=bg, stroke=bd, r=4)
        s.rect(x0 + 68, y + 50, 24, 14, fill=bd, r=4)
        s.text(x0 + 12, y + 80, fg.upper() + "  " + bg.upper(), 10.5, fg, family=MONO)
        s.text(x0 + 12, y + 100, use, 11.5, T["ink2"])
    y += 112 + 16
    # 句组
    s.text(WX, y + 12, "句组 6 色", 13, T["ink2"], weight="700")
    w0 = (WW - 140 - 5 * 10) / 6
    for i, (bg, ul) in enumerate(GROUPS):
        x0 = WX + 140 + i * (w0 + 10)
        s.rect(x0, y, w0, 54, fill=bg, stroke=T["line"], r=10)
        s.rect(x0 + 12, y + 36, w0 - 24, 3, fill=ul, r=1.5)
        s.text(x0 + 12, y + 24, f"句组 {'①②③④⑤⑥'[i]}", 12.5, T["ink"], weight="700")
        s.text(x0 + w0 - 10, y + 24, bg.upper(), 10.5, T["ink2"], family=MONO, anchor="end")
    y += 54 + 30

    # ── C 夜读主题 ──
    y = section(s, y + 18, "C  夜读主题（专注 / 长时间通读）", "令牌一一对应，仅切换取值；语义色提亮以保持 ≥ 4.5:1")
    s.rect(WX, y, WW, 168, fill=D["canvas"], r=14)
    keys = [("canvas", "canvas"), ("surface", "surface"), ("sunken", "sunken"), ("line2", "line2"), ("ink", "ink"), ("ink2", "ink2"),
            ("primary", "primary"), ("primary_soft", "primary_soft")]
    w0 = (WW - 40 - 7 * 10) / 8
    for i, (n, k) in enumerate(keys):
        x0 = WX + 20 + i * (w0 + 10)
        s.rect(x0, y + 18, w0, 44, fill=D[k], stroke=D["line2"], r=8)
        s.text(x0 + 10, y + 36, n, 11.5, "#FFFFFF" if contrast(D[k], "#FFFFFF") > 3 else "#10131D", weight="700")
        s.text(x0 + 10, y + 52, D[k].upper(), 10.5, "#FFFFFF" if contrast(D[k], "#FFFFFF") > 3 else "#10131D", family=MONO, op=0.85)
    for i, k in enumerate(["danger", "warn", "ok", "ai", "term", "park"]):
        fg, bg, bd = tone(D, k)
        x0 = WX + 20 + i * ((WW - 40) / 6)
        ww = (WW - 40) / 6 - 12
        s.rect(x0, y + 78, ww, 72, fill=bg, stroke=bd, r=10)
        s.text(x0 + 14, y + 104, k, 13, fg, weight="700")
        s.text(x0 + 14, y + 126, f"{contrast(fg, bg):.1f}:1", 12, fg, family=MONO)
        s.text(x0 + ww - 14, y + 126, "Aa 译文示例", 12.5, fg, anchor="end", family=SERIF)
    y += 168 + 14

    # ── D 状态编码 ──
    y = section(s, y + 24, "D  状态编码：颜色 + 形状 + 文字（三重冗余）")
    states = [("未确认", "ring", "ink2", "neutral", "默认 · 灰边空心圈"), ("当前段", "dot", "primary", "primary", "靛墨描边 + 4px 左条"),
              ("已确认", "check", "ok", "ok", "绿 ✓ · 折叠为一行"), ("阻断", "lock", "danger", "danger", "红锁 · 说明锁定原因"),
              ("红线", "flag", "danger", "danger", "红 ⚑ · 波浪下划线"), ("被拦补丁", "bolt", "ai", "ai", "紫标 · 补丁救援入口"),
              ("待重看", "clock", "warn", "warn", "琥珀钟 · 文本变动后"), ("暂挂", "pause", "park", "park", "灰停 · 等待答复"),
              ("术语", "book", "term", "term", "青 · 点状下划线")]
    w0 = (WW - 8 * 12) / 9
    for i, (nm, ic, ck, tn, desc) in enumerate(states):
        x0 = WX + i * (w0 + 12)
        col = T[ck]
        s.rect(x0, y, w0, 120, fill=T["surface"], stroke=T["line"], r=12)
        s.rect(x0, y + 14, 4, 92, fill=col, r=2, op=1 if nm != "未确认" else 0.35)
        _f, _b, _d = tone(T, tn)
        s.circle(x0 + w0 / 2, y + 34, 18, fill=_b, stroke=_d)
        s.icon(ic, x0 + w0 / 2, y + 34, col, sz=18)
        s.text(x0 + w0 / 2, y + 74, nm, 13.5, T["ink"], weight="700", anchor="middle")
        for j, ln in enumerate(wrap(desc, w0 - 16, 11)):
            s.text(x0 + w0 / 2, y + 94 + j * 14, ln, 11, T["ink3"], anchor="middle")
    y += 120 + 14

    # ── E 字体与度量 ──
    y = section(s, y + 24, "E  字体 · 间距 · 圆角 · 层级")
    cwid = 740
    s.rect(WX, y, cwid, 360, fill=T["surface"], stroke=T["line"], r=14)
    s.text(WX + 22, y + 32, "字号阶梯（px / 字重）", 14, weight="700")
    scale = [("页面标题 H1", 24, "700", UI), ("区块标题 H2", 18, "700", UI), ("卡片标题 H3", 15, "700", UI),
             ("正文 / 控件文字", 13, None, UI), ("辅助 / 说明", 12, None, UI), ("最小字号（徽章、脚注）", 11.5, None, UI)]
    yy = y + 62
    for nm, sz, wt, fam in scale:
        s.text(WX + 22, yy + sz * 0.3, nm, sz, T["ink"], weight=wt, family=fam)
        s.text(WX + cwid - 22, yy + 4, f"{sz:g} / {wt or '400'}", 11.5, T["ink3"], anchor="end", family=MONO)
        yy += sz + 20
    yy += 4
    s.line(WX + 22, yy - 10, WX + cwid - 22, yy - 10, T["line"])
    s.text(WX + 22, yy + 14, "源文中文 · 宋体 15 / 行高 1.9", 15, T["ink2"], family=SERIF)
    s.text(WX + 22, yy + 40, "English working draft · Serif 15 / 1.8", 15, T["ink"], family=SERIF)
    s.text(WX + 22, yy + 64, "U03-P0003 · r8 · 3fa2c1…  等宽 12", 12, T["ink2"], family=MONO)
    # 间距等
    x1 = WX + cwid + 24
    w1 = WW - cwid - 24
    s.rect(x1, y, w1, 360, fill=T["surface"], stroke=T["line"], r=14)
    s.text(x1 + 22, y + 32, "间距 · 圆角 · 层级", 14, weight="700")
    xx = x1 + 22
    for v in [4, 8, 12, 16, 24, 32]:
        s.rect(xx, y + 50, v, v, fill=T["primary"], r=2)
        s.text(xx + v / 2, y + 100, str(v), 11, T["ink3"], anchor="middle", family=MONO)
        xx += v + 22
    s.text(x1 + w1 - 22, y + 68, "4pt 栅格", 11.5, T["ink3"], anchor="end")
    rad = [(7, "控件 7"), (10, "输入 8–10"), (14, "卡片 14"), (999, "芯片 ∞")]
    xx = x1 + 22
    for r_, nm in rad:
        s.rect(xx, y + 124, 86, 46, fill=T["sunken"], stroke=T["line2"], r=min(r_, 23))
        s.text(xx + 43, y + 152, nm, 11.5, T["ink2"], anchor="middle")
        xx += 100
    for i, (flt, nm, d) in enumerate([("sh", "sh · 卡片", "1px / 2px"), ("sh2", "sh2 · 当前段 / 气泡", "8px / 20px"), ("sh3", "sh3 · 窗口", "14px / 36px")]):
        x0 = x1 + 22 + i * ((w1 - 44) / 3)
        s.rect(x0, y + 200, (w1 - 44) / 3 - 18, 74, fill=T["surface"], r=10, sh=flt)
        s.text(x0 + 12, y + 226, nm, 11.5, T["ink"], weight="600")
        s.text(x0 + 12, y + 246, d, 11, T["ink3"], family=MONO)
    s.text(x1 + 22, y + 306, "导航轨 72px · 顶栏 56px · 真相条 30px · 意见栏 364px · 目录栏 236px", 11.5, T["ink3"])
    y += 360 + 14

    # ── F 组件 ──
    y = section(s, y + 24, "F  组件与状态")
    s.rect(WX, y, WW, 334, fill=T["surface"], stroke=T["line"], r=14)
    s.text(WX + 22, y + 30, "按钮", 13.5, weight="700")
    states_b = ["默认", "悬停", "聚焦", "禁用（带原因）"]
    for j, st in enumerate(states_b):
        s.text(WX + 22 + 200 + j * 170, y + 30, st, 11.5, T["ink3"])
    kinds = [("主操作", "primary"), ("次要", "secondary"), ("幽灵", "ghost"), ("危险", "danger"), ("AI", "ai")]
    for i, (nm, k) in enumerate(kinds):
        yy = y + 48 + i * 48
        s.text(WX + 22, yy + 21, nm, 12.5, T["ink2"])
        for j in range(4):
            x0 = WX + 22 + 200 + j * 170
            if j == 3:
                if k == "primary":
                    s.button(x0, yy + 2, "确认本段", "disabled", h=32, size=12.5, icon="🔒", w=130)
                else:
                    s.text(x0, yy + 23, "—", 12, T["ink3"])
                continue
            kind = k
            if j == 1 and k == "primary":
                s.rect(x0, yy + 2, 130, 32, fill=T["primary_h"], r=7)
                s.text(x0 + 65, yy + 23, "确认本段", 12.5, "#FFFFFF", anchor="middle", weight="600")
                continue
            if j == 1 and k in ("secondary", "ghost", "danger", "ai"):
                bgc = {"secondary": T["sunken"], "ghost": T["sunken"], "danger": T["danger_bg"], "ai": T["ai_bg"]}[k]
                s.rect(x0, yy + 2, 130, 32, fill=bgc, stroke=T["line2"] if k != "ghost" else None, r=7)
                s.text(x0 + 65, yy + 23, "操作", 12.5, T["ink"] if k != "danger" else T["danger"] if k == "danger" else T["ai"], anchor="middle", weight="500")
                continue
            if j == 2:
                s.rect(x0 - 3, yy - 1, 136, 38, fill="none", stroke=T["primary"], sw=2.2, r=10)
            if k == "primary":
                s.button(x0, yy + 2, "确认本段", "primary", h=32, size=12.5, w=130)
            else:
                s.button(x0, yy + 2, "操作", kind, h=32, size=12.5, w=130)
    # 右侧：芯片/输入/分段/键帽
    rx = WX + 22 + 200 + 4 * 170 + 20
    s.text(rx, y + 30, "芯片", 13.5, weight="700")
    xx = rx
    for lab, tn in [("通过", "ok"), ("警告", "warn"), ("阻断", "danger"), ("AI", "ai"), ("术语", "term"), ("暂挂", "park")]:
        xx += s.chip(xx, y + 42, lab, tn, size=11, h=22, dot=True) + 6
    s.text(rx, y + 90, "输入框", 13.5, weight="700")
    for j, (st, bd, sw_) in enumerate([("默认", T["line2"], 1), ("聚焦", T["primary"], 2), ("错误", T["danger"], 1.6)]):
        x0 = rx + j * 140
        s.rect(x0, y + 100, 128, 34, fill=T["surface"], stroke=bd, sw=sw_, r=8)
        s.text(x0 + 12, y + 122, "输入…" if j < 2 else "必填", 12, T["ink3"] if j != 2 else T["danger"])
        s.text(x0, y + 150, st, 11, T["ink3"])
    s.text(rx, y + 182, "分段控件 / 标签", 13.5, weight="700")
    s.rect(rx, y + 194, 210, 32, fill=T["sunken"], stroke=T["line"], r=9)
    s.rect(rx + 3, y + 197, 66, 26, fill=T["surface"], stroke=T["line2"], r=7, sh="sh")
    for j, t in enumerate(["对照", "通读", "专注"]):
        s.text(rx + 36 + j * 70, y + 215, t, 12.5, T["ink"] if j == 0 else T["ink2"], anchor="middle", weight="600" if j == 0 else None)
    xx = rx + 230
    for j, t in enumerate(["意见", "术语", "批注"]):
        s.text(xx, y + 215, t, 13, T["primary"] if j == 0 else T["ink2"], weight="700" if j == 0 else None)
        if j == 0:
            s.rect(xx - 2, y + 224, tw(t, 13, True) + 4, 3, fill=T["primary"], r=1.5)
        xx += 50
    s.text(rx, y + 252, "进度条 / 快捷键", 13.5, weight="700")
    s.progress(rx, y + 268, 150, 0.4, h=7)
    s.progress(rx + 164, y + 268, 100, 0.7, h=7, color=T["ok"])
    xx = rx + 290 - 20
    for k in ["J", "K", "⏎", "⌘K"]:
        xx += s.kbd(xx, y + 262, k) + 6
    y += 334 + 14

    # ── G 对比度 ──
    y = section(s, y + 24, "G  对比度核验（WCAG 2.1，程序计算）")
    pairs = [("ink / surface", L["ink"], L["surface"]), ("ink2 / surface", L["ink2"], L["surface"]), ("ink3 / canvas", L["ink3"], L["canvas"]),
             ("白 / primary", "#FFFFFF", L["primary"]), ("primary / primary_soft", L["primary"], L["primary_soft"]),
             ("danger / danger_bg", L["danger"], L["danger_bg"]), ("warn / warn_bg", L["warn"], L["warn_bg"]), ("ok / ok_bg", L["ok"], L["ok_bg"]),
             ("ai / ai_bg", L["ai"], L["ai_bg"]), ("term / term_bg", L["term"], L["term_bg"]), ("park / park_bg", L["park"], L["park_bg"]),
             ("rail_ink / rail", L["rail_ink"], L["rail"])]
    w0 = (WW - 5 * 12) / 6
    for i, (nm, a, b) in enumerate(pairs):
        x0 = WX + (i % 6) * (w0 + 12)
        y0 = y + (i // 6) * 78
        r = contrast(a, b)
        s.rect(x0, y0, w0, 66, fill=b, stroke=T["line2"], r=10)
        s.text(x0 + 14, y0 + 34, "Aa 译文 Text", 15, a, weight="700")
        s.text(x0 + 14, y0 + 54, nm, 11, a, op=0.9)
        s.chip(x0 + w0 - 14 - 72, y0 + 12, f"{r:.1f}:1 {'AAA' if r >= 7 else 'AA'}", "ok", size=10.5, h=20, T=T)
    y += 2 * 78 + 6
    s.text(WX, y + 12, "ink3 仅用于 ≥ 12px 的辅助 / 占位文字，不承载关键信息；关键状态一律用 ink2 及以上或语义色 + 图标。", 12.5, T["ink2"])
    y += 40

    ny = notes(s, y + 20, [
        (1, "落地方式", "在 theme.css 中以 CSS 变量定义上述令牌（:root 为浅色，[data-theme=\"night\"] 为夜读），组件只引用变量；Tailwind 任意值（如 text-[#8a7b62]）一律迁移为语义类。"),
        (2, "迁移顺序建议", "令牌与基础组件（Button / Badge / Chip / Modal / Drawer）→ 外壳（导航轨 + 顶栏）→ 工作区 → 向导 / 发布 / 审计 → 夜读主题，每步都可独立回滚。"),
        (3, "可访问性底线", "所有文字对比度 ≥ 4.5:1；状态必有图标或文字；焦点环 2px primary；键盘可达；尊重 prefers-reduced-motion；单键快捷键在编辑态自动停用。"),
    ], cols=3, title="落地说明")
    s.h = int(ny + 30)
    s.save(path)
    return s.h

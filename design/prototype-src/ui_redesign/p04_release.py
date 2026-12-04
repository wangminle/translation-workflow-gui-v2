"""页面 04：核定与发布门禁"""
from svglib import S, L, UI, SERIF, MONO, tw, wrap
from shell import window, notes, page_header, W, WX, WW


def build(path):
    s = S(W, 1500, "新版 UI · 核定与发布门禁")
    T = s.T
    page_header(s, "04", "核定与发布 · 先看结论，再处理例外",
                "通过项默认折叠，只展开 WARN / FAIL；WARN 的「接受理由」就地填写（不再进模态）；右侧签收面板以三段时间线推进")
    wy, wh = 110, 992
    cx, cy, cw, ch = window(
        s, wy, wh, "release",
        ["快乐之源", "20261112-正式-序言与卷一", "核定与发布"],
        stage=(2, ["审校", "核定落稿", "门禁发布"]),
        chips=[("旧批准已失效", "warn", {"dot": True})],
        status=[("台账轨：批准绑定最新已提交的交付批次（delivery.md / delivery.docx）", T["ink2"]), "|",
                ("正式导出只写 runtime/exports", T["ink2"]), "|", ("审计链 ✓ 1,284 条", T["ok"])],
    )
    s.rect(cx, cy, cw, ch, fill=T["canvas"])
    px, pw = cx + 28, cw - 56
    lw = 1000
    rx = px + lw + 24
    rw = pw - lw - 24

    # 标题与范围
    s.text(px, cy + 46, "核定与发布", 24, weight="700")
    s.chips(px + 130, cy + 28, [("台账轨", "primary"), ("正式批次 · 可写", "ok", {"dot": True})])
    segs = ["卷一合订本 · 9 章", "序 · 1 章", "全书 · 62 章"]
    tot = sum(tw(t, 12.5, True) + 26 for t in segs) + 6
    sx = px + lw + 24 + 0
    # 放在右列顶部
    x0 = rx
    s.text(x0, cy + 21, "发布范围", 11.5, T["ink3"], weight="700", ls="1")
    s.rect(x0, cy + 32, tot, 32, fill=T["sunken"], stroke=T["line"], r=10)
    xx = x0 + 3
    for i, t in enumerate(segs):
        w_ = tw(t, 12.5, True) + 26
        if i == 0:
            s.rect(xx, cy + 35, w_, 26, fill=T["surface"], stroke=T["line2"], r=8, sh="sh")
        s.text(xx + w_ / 2, cy + 53, t, 12.5, T["ink"] if i == 0 else T["ink2"], anchor="middle", weight="600" if i == 0 else None)
        xx += w_

    # 失效横幅
    by = cy + 82
    s.rect(px, by, lw, 68, fill=T["warn_bg"], stroke=T["warn_bd"], r=14)
    s.rect(px, by + 12, 4, 44, fill=T["warn"], r=2)
    s.circle(px + 36, by + 34, 16, fill="#FFFFFF", stroke=T["warn_bd"])
    s.icon("shield", px + 36, by + 34, T["warn"], sz=18)
    s.text(px + 66, by + 30, "旧批准已失效，需重新批准", 15, T["warn"], weight="700")
    s.text(px + 66, by + 52, "林编辑 于 昨天 21:10 签收，绑定 3 个文件指纹；其中 delivery.md 与当前不一致", 12.5, T["warn"])
    s.button(px + lw - 20, by + 18, "查看指纹变化", "secondary", h=32, size=12.5, anchor_right=True)

    # 摘要行
    sy = by + 68 + 16
    s.rect(px, sy, lw, 92, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
    stats = [("18", "通过", "ok"), ("3", "警告", "warn"), ("0", "阻断", "danger")]
    xx = px + 24
    for n, lab, tn in stats:
        s.rect(xx, sy + 16, 120, 60, fill=T[tn + "_bg"], stroke=T[tn + "_bd"], r=12)
        s.text(xx + 18, sy + 56, n, 30, T[tn], weight="700")
        s.text(xx + 18 + tw(n, 30, True) + 8, sy + 56, lab, 13, T[tn], weight="600")
        xx += 134
    # 分段条
    s.seg_progress(xx + 10, sy + 34, 250, [(18 / 21, T["ok"]), (3 / 21, T["warn"])], h=10)
    s.text(xx + 10, sy + 62, "共 21 项 · 三个流水线工具", 11.5, T["ink3"])
    s.text(px + lw - 20 - 0, sy + 30, "上次检查 19:48", 11.5, T["ink3"], anchor="end")
    s.button(px + lw - 20, sy + 42, "重新检查", "primary", h=34, size=12.5, icon="↻", anchor_right=True)

    # 分组卡
    gy = sy + 92 + 16
    gh = 408
    s.rect(px, gy, lw, gh, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
    s.text(px + 24, gy + 34, "发布门禁", 15, weight="700")
    s.text(px + 24 + 66, gy + 34, "release_gate", 11.5, T["ink3"], family=MONO)
    s.chips_right(px + lw - 20, gy + 16, [("通过 4", "ok"), ("警告 3", "warn"), ("阻断 0", "danger")])
    s.line(px, gy + 52, px + lw, gy + 52, T["line"])
    s.rect(px + 16, gy + 62, lw - 32, 34, fill=T["sunken"], r=9)
    s.icon("chev", px + 34, gy + 79, T["ink3"], sz=12)
    s.text(px + 50, gy + 84, "4 项通过（默认折叠）", 12.5, T["ink2"], weight="600")
    s.text(px + 190, gy + 84, "覆盖率 · 结构自检 · 术语表一致 · 红线全部裁决", 12, T["ink3"])
    warns = [
        ("G-TERM-02", "术语未落实 2 处：suffering of conditioning（§3 S3、S8）", "§3 · U03-P0003", "术语表规定译法；原文强调「行苦」内涵，此处保留意译已在批注说明。", True),
        ("G-STYLE-07", "平庸词 1 处：very（§4 ③）", "§4 · U03-P0004", "", False),
        ("G-HYPH-03", "连字符不一致：all-pervasive / all pervasive", "§3 · U03-P0003", "", False),
    ]
    yy = gy + 108
    for gid, msg, where, reason, filled in warns:
        s.rect(px + 16, yy, lw - 32, 90, fill=T["surface"], stroke=T["warn_bd"] if filled else T["danger_bd"], r=11)
        s.rect(px + 16, yy + 10, 3, 70, fill=T["warn"], r=1.5)
        s.chip(px + 32, yy + 12, "WARN", "warn", size=10.5, h=20, strong=True)
        s.text(px + 90, yy + 27, gid, 11.5, T["ink3"], family=MONO)
        s.text(px + 190, yy + 27, msg, 13, T["ink"], weight="600")
        s.text(px + lw - 32, yy + 27, where + "  回到该段 →", 12, T["primary"], anchor="end", weight="600")
        iy = yy + 40
        if filled:
            s.rect(px + 32, iy, lw - 64, 38, fill=T["sunken"], stroke=T["line2"], r=8)
            s.text(px + 44, iy + 24, reason, 12.5, T["ink"])
            s.icon("check", px + lw - 50, iy + 19, T["ok"], sz=15, sw=2)
        else:
            s.rect(px + 32, iy, lw - 64, 38, fill=T["surface"], stroke=T["danger"], sw=1.4, r=8)
            s.text(px + 44, iy + 24, "接受理由（必填）— 为什么可以带着这条警告发布？", 12.5, T["ink3"])
            s.text(px + lw - 48, iy + 24, "必填", 11.5, T["danger"], anchor="end", weight="700")
        yy += 98 - 6 if False else 98
    # 折叠组
    for k, (nm, code, cnt) in enumerate([("交付前形式检查", "pre_delivery_check", "全部通过 4"), ("结构自检", "structure_selfcheck", "全部通过 3")]):
        y2 = gy + gh + 16 + k * 64
        s.rect(px, y2, lw, 52, fill=T["surface"], stroke=T["line"], r=14, sh="sh")
        s.icon("chev", px + 28, y2 + 26, T["ink3"], sz=13)
        s.text(px + 48, y2 + 31, nm, 14.5, weight="700")
        s.text(px + 48 + tw(nm, 14.5, True) + 10, y2 + 31, code, 11.5, T["ink3"], family=MONO)
        s.chip(px + lw - 20 - tw(cnt, 11.5) - 28, y2 + 15, cnt, "ok", size=11.5, icon="✓")

    # ── 右：签收面板 ──
    ry = cy + 82
    rh = (gy + gh + 16 + 64 + 52) - ry + 56
    s.rect(rx, ry, rw, rh, fill=T["surface"], stroke=T["line"], r=14, sh="sh2")
    s.text(rx + 24, ry + 38, "签收与导出", 16, weight="700")
    # 时间线
    tl = [("运行门禁检查", "19:48 · 通过 18 · 警告 3 · 阻断 0", "done"), ("逐条签收 WARN 并批准", "进行中 · 接受理由 1 / 3", "cur"),
          ("导出正式 Word", "批准有效后解锁", "lock")]
    ty0 = ry + 60
    s.line(rx + 40, ty0 + 14, rx + 40, ty0 + 14 + 2 * 54, T["line2"], 2)
    for i, (t, sub, st) in enumerate(tl):
        yy = ty0 + i * 54
        if st == "done":
            s.circle(rx + 40, yy + 14, 13, fill=T["ok"])
            s.icon("check", rx + 40, yy + 14, "#FFFFFF", sz=14, sw=2.2)
        elif st == "cur":
            s.circle(rx + 40, yy + 14, 13, fill=T["primary"])
            s.text(rx + 40, yy + 19, "2", 13, "#FFFFFF", weight="700", anchor="middle")
            s.circle(rx + 40, yy + 14, 18, stroke=T["primary_bd"], sw=2)
        else:
            s.circle(rx + 40, yy + 14, 13, fill=T["sunken"], stroke=T["line2"], sw=1.6)
            s.icon("lock", rx + 40, yy + 14, T["ink3"], sz=13)
        s.text(rx + 68, yy + 12, t, 13.5, T["ink"] if st != "lock" else T["ink3"], weight="700")
        s.text(rx + 68, yy + 31, sub, 11.5, T["ink3"])
    fy = ty0 + 3 * 54 + 8
    s.line(rx + 24, fy, rx + rw - 24, fy, T["line"])
    s.text(rx + 24, fy + 28, "批准人", 12, weight="700")
    s.rect(rx + 24, fy + 36, rw - 48, 34, fill=T["surface"], stroke=T["line2"], r=8)
    s.text(rx + 36, fy + 58, "林编辑", 13)
    s.text(rx + 24, fy + 96, "批准依据", 12, weight="700")
    s.rect(rx + 24, fy + 104, rw - 48, 62, fill=T["surface"], stroke=T["line2"], r=8)
    s.text(rx + 36, fy + 128, "逐段复核完成，术语按术语表统一；", 12.5)
    s.text(rx + 36, fy + 148, "WARN 已逐条核对。", 12.5)
    # WARN 进度
    s.text(rx + 24, fy + 192, "WARN 接受理由", 12, T["ink2"], weight="600")
    s.text(rx + rw - 24, fy + 192, "1 / 3", 12, T["warn"], weight="700", anchor="end")
    s.progress(rx + 24, fy + 200, rw - 48, 1 / 3, h=6, color=T["warn"])
    s.text(rx + 24, fy + 238, "还差 2 条 WARN 未写明接受理由", 12.5, T["warn"], weight="600")
    s.button(rx + 24, fy + 250, "批准签收", "disabled", h=40, size=14, w=rw - 48, icon="🔒")
    # 指纹
    fy2 = fy + 250 + 40 + 20
    s.text(rx + 24, fy2 + 12, "批准绑定的文件指纹", 12.5, weight="700")
    s.rect(rx + 24, fy2 + 22, rw - 48, 112, fill=T["sunken"], stroke=T["line"], r=10)
    for i, (f, st) in enumerate([("delivery.md", "changed"), ("delivery.docx", "ok"), ("delivery.manifest.json", "ok")]):
        yy = fy2 + 30 + i * 34
        s.text(rx + 38, yy + 18, f, 12, T["ink"], family=MONO)
        s.text(rx + rw - 118, yy + 18, "9d41… →" if st == "changed" else "a1c7…", 11.5, T["ink3"], family=MONO, anchor="end")
        s.chip(rx + rw - 24 - 14 - 68, yy + 2, "已变化" if st == "changed" else "一致", "warn" if st == "changed" else "ok", size=11, h=22, icon=None)
    # 导出
    fy3 = fy2 + 22 + 112 + 16
    s.button(rx + 24, fy3, "导出正式 Word", "disabled", h=38, size=13.5, w=rw - 48, icon="🔒")
    for j, ln in enumerate(wrap("批准失效或尚未签收时不可导出。导出格式：Times New Roman / 宋体 12pt / 1.5 倍行距，导出后逐行反读核对正文并附 .manifest.json。", rw - 48, 11)):
        s.text(rx + 24, fy3 + 54 + j * 17, ln, 11, T["ink3"])

    for n, x, yv in [(1, px - 14, by + 34), (2, px - 14, sy + 46), (3, px - 14, gy + 80), (4, px - 14, gy + 108 + 20),
                     (5, rx - 14, ry + 38), (6, rx - 14, fy2 + 60)]:
        s.badge_n(x, yv, n)

    ny = notes(s, wy + wh + 40, [
        (1, "失效/有效横幅是页面的「状态」", "批准状态占据首屏最显眼的横条：有效（绿）/ 失效（琥珀）/ 未签收（灰），并给出差异入口「查看指纹变化」，不再隐在列表里。"),
        (2, "三枚统计 + 分段条", "通过 / 警告 / 阻断 三枚数字卡用语义色，辅以 21 项总进度条；「重新检查」是该区唯一主按钮。"),
        (3, "通过项默认折叠", "按注意力保护原则只展开需要判断的项（WARN / FAIL）；通过项以「N 项通过」单行摘要，可展开核对。"),
        (4, "WARN 就地写理由", "每条 WARN 卡内嵌「接受理由」输入框：未填红描边 + 「必填」，已填显示 ✓；取代旧版必须开模态才能逐条签收的流程。"),
        (5, "右侧时间线签收面板", "运行 → 签收 → 导出 三段时间线（✓ / 进行中 / 🔒），批准按钮与导出按钮置灰时常驻原因文案；签收字段与 WARN 进度同屏。"),
        (6, "文件指纹表", "展示批准时指纹与当前指纹，「一致 / 已变化」徽章；文件再改一个字节批准即失效，与旧版语义一致，只是变化可视化。"),
    ], cols=3)
    s.h = int(ny + 30)
    s.save(path)
    return s.h

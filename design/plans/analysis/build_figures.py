#!/usr/bin/env python3
"""生成「五方案对比分析报告」的四张讲解图（SVG）。

用法：python3 build_figures.py <输出目录>
文字按估算宽度折行；凡是给了固定高度的框，装不下就直接报错，便于发现重叠。
"""
import html
import pathlib
import sys

OUT = pathlib.Path(sys.argv[1])
SANS = "'PingFang SC','Hiragino Sans GB','Microsoft YaHei','Helvetica Neue',Arial,sans-serif"
MONO = "'SF Mono',Menlo,Monaco,Consolas,'PingFang SC',monospace"

INK, MUTED, PANEL_LINE = "#1f2937", "#64748b", "#e2e8f0"
BLUE, BLUE_BG, BLUE_LN = "#2563eb", "#eff6ff", "#bfdbfe"
RED, RED_BG, RED_LN = "#dc2626", "#fef2f2", "#fecaca"
GREEN, GREEN_BG, GREEN_LN = "#15803d", "#f0fdf4", "#bbf7d0"
AMBER, AMBER_BG, AMBER_LN = "#b45309", "#fffbeb", "#fde68a"
PURPLE, PURPLE_BG, PURPLE_LN = "#7c3aed", "#f5f3ff", "#ddd6fe"
ORANGE, ORANGE_BG, ORANGE_LN = "#ea580c", "#fff7ed", "#fed7aa"
TEAL, TEAL_BG, TEAL_LN = "#0f766e", "#f0fdfa", "#99f6e4"
PINK = "#db2777"
SLATE_BG = "#f1f5f9"

WIDE_EXTRA = "→←↑↓⌘⇧✓✗⚠★●○◐◆◇■□▸▾·×"
CLOSERS = "，。、；：）」』】》？！%"
NARROW = "iljtfrI.,:;'|!()[]{}-"


def is_wide(ch):
    return ord(ch) >= 0x2E80 or ch in WIDE_EXTRA


def cw(ch, size):
    if is_wide(ch):
        return size
    if ch == " ":
        return size * 0.28
    if ch in NARROW:
        return size * 0.31
    if ch.isdigit():
        return size * 0.57
    if ch.isupper():
        return size * 0.67
    return size * 0.56


def tw(s, size):
    return sum(cw(c, size) for c in s)


def tokenize(s):
    units, buf = [], ""
    for ch in s:
        if is_wide(ch) or ch == " ":
            if buf:
                units.append(buf)
                buf = ""
            units.append(ch)
        else:
            buf += ch
    if buf:
        units.append(buf)
    return units


def wrap(s, maxw, size):
    lines, cur, curw = [], "", 0.0
    for u in tokenize(s):
        w = sum(cw(c, size) for c in u)
        if u == " " and not cur:
            continue
        over = curw + w > maxw
        if over and cur and u != " " and u not in CLOSERS:
            lines.append(cur.rstrip())
            cur, curw = "", 0.0
            if u == " ":
                continue
        cur += u
        curw += w
    if cur.strip():
        lines.append(cur.rstrip())
    return lines


class SVG:
    def __init__(self, w, h, title, desc):
        self.w, self.h, self.title, self.desc = w, h, title, desc
        self.parts, self.emit = [], True

    def add(self, s):
        if self.emit:
            self.parts.append(s)

    def rect(self, x, y, w, h, fill="#fff", stroke=None, rx=10, sw=1.2, dash=None):
        a = (f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}"'
             f' rx="{rx}" fill="{fill}"')
        if stroke:
            a += f' stroke="{stroke}" stroke-width="{sw}"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        self.add(a + "/>")

    def circle(self, cx, cy, r, fill, stroke=None, sw=1.5):
        a = f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}"'
        if stroke:
            a += f' stroke="{stroke}" stroke-width="{sw}"'
        self.add(a + "/>")

    def line(self, x1, y1, x2, y2, stroke, sw=1.6, dash=None, marker=None):
        a = (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}"'
             f' stroke="{stroke}" stroke-width="{sw}" stroke-linecap="round"')
        if dash:
            a += f' stroke-dasharray="{dash}"'
        if marker:
            a += f' marker-end="url(#{marker})"'
        self.add(a + "/>")

    def path(self, d, stroke, sw=1.8, dash=None, marker=None):
        a = f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        if marker:
            a += f' marker-end="url(#{marker})"'
        self.add(a + "/>")

    def text(self, x, y, s, size=14, fill=INK, weight=400, anchor="start", family=None):
        fam = f' font-family="{family}"' if family else ""
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}"'
                 f' fill="{fill}" text-anchor="{anchor}"{fam}>{html.escape(s)}</text>')

    def para(self, x, ytop, s, maxw, size=13.5, color=INK, weight=400, lh=1.58):
        lines = wrap(s, maxw, size)
        base = ytop + size * 0.92
        for i, ln in enumerate(lines):
            self.text(x, base + i * size * lh, ln, size, color, weight)
        return base + (len(lines) - 1) * size * lh + size * 0.3

    def chip(self, x, y, label, size=13.5, h=30, fill=BLUE_BG, stroke=BLUE_LN, color=INK,
             weight=500, mono=False):
        w = tw(label, size) + 26
        self.rect(x, y, w, h, fill, stroke, rx=8, sw=1)
        self.text(x + w / 2, y + h / 2 + size * 0.36, label, size, color, weight,
                  anchor="middle", family=MONO if mono else None)
        return w

    def chips(self, x, y, items, maxw, **kw):
        gap, h = 8, kw.get("h", 30)
        cx, cy = x, y
        for it in items:
            w = tw(it, kw.get("size", 13.5)) + 26
            if cx + w > x + maxw + 0.5 and cx > x:
                cx, cy = x, cy + h + 8
            self.chip(cx, cy, it, **kw)
            cx += w + gap
        return cy + h

    def card(self, x, y, w, title, lines, pad=18, accent=None, fill="#fff", stroke=PANEL_LINE,
             title_size=16, body_size=13.5, title_color=INK):
        """自动高度的卡片。lines 里每项是 (文字, 颜色, 字重, 字号) 或纯字符串。"""
        def layout(draw):
            self.emit = draw
            cy = y + pad
            if title:
                self.text(x + pad, cy + title_size * 0.88, title, title_size, title_color, 700)
                cy += title_size * 1.55
            for item in lines:
                text, color, weight, size = (item, INK, 400, body_size) if isinstance(item, str) else item
                cy = self.para(x + pad, cy, text, w - 2 * pad, size, color, weight) + 8
            self.emit = True
            return cy - 8 + pad - y
        h = layout(False)
        self.rect(x, y, w, h, fill, stroke, rx=14, sw=1.2)
        if accent:
            self.rect(x, y + 14, 5, h - 28, accent, None, rx=2.5)
        layout(True)
        return y + h

    def header(self, title, subtitle):
        self.text(48, 62, title, 28, INK, 700)
        self.para(48, 82, subtitle, self.w - 96, 15, MUTED)

    def footer(self, s):
        self.line(48, self.h - 54, self.w - 48, self.h - 54, PANEL_LINE, 1)
        self.text(48, self.h - 30, s, 12.5, MUTED)

    def render(self):
        defs = "".join(
            f'<marker id="arr-{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" '
            f'markerHeight="8" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
            f'fill="{color}"/></marker>'
            for name, color in (("blue", BLUE), ("red", RED), ("slate", MUTED), ("green", GREEN)))
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
            f'viewBox="0 0 {self.w} {self.h}" role="img" aria-labelledby="t d" xml:lang="zh-CN" '
            f'font-family="{SANS}">\n<title id="t">{html.escape(self.title)}</title>\n'
            f'<desc id="d">{html.escape(self.desc)}</desc>\n<defs>{defs}</defs>\n'
            f'<rect width="{self.w}" height="{self.h}" fill="#ffffff"/>\n' + "\n".join(self.parts) + "\n</svg>\n")


def panel(svg, x, y, w, h, title, note=""):
    svg.rect(x, y, w, h, "#fff", PANEL_LINE, rx=18, sw=1.2)
    svg.text(x + 24, y + 38, title, 18, INK, 700)
    if note:
        svg.text(x + w - 24, y + 38, note, 12.5, MUTED, anchor="end")


# ---------------------------------------------------------------- 图 1
def fig1():
    s = SVG(1700, 1000, "图 1 · 五份方案：分歧在上面，共识在底座",
            "左侧是范围与首版用户的二维分布，右侧是五份方案共有的八条共识。")
    s.header("图 1 · 五份方案：分歧在上面，共识在底座",
             "左：两个最影响成本与形态的分歧。右：五份方案共有的八条共识——统一架构可以直接建在它上面"
             "（第 6 条 gemini 在台账轨上有一处例外，见报告 4.8 节）。")
    # 左：二维分布
    panel(s, 40, 140, 780, 780, "分歧 · 范围 × 首版用户", "气泡位置为定性判断")
    x0, x1, y0, y1 = 180, 788, 225, 800
    xm, ym = 533, 512
    s.rect(x0, ym, xm - x0, y1 - ym, GREEN_BG, None, rx=0)
    s.rect(xm, y0, x1 - xm, ym - y0, AMBER_BG, None, rx=0)
    s.line(x0, y0, x0, y1, MUTED, 1.4, marker="arr-slate")
    s.line(x0, y1, x1, y1, MUTED, 1.4, marker="arr-slate")
    s.line(x0, ym, x1, ym, PANEL_LINE, 1, dash="4 6")
    s.line(xm, y0, xm, y1, PANEL_LINE, 1, dash="4 6")
    s.text(x0 - 14, y0 + 6, "多角色团队", 13.5, INK, 600, anchor="end")
    s.text(x0 - 14, y1 + 4, "单人本机", 13.5, INK, 600, anchor="end")
    s.text(x0 - 14, ym - 6, "首版用户", 12.5, MUTED, anchor="end")
    s.text(x0, y1 + 30, "← 只做流水线之后的人工环节", 13.5, INK, 600)
    s.text(x1, y1 + 30, "准入 → 运行 → 发布 全流程 →", 13.5, INK, 600, anchor="end")
    s.text(xm - 16, ym + 30, "建议起点", 13.5, GREEN, 700, anchor="end")
    s.text(xm - 16, ym + 54, "只读 2–3 周可用，可编辑 3–6 周", 12.5, GREEN, anchor="end")
    s.text(x1 - 16, y0 + 30, "14–18 周（2 名开发）", 13, AMBER, 700, anchor="end")
    bubbles = [
        (290, 716, BLUE, "glm5.4", "SQLite · 子进程桥接"),
        (275, 580, ORANGE, "opus5.5", "SQLite · 适配器（V1 单人）"),
        (455, 700, PINK, "gemini", "SQLite · 双轨适配器"),
        (625, 436, TEAL, "chatgpt", "PostgreSQL · 独立 Worker"),
        (688, 316, PURPLE, "kimi", "PostgreSQL + Redis"),
    ]
    for cx, cy, color, name, tag in bubbles:
        s.circle(cx, cy, 38, color, "#fff", 2.5)
        s.text(cx, cy + 5, name, 14.5, "#fff", 700, anchor="middle")
        s.text(cx, cy + 62, tag, 12.5, INK, anchor="middle")
    s.para(64, 852, "左下角的三份方案把「可编辑」估在 3–6 周；右上角的方案是 14–18 周。"
                    "各家的估算口径不同，只能看量级。", 730, 13, MUTED)
    # 右：共识底座
    panel(s, 850, 140, 810, 780, "共识底座 · 五份方案的八条共识", "编号与报告第 3.1 节一致")
    cx = 874
    s.text(cx, 206, "五种盖法：", 13.5, MUTED)
    cx += tw("五种盖法：", 13.5) + 6
    for name, color in (("chatgpt", TEAL), ("glm5.4", BLUE), ("kimi", PURPLE), ("opus5.5", ORANGE),
                        ("gemini", PINK)):
        cx += s.chip(cx, 186, name, fill="#fff", stroke=color, color=color, weight=700) + 8
    bricks = [
        ("左中右英，按段成行", "中文只读、英文可编辑；一行就是一段，只有一个滚动条。", "C §4.1 · G §7.2 · K §7.4 · O §7.1 · M §4.2"),
        ("稳定身份", "段用块 ID 或带指纹的 source_id，绝不用行号或数组下标。", "C §5.1 · G §6.2 · K §8.1 · O §6.3 · M §6.1"),
        ("段级硬对齐，句组软对齐", "句组支持一对多、多对多；没有证据就标「句级对齐待核验」。", "C §4.1 · G §5.1 · K §7.6 · O §7.2 · M §6.1"),
        ("草稿不等于版本", "自动保存只进草稿；版本由人显式提交；恢复历史只生成新草稿。", "C §4.2 · G §5.4 · K §7.7 · O §7.3 · M §7.1"),
        ("证据绑定指纹", "确认、复核、批准都绑定文本指纹；正文一变即失效，旧记录留档。", "C §5.2 · G §6.3 · K §8.4 · O §7.6 · M §6.1"),
        ("不造第二套真相", "读现有产物；写只走流水线已有的命令，不自己造格式。", "C §7.2 · G §5 · K §12 · O §8 · M §1.2"),
        ("人是唯一裁决者", "不自动确认、不自动批准、不自动结案；AI 结果只是提案。", "C §8 · G §4.1 · K §1.3 · O §2.2 · M §4.3"),
        ("隔离且可审计", "测试与正式环境分开；子进程固定参数；审计与契约测试。", "C §10 · G §5.3 · K §12.2 · O §11.2 · M §5.3"),
    ]
    bw, bh, gapx, gapy = 377, 128, 16, 16
    for i, (title, body, ref) in enumerate(bricks):
        bx = 874 + (i % 2) * (bw + gapx)
        by = 236 + (i // 2) * (bh + gapy)
        s.rect(bx, by, bw, bh, SLATE_BG, PANEL_LINE, rx=12, sw=1)
        s.circle(bx + 26, by + 28, 14, INK)
        s.text(bx + 26, by + 33, str(i + 1), 13.5, "#fff", 700, anchor="middle")
        s.text(bx + 50, by + 33, title, 15.5, INK, 700)
        bottom = s.para(bx + 20, by + 52, body, bw - 40, 13, INK)
        assert bottom < by + bh - 24, (i, bottom, by + bh)
        assert tw(ref, 11.5) < bw - 40, (i, tw(ref, 11.5))
        s.text(bx + 20, by + bh - 12, ref, 11.5, MUTED, family=MONO)
    s.text(874, 838, "底座之上才是分歧", 14.5, INK, 700)
    s.para(874, 850, "范围 · 首版用户 · 存储与部署 · 读侧接法 · 真实的复核形态 · 批准是否进网页 · AI 辅助"
                     " —— 七项逐条的建议见报告第 4 节。", 762, 13, MUTED)
    s.footer("C = chatgpt 方案，G = glm5.4 方案，K = kimi 方案，O = opus5.5 方案，M = gemini 方案；节号见各方案原文。"
             "· translation-workflow-gui-v2 · design/plans/analysis · 2026-11-27")
    return s


# ---------------------------------------------------------------- 图 2
def fig2():
    s = SVG(1700, 0, "图 2 · 统一架构：四层加一道门",
            "从上到下是工作区、应用服务、领域核心、私有存储，再往下是引擎网关这道门，门外的流水线不改。")
    s.header("图 2 · 统一架构：四层加一道门",
             "门以内是工作台自己的代码；门以外是流水线，一行不改。五份方案的部件都能在这张图里找到位置。")
    LX, LW = 40, 1090

    def layer(y, title, note, chip_rows, accent, bg, ln):
        s.emit = False                      # 先量一遍：芯片按实际换行行数决定层高
        cy = y + 52
        for items in chip_rows:
            cy = s.chips(LX + 26, cy, items, LW - 52, fill="#fff", stroke=ln, color=INK) + 8
        s.emit = True
        h = cy - 8 - y + 14
        s.rect(LX, y, LW, h, bg, ln, rx=14, sw=1.3)
        s.rect(LX, y + 14, 6, h - 28, accent, None, rx=3)
        s.text(LX + 26, y + 34, title, 17, INK, 700)
        if note:
            assert tw(title, 17) + tw(note, 12.5) < LW - 70, (title, note)
            s.text(LX + LW - 20, y + 34, note, 12.5, MUTED, anchor="end")
        cy = y + 52
        for items in chip_rows:
            cy = s.chips(LX + 26, cy, items, LW - 52, fill="#fff", stroke=ln, color=INK) + 8
        return y + h

    def down(y, span, label=None):
        s.line(LX + LW / 2, y, LX + LW / 2, y + span, MUTED, 1.6, marker="arr-slate")
        if label:
            s.text(LX + LW / 2 + 14, y + span * 0.66, label, 12.5, MUTED)

    b1 = layer(140, "① 工作区 · 浏览器（React + TypeScript + Vite）", "只有这一层给人看",
               [["配对行与句组联动", "编辑器（只挂在聚焦的那一段）", "意见卡", "审校抽屉", "通读模式", "落稿向导", "门禁面板", "作业中心"]],
               BLUE, BLUE_BG, BLUE_LN)
    down(b1, 40, "REST + JSON · SSE 推送 · 写请求带前置版本与幂等键 · OpenAPI 生成前端类型")
    b2 = layer(b1 + 40, "② 应用服务 · FastAPI（单进程，兼管静态文件）", "",
               [["单元读模型组装", "草稿 / 决定 / 批注", "进度投影", "作业与日志", "认证与审计", "缓存失效"]],
               PURPLE, PURPLE_BG, PURPLE_LN)
    down(b2, 40, "纯函数调用，不经过网络")
    b3 = layer(b2 + 40, "③ 领域核心 · 纯 Python", "不认识文件格式，也不认识 HTTP",
               [["段落状态机", "确认有效性", "采纳决定", "失效传播", "质检编排", "落稿作业编排"]],
               AMBER, AMBER_BG, AMBER_LN)
    down(b3, 40, "数据访问接口（SQL 不写进业务代码）")
    b4 = layer(b3 + 40, "④ 私有存储 · SQLite（WAL）", "删掉它，只丢未落稿的草稿",
               [["草稿", "决定", "批注", "作业", "审计", "可重建的读缓存"]],
               TEAL, TEAL_BG, TEAL_LN)
    sy = b4 + 40
    s.line(24, sy, 1660, sy, RED, 1.6, dash="8 6")
    seam_label = "接缝：流水线的格式知识（<u> 标签、[[P####:指纹]]、JSONL 事件）不得越过这条线"
    s.text(LX + LW / 2, sy - 8, seam_label, 13, RED, 600, anchor="middle")
    down(sy + 4, 26, "子进程 · JSON · 固定参数")
    gate = layer(sy + 30, "门 · 引擎网关", "唯一允许接触流水线的代码",
                 [["doctor 版本核对", "读命令", "写命令", "契约测试"],
                  ["读：子进程 · 只调离线函数 · 调引擎自己的切句与指纹 · 按输入文件指纹缓存",
                   "写：固定命令模板 · 净化环境变量 · 路径白名单 · 每个输出根单写者 · 先 dry-run"]],
                 RED, RED_BG, RED_LN)
    down(gate, 32)
    infra = layer(gate + 32, "流水线基础设施 · 3-基础设施/（不改）", "版本 V0.3.2",
                  [["读：review_pipeline", "paragraph_alignment", "sentence_alignment", "ledger_*"],
                   ["写：manual_revision prepare → apply → refresh", "门禁：release_gate",
                    "delivery_format_check", "md2docx"]],
                  MUTED, SLATE_BG, PANEL_LINE)
    down(infra, 32)
    files = layer(infra + 32, "文件", "测试与正式跨用即拒绝",
                  [["6-测试和对比/", "7-成果输出/", "源稿与规范（只读）", "台账"]],
                  MUTED, "#fff", PANEL_LINE)

    # 右栏
    RX, RW = 1160, 500
    cy = s.card(RX, 140, RW, "各方部件的去处", [
        ("来自 glm5.4", BLUE, 700, 14),
        "七项写前检查 · step4 正文写入器（只动改过的段）· 质检规则表 · 环境净化清单 · 写回失败表",
        ("来自 opus5.5", ORANGE, 700, 14),
        "版本绑定与只读降级 · 两条身份路径的适配器 · 落稿并发校验 · 每书读进程（备用优化）",
        ("来自 kimi", PURPLE, 700, 14),
        "命令构造器 · 历史批次四级证据分级 · 综合状态只做投影 · 草稿 / 版本 / 批准分层",
        ("来自 chatgpt", TEAL, 700, 14),
        "租约代次 · 冻结快照发布 · ETag 前置条件 · 验收脚本 A01–A12",
        ("来自 gemini", PINK, 700, 14),
        "命令白名单模板表 · 环境净化清单（删 ANTHROPIC_*、注入批次日期）· 契约负例测试 · 补丁救援卡 · 原书 PDF 按需取页",
    ], accent=INK)
    ey = cy + 20

    def ext_content(draw):
        s.emit = draw
        s.text(RX + 20, ey + 36, "扩展模块 · 后置，但走同一道门", 17, INK, 700)
        eb = s.chips(RX + 20, ey + 56, ["运行中心（step1–4）", "准入与结构修订", "Word 往返",
                                        "AI 补译（人工标记后）", "多人账号与指派", "整卷与全书交付"],
                     RW - 40, fill="#fff", stroke=PANEL_LINE)
        nb = s.para(RX + 20, eb + 14, "核心进入日常使用之后再排期。它们不绕过网关，也不在前端另开一条读路径。",
                    RW - 40, 13, MUTED)
        for head, body in (
            ("为什么后置", "这些模块改变的是「谁来跑、在哪跑」，不改变「人怎么读、怎么判」。"),
            ("可能的例外", "Word 往返。如果外部母语编辑继续在 Word 里改稿，它应排在多人账号之前（待确认）。"),
            ("建议顺序", "Word 往返与 AI 补译（先后视决策）→ 多人账号 → 运行中心 → 准入与结构修订 → 整卷与全书交付。"),
        ):
            s.text(RX + 20, nb + 30, head, 14, INK, 700)
            nb = s.para(RX + 20, nb + 40, body, RW - 40, 13, INK)
        s.emit = True
        return nb

    nb = ext_content(False)
    s.rect(RX, ey, RW, nb + 20 - ey, "#fff", MUTED, rx=14, sw=1.4, dash="7 6")
    ext_content(True)
    gate_top, gate_bottom = sy + 30, gate
    ay = (max(ey, gate_top) + min(nb + 20, gate_bottom)) / 2
    s.path(f"M {RX} {ay} H {LX + LW + 4}", MUTED, 1.8, dash="6 5", marker="arr-slate")
    rules_bottom = s.card(RX, nb + 40, RW, "网关负责执行的硬规则（来自流水线，工作台不另立口径）", [
        "主端点只在用户明示时使用，其余一律走测试端点；没有任何读命令会触达模型。",
        "测试产物写 6-测试和对比/，正式产物写 7-成果输出/，跨用直接拒绝。",
        "永不读取、永不输出 runtime/.env；永不修改权威源文件、规范与术语表。",
        "写之前先备份、先 dry-run；失败时告诉人现在停在哪一步、文件处于什么状态。",
    ], accent=RED)
    assert rules_bottom < files - 12, ("硬规则", rules_bottom, files)
    s.h = files + 96
    s.footer("读与写都隔着一个子进程：流水线用模块级全局保存「当前书」，常驻的网页进程不能直接 import 它去服务多本书。"
             "· 2026-11-27")
    return s


# ---------------------------------------------------------------- 图 3
def fig3():
    s = SVG(1700, 1050, "图 3 · 注意力保护：判断单元与打断阶梯",
            "左侧是三圈判断单元，越靠外越安静；右侧是五级打断阶梯，强度递增、使用递减。每一级都标了取自哪张原型。")
    s.header("图 3 · 注意力保护：判断单元与打断阶梯",
             "聚焦 = 眼前恰好是做下一个判断所需的东西。保护 = 判断从形成到落地，不被挪走、不被打断、不被悄悄作废。")
    # 左：判断单元
    panel(s, 40, 140, 760, 840, "判断单元 · 越靠外越安静")
    s.rect(72, 190, 696, 430, SLATE_BG, PANEL_LINE, rx=16, sw=1.2)
    s.text(92, 220, "第三圈 · 系统与后台 —— 安静地做，做完轻声说", 14, MUTED, 700)
    s.chips(92, 560, ["自动保存", "落稿作业", "体检", "门禁", "导出", "上游变更监视"], 656, fill="#fff",
            stroke=PANEL_LINE, color=MUTED)
    s.rect(152, 250, 536, 280, TEAL_BG, TEAL_LN, rx=16, sw=1.2)
    s.text(172, 280, "第二圈 · 按需上下文 —— 点了才来，Esc 即走", 14, TEAL, 700)
    s.chips(172, 470, ["句组联动", "审前 / 审后", "术语与规定译法", "版本差异", "前后段", "批注线程"], 496,
            fill="#fff", stroke=TEAL_LN, color=INK)
    s.rect(236, 304, 368, 150, "#fffbeb", AMBER_LN, rx=16, sw=1.4)
    s.text(420, 336, "第一圈 · 当前段（常驻）", 15.5, AMBER, 700, anchor="middle")
    s.text(420, 384, "中文原文（只读）  ｜  英文当前稿", 15, INK, 600, anchor="middle")
    s.text(420, 420, "＋ 本段待决事项（意见、术语、批注）", 13.5, INK, anchor="middle")
    s.text(92, 652, "三条判据", 15.5, INK, 700)
    rules = [
        ("相关性", "信息量随未决问题数增长，不随段落总数增长。已确认的段折叠成一行。"),
        ("稳定性", "保存、刷新、折叠、后台完成，都不得移动读者正在看的位置；失效必须说明原因。"),
        ("主动性", "AI 与后台只能提案和作废，不能落笔和放行。文字与状态的每次推进都由人发起。"),
    ]
    ry = 674
    for name, body in rules:
        s.text(92, ry + 18, name, 14, BLUE, 700)
        ry = s.para(160, ry, body, 580, 13.5, INK) + 16
    s.line(92, ry, 748, ry, PANEL_LINE, 1)
    ry += 26
    s.text(92, ry + 6, "试点期要量的四件事", 15.5, INK, 700)
    bottom = s.para(92, ry + 18, "首屏里正文对照区占多少面积；从停在一段到给出结论用几次动作；"
                                 "读者没有预期的滚动位移有几次；没有被解释的状态失效有几次。"
                                 "gemini 方案把「主舞台不低于 60%」写成了原则；五张原型按同一口径量是 42%–55%。",
                    656, 13, MUTED)
    assert bottom < 950, bottom
    # 右：打断阶梯
    panel(s, 830, 140, 830, 840, "打断阶梯 · 强度递增，使用递减", "每一级都取自五张原型里已有的做法")
    s.text(856, 206, "级别与场合", 12.5, MUTED, 700)
    s.text(1040, 206, "强度", 12.5, MUTED, 700)
    s.text(1136, 206, "频率", 12.5, MUTED, 700)
    s.text(1256, 206, "打断什么、怎么做", 12.5, MUTED, 700)
    steps = [
        ("① 行内标注", 1, 5, "始终在场，不打断", "波浪线、下划线、意见角标；悬停即解释", "glm 图例 · opus 术语波浪线",
         "gemini 按 V6 层级配色的下划线"),
        ("② 段内展开", 2, 4, "点开，原位，不跳走", "句级对照表、意见卡、段内操作条", "glm 句级展开 · opus 段内操作条",
         "gemini 被拦补丁一键展开救援"),
        ("③ 侧边抽屉", 3, 3, "点开，Esc 关，背景可滚", "术语、版本历史、笔记", "kimi 块详情 · opus 详情抽屉",
         "gemini Inspector，点词句才唤醒"),
        ("④ 非阻断通知", 4, 2, "后台做完才响", "产物就绪；作业进度原地显示", "kimi Toast · opus「可继续审其他段」",
         "gemini 作业进度与日志走 SSE"),
        ("⑤ 模态框", 5, 1, "只在冲突与不可逆处", "版本冲突三方对比；核定落稿确认", "kimi 冲突模态框 · glm 落稿向导",
         "gemini 外部改动冲突的三方 Diff 弹窗"),
    ]
    ry = 222
    for name, strength, freq, when, what, src1, src2 in steps:
        s.rect(850, ry, 790, 116, "#fff", PANEL_LINE, rx=12, sw=1)
        s.text(866, ry + 28, name, 15.5, INK, 700)
        s.text(866, ry + 53, when, 12.5, MUTED)
        for k, (line, dy) in enumerate(((src1, 0), (src2, 18))):
            assert tw(line, 11) < 370, line      # 不得伸进右边的说明列（x = 1256）
            s.text(866, ry + 82 + dy, line, 11, MUTED, family=MONO)
        for k in range(5):
            on = k < strength
            s.rect(1040 + k * 20, ry + 20, 15, 15, RED if on else "#fff", RED if on else PANEL_LINE, rx=3, sw=1)
            on = k < freq
            s.rect(1136 + k * 20, ry + 20, 15, 15, BLUE if on else "#fff", BLUE if on else PANEL_LINE, rx=3, sw=1)
        s.text(1077, ry + 62, "低 → 高", 12, MUTED, anchor="middle")
        s.text(1173, ry + 62, "高 → 低", 12, MUTED, anchor="middle")
        assert tw(what, 14) < 380, what
        s.text(1256, ry + 38, what, 14, INK, 600)
        ry += 126
    s.rect(850, 858, 790, 104, AMBER_BG, AMBER_LN, rx=12, sw=1)
    s.text(870, 890, "检验法", 14, AMBER, 700)
    s.para(870, 900, "屏幕上任何一个常驻元素，先问它服务于当前这一段的判断吗？不服务的降一级——"
                     "从常驻降为按需，从按需降为通知。", 750, 13.5, INK, weight=600)
    s.footer("左侧三圈回答「眼前该有什么」，右侧五级回答「什么时候可以打断」。两条合起来，才是对注意力的聚焦与保护。· 2026-11-27")
    return s


# ---------------------------------------------------------------- 图 4
def fig4():
    s = SVG(1700, 1130, "图 4 · 一个段落的状态：人推进，系统只作废",
            "合并 glm5.4 的复核状态、opus5.5 的段落状态机和 gemini 的返工分支。蓝色实线只能由人触发，红色虚线由系统触发。")
    s.header("图 4 · 一个段落的状态：人推进，系统只作废",
             "合并 glm5.4 的复核状态、opus5.5 的段落状态机和 gemini 的返工分支。蓝色实线只能由人触发；红色虚线由系统触发，并且必须告诉人为什么。")
    panel(s, 40, 140, 1620, 520, "段落状态机")
    s.text(1636, 178, "蓝实线：人推进   ｜   红虚线：系统作废（并说明原因）", 12.5, MUTED, anchor="end")
    NW, NH = 220, 92
    nodes = {
        "untouched": (80, 230, "未处理", "无草稿、无结论", SLATE_BG, MUTED),
        "working": (400, 230, "处理中", "有草稿、意见未决，或补丁被拦", AMBER_BG, AMBER),
        "confirmed": (800, 230, "已确认", "必决事项清零，绑定英文指纹", GREEN_BG, GREEN),
        "landed": (1200, 230, "已落稿", "写回 step4 并重签证书，只读", BLUE_BG, BLUE),
        "waiting": (400, 480, "等待答复", "疑问挂在句上，段从待办队列挪出", PURPLE_BG, PURPLE),
        "stale": (800, 480, "需重新审校", "上游变了，或返工出了新稿", RED_BG, RED),
    }
    for key, (x, y, name, sub, bg, fg) in nodes.items():
        s.rect(x, y, NW, NH, bg, fg, rx=14, sw=1.8)
        s.text(x + NW / 2, y + 38, name, 18, fg, 700, anchor="middle")
        assert tw(sub, 12.5) < NW - 16, (name, tw(sub, 12.5))
        s.text(x + NW / 2, y + 66, sub, 12.5, INK, anchor="middle")

    def hpath(d, label, lx, ly, anchor="middle"):
        s.path(d, BLUE, 2.2, marker="arr-blue")
        s.text(lx, ly, label, 13, BLUE, 700, anchor=anchor)

    def spath(d, label, lx, ly, anchor="middle"):
        s.path(d, RED, 1.8, dash="7 5", marker="arr-red")
        s.text(lx, ly, label, 12.5, RED, 600, anchor=anchor)

    hpath("M 300 276 H 400", "编辑 / 做决定", 350, 266)
    hpath("M 620 276 H 800", "确认本段 ⌘⏎", 710, 266)
    hpath("M 1020 276 H 1200", "核定落稿（整章）", 1110, 266)
    hpath("M 480 322 V 480", "提疑问", 470, 406, anchor="end")
    hpath("M 580 480 V 322", "得到答复", 530, 406)
    hpath("M 610 322 V 400 H 850 V 480", "登记返工，等新产物", 730, 392)
    hpath("M 910 572 V 620 H 340 V 296 H 400", "人重看后继续", 625, 614)
    spath("M 910 230 V 190 H 510 V 230", "再改正文 → 确认失效", 710, 214)
    spath("M 910 322 V 480", "上游指纹变化", 898, 350, anchor="end")
    spath("M 1310 322 V 360 H 980 V 480", "流水线重跑", 1145, 352)
    # 确认的前置条件（放在右下空白区，用标题点明所属的边）
    s.rect(1080, 392, 540, 208, "#fff", BLUE_LN, rx=12, sw=1)
    s.text(1098, 424, "「确认本段」的前置条件（处理中 → 已确认）", 14, BLUE, 700)
    s.text(1098, 458, "红线意见有决定 · 「不同意」批注有决定", 13.5, INK)
    s.text(1098, 486, "无错误级质检 · 草稿已保存", 13.5, INK)
    s.para(1098, 502, "任一不满足：按钮置灰，并写明缺什么（opus 原型：「1 条意见未决定」）", 504, 13, INK)
    s.para(1098, 546, "代价：一次击键；确认后这一段折叠成一行", 504, 12.5, MUTED)

    # 下左：五个问题
    s.rect(40, 690, 830, 360, "#fff", PANEL_LINE, rx=14, sw=1.2)
    s.text(58, 726, "一眼可答的五个问题（状态不清楚，人就得分心去核实）", 16, INK, 700)
    qs = [
        ("这是谁的文字？", "视图标签「审前 step3 / AI 修订稿 / 当前稿」＋ 稿件状态徽标"),
        ("存了没？", "「草稿已保存 19:52」"),
        ("确认了没？", "段尾「✓ 已确认」，或「1 条意见未决定」"),
        ("落稿、批准了没？", "「已落稿」「已批准稳定稿」徽标"),
        ("这段还差什么？", "「AI 意见 1 · 未决定 ｜ 术语 ⚠2 ｜ 待处理」"),
    ]
    ry = 766
    for i, (q, a) in enumerate(qs):
        if i % 2 == 0:
            s.rect(50, ry - 24, 810, 52, SLATE_BG, None, rx=8)
        s.text(66, ry + 4, q, 14, INK, 700)
        s.text(262, ry + 4, a, 13.5, MUTED, family=MONO)
        assert tw(a, 13.5) < 860 - 262, a
        ry += 54
    assert ry - 54 + 28 < 1040, ry
    # 下右：证据绑定
    s.rect(900, 690, 760, 360, "#fff", PANEL_LINE, rx=14, sw=1.2)
    s.text(920, 726, "确认所绑定的证据", 16, INK, 700)
    s.chips(920, 744, ["结构版本", "源段指纹", "基底输出版本", "英文指纹", "对齐快照"], 720, fill=AMBER_BG,
            stroke=AMBER_LN)
    s.line(1280, 786, 1280, 818, MUTED, 1.6, marker="arr-slate")
    s.text(1294, 808, "任一项变化", 12.5, MUTED)
    s.text(920, 848, "→ 确认失效，并指出是哪一项变了、影响哪些段", 14, RED, 700)
    s.para(920, 866, "manual_revision.py 只认段落级 confirmed，并要求除 confirmed 外的字段原样不动（163–169 行）。"
                     "逐条 AI 意见的采纳情况不在清单里，是工作台自己的证据——是否强制逐条裁决，是产品决定，不是流水线的要求。",
           720, 13, INK)
    s.para(920, 920, "落稿时，工作台只把人的确认结果填进 prepare 生成清单的 confirmed 字段，其余字段原样交回。",
           720, 13, INK)
    s.footer("出处：状态取值合并自 glm5.4 方案 §6.3（pending / accepted / edited / flagged / locked / stale）、opus5.5 原型② C 区和 gemini 方案 §7.1 的返工分支。· 2026-11-27")
    return s


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (
        ("图1-分歧与共识底座.svg", fig1),
        ("图2-统一架构-四层一门.svg", fig2),
        ("图3-注意力保护模型.svg", fig3),
        ("图4-段落状态与证据绑定.svg", fig4),
    ):
        svg = fn()
        (OUT / name).write_text(svg.render(), encoding="utf-8")
        print("wrote", OUT / name, f"{svg.w}x{svg.h}")

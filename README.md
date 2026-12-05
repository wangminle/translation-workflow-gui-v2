# 网页版中英对照翻译编辑工作台（GUI V2）

实现 [开发迭代计划与 WBS](design/plans/2026-11-29-GUI版本开发迭代计划与WBS任务分解.md)
的 **M0–M5（V1.0.0）**：工程底座与引擎网关、只读双栏对照台与批次体检、句组编辑与分级裁决、
受控核定落稿闭环、AI 定点补译与发布门禁、Word/Excel 双向往返与注意力度量。
定位是流水线之后的人工审校工作台：**不重写 step1–step4，不造第二套真相**。

## 已实现能力

- **M0 底座**：FastAPI + SQLite WAL + Pydantic 领域模型；双轨（台账 / 旧批次）只读适配；
  Engine Gateway 白名单子进程、环境变量净化、版本强绑定 V0.3.3、路径/容器/归档守卫、
  全输入 SHA-256 缓存；脱敏双轨夹具与离线测试流水线；CodeMirror 6 探针与评测记录。
- **M1 只读对照台**：批次自动扫描与登记、首页「我的审校计划」、续接上次位置、今日目标；
  五维批次体检与问题直跳；三栏工作区、虚拟滚动、单一滚动条、暖白护眼主题、中英双语界面；
  句组软对齐徽标与五列句级表；颜色+形状高亮与 AI 意见抽屉；Step1→4 版本 Diff 与术语雷达；
  原书 PDF HTTP Range 流式取页；通读/分诊双模式与全批检索。
- **M2 编辑闭环**：CodeMirror 6 单实例编辑器；IndexedDB 300ms + SQLite 800ms 双层草稿；
  乐观锁与 409 三栏冲突合并；红线强制 + 一般意见例外填写制；类型化批注与 parked 停放态；
  逐段确认 / 通读区间确认 / 已确认折叠 / 指纹失效；Q001–Q016 服务端实时质检；
  三候选评分、选定与跨候选借句；被拦补丁三栏救援；七种 L0 预览导出与草稿包 zip。
- **M3 受控落稿**：七项写前硬门禁；编辑期间磁盘变更返回 409 DISK_ARTIFACT_CONFLICT；
  Step4 最小改动写入器（未改段逐字节保留、改段重算 <u>、原子写 + 备份）；
  manual_revision prepare → 回填 → apply → refresh 作业链与 SSE；七步失败恢复；
  落稿后草稿归档、证书复核；网页落稿与手工 CLI 逐字节等价（真实批次验证）。
- **M4 补译与发布**：人工标记后才出现 AI 补译入口；缺口替换 / 单块重跑 / 被拦补丁局部重试；
  使用正式端点必须先开管理员开关、手输确认短语并填理由；迟到结果进「待处理结果区」不覆盖人工稿；
  句组重对齐建议与人工确认；发布门禁三项工具矩阵、FAIL 一键回跳、WARN 逐条签收；
  release_gate approve + 单文件正式 Word 交付（docx 逐块反读、批准失效即时锁死）；
  全局只追加审计面板（哈希链、类别筛选、上下文抽屉）。
- **M5 双向往返与收官**：带原生 w:ins/w:del 修订与 comments.xml 批注的对照 Word 导出；
  外部 Word 导入（中文指纹对行、拆段合并、跨段结构调整申请、逐条接受/改后接受/驳回）；
  审核表 20 列导出与台账 readback / 旧轨 A–J 回读；14 条不变量与验收矩阵；
  1,000 块长章压测、中文名 ZIP UTF-8；本机注意力 8 项埋点与试点体检卡、备份恢复演练。
- **右侧英文栏 Step 1～4 可视化**（[设计方案与 WBS](design/plans/2026-12-05-右侧英文栏Step1-4可视化设计方案与WBS.md)）：
  后端只读装配每一步的历史快照（批次台账 `events.jsonl` 优先、`*.md.step.json` 回退，按块 ID 与候选隔离，
  缺步的旧批次照常工作）；前端五档步骤标签 + 无审阅 / 审阅修订双模式，词级 Diff 归并、四类下划线与纯删除锚点、
  双击差异浮层（可一键切到审阅修订并定位该段）、行内红删绿增与段落调整说明摘要卡；切步骤 / 模式前自动落盘（失败即停、不丢字）；
  `Alt+1～5` / `Alt+V` 快捷键（组字期间不触发）；抽屉「版本演进」升级为全步骤演进链。

## 快速开始

~~~bash
cp config/workbench.example.toml runtime/workbench.toml   # 填本机 pipeline_root
python3 -m pip install -e .                                # fastapi/uvicorn/pydantic
cd src/web && npm install && npm run build && cd ../..
python3 scripts/start_local.py                             # 127.0.0.1:8787 并打开浏览器
~~~

开发模式：

~~~bash
./scripts/dev.sh        # FastAPI 8787 + Vite 5173，均只监听回环地址
~~~

配置项见 config/workbench.example.toml；环境变量 WORKBENCH_PIPELINE_ROOT /
WORKBENCH_OUTPUT_ROOTS / WORKBENCH_DB / WORKBENCH_ALLOW_WRITE 可覆盖。

## 目录

~~~text
src/server/   FastAPI、领域模型、SQLite 仓储、Engine Gateway（唯一跨仓接缝）
  gateway/    bridge_worker.py（流水线 venv 内的只读桥）、runner.py、adapters.py、cache.py
  services/   工作区装配、体检、编辑裁决、质检、预检、Step4 写入、作业链、导出
  routers/    /api/v1/* 与 SSE
src/web/      React 19 + TypeScript + Vite 6 + Tailwind v4 + CodeMirror 6 + Radix Popover
              lib/stepDiff.ts：词级 Diff、长段句对齐加速、下划线分类与意见挂载（纯函数）
tests/        fixtures（合成脱敏双轨）、unit、contract、real（真实流水线，默认 skip）、验收矩阵
docs/         M0 探针与适配记录、M3 等价验证、M4/M5 验收记录、用户手册
scripts/      dev.sh、start_local.py、check.sh、e2e_regression.py、stress_long_chapter.py、
              metrics_report.py、backup_restore_drill.py、gen_openapi_types.sh
runtime/      数据库、备份、导出、缓存、日志（不随仓库版本化）
~~~

## 测试

~~~bash
python3 -m pytest                      # 离线套件（真实流水线默认跳过）
cd src/web && npm test                 # 前端 Vitest（171 项：含步骤 Diff、配色对比度、页面级落盘保护与定位）
WORKBENCH_REAL_PIPELINE=1 python3 -m pytest tests/real -q -m real_pipeline
                                       # 真实流水线：金样本、双轨同构、逐字节等价、门禁
./scripts/check.sh                     # 本地 CI 等价物：pytest + Vitest + tsc
./scripts/check.sh --e2e               # 追加浏览器端到端（一次性实例，需本机 Chrome；含五档切换、
                                       #   差异浮层与定位、切换前落盘 / 409 阻断、快捷键、1000 块长章切换、
                                       #   双皮肤 × 双语 × 窄屏截图）
python3 scripts/stress_long_chapter.py # 1,000 块长章首屏/滚动/内存压测
~~~

真实测试需要本机存在 translation-workflow-20260623（V0.3.3）及对应批次；测试只在临时副本
与临时输出容器内执行，生产批次与生产台账前后 SHA-256 零变化。测试入口与统计见
[docs/M0-引擎适配勘察记录.md](docs/M0-引擎适配勘察记录.md)、
[docs/M3-落稿等价验证.md](docs/M3-落稿等价验证.md)。

## 安全边界

- 默认仅监听 127.0.0.1；写操作统一经 Engine Gateway 白名单子进程，严禁 shell=True。
- 对 translation-workflow-20260623 零侵入：只调用其公开离线函数与 CLI；不直接写 events.jsonl。
- ANTHROPIC_* 等密钥永不进入子进程环境、日志与响应；测试批次强制隔离 .ledger。
- 归档批次（_archive / SHA256SUMS.txt）、版本不符、路径越界一律只读或 403。
- AI 作业默认走测试端点与隔离台账；正式端点需管理员开关 + 手输确认短语 + 理由，全程审计。
- 生产写入默认锁定：`allow_production_write=false`；即便打开，正式批次落稿/回滚/刷新/发布
  仍须在界面手输确认短语、填写理由并领取有时限的解锁。
- 注意力埋点只写本机 SQLite 与 runtime/logs/metrics.jsonl；`metrics_enabled=false` 时零事件。
- 审计行同时写 SQLite 哈希链与 `runtime/audit/<date>.jsonl` 镜像；真相条提示断链或镜像不一致。

## 已知范围

- `0.2.2` 是当前应用版本（在 `0.2.1` 的双皮肤、语言/主题开关之上，把顶栏版本信息重构为「版本铭牌」：GUI 版本与引擎版本并列展示并区分引擎激活/只读状态；工作区底部真相条改为全局状态栏插槽，跨页保持一致）；M4/M5 代码已落地，但正式版仍待真实批次批准闭环、跨浏览器与真人试用签收。见 [M4/M5 验收记录](docs/M4-M5-验收记录.md)。M6 局域网多人协作不属于本版。
- M3.5 补强批 `3.8`–`3.13` 已完成：生产写入闸门、延迟基线、待核验对齐预检、度量埋点、
  check/不变量收敛、审计只追加与镜像。延迟实测见
  [docs/延迟基线记录.md](docs/延迟基线记录.md)（6 项全部在预算内，暂不引入常驻 worker）。
- 浏览器 E2E 目前跑本机 Chrome；Edge / Safari 的桌面核心路径仍按人工验收（见
  [tests/acceptance-matrix.md](tests/acceptance-matrix.md) 第四节）。
- PDF 查看使用浏览器原生 Range 渲染，未引入 PDF.js 依赖；功能等价于按页取流。
- 前端主包约 1.20MB（gzip 391KB，含步骤可视化的词级 Diff 与差异浮层），后续可按路由拆包。
- 右侧英文栏能看到的步骤取决于批次：带台账的批次有 Step 1～4，只有 Step 3 / 4 的旧批次会把 Step 1 / 2 标签置灰，
  Step 4 永远等于磁盘上的当前稿。步骤可视化新增了前端依赖 `@radix-ui/react-popover`，已部署的实例需要重新构建才会生效。

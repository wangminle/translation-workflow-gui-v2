# 网页版中英对照翻译编辑工作台（GUI V2）

实现 [开发迭代计划与 WBS](design/plans/2026-11-29-GUI版本开发迭代计划与WBS任务分解.md)
的 **M0–M3**：工程底座与引擎网关、只读双栏对照台与批次体检、句组编辑与分级裁决、
受控核定落稿闭环。定位是流水线之后的人工审校工作台：**不重写 step1–step4，不造第二套真相**。

## 已实现能力

- **M0 底座**：FastAPI + SQLite WAL + Pydantic 领域模型；双轨（台账 / 旧批次）只读适配；
  Engine Gateway 白名单子进程、环境变量净化、版本强绑定 V0.3.2、路径/容器/归档守卫、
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
src/web/      React 19 + TypeScript + Vite 6 + Tailwind v4 + CodeMirror 6
tests/        fixtures（合成脱敏双轨）、unit、contract、real（真实流水线，默认 skip）
docs/         M0 探针与适配记录、M3 等价验证、用户手册
scripts/      dev.sh、start_local.py、gen_openapi_types.sh、探针脚本
runtime/      数据库、备份、导出、缓存、日志（不随仓库版本化）
~~~

## 测试

~~~bash
python3 -m pytest                      # 离线套件（130 项收集，6 项真实流水线默认跳过）
cd src/web && npm test                 # 前端 Vitest（27 项）
WORKBENCH_REAL_PIPELINE=1 python3 -m pytest tests/real -q -m real_pipeline
                                       # 真实流水线 6 项：金样本、双轨同构、逐字节等价
~~~

真实测试需要本机存在 translation-workflow-20260623（V0.3.2）及对应批次；测试只在临时副本
与临时输出容器内执行，生产批次与生产台账前后 SHA-256 零变化。测试入口与统计见
[docs/M0-引擎适配勘察记录.md](docs/M0-引擎适配勘察记录.md)、
[docs/M3-落稿等价验证.md](docs/M3-落稿等价验证.md)。

## 安全边界

- 默认仅监听 127.0.0.1；写操作统一经 Engine Gateway 白名单子进程，严禁 shell=True。
- 对 translation-workflow-20260623 零侵入：只调用其公开离线函数与 CLI；不直接写 events.jsonl。
- ANTHROPIC_* 等密钥永不进入子进程环境、日志与响应；测试批次强制隔离 .ledger。
- 归档批次（_archive / SHA256SUMS.txt）、版本不符、路径越界一律只读或 403。

## 已知范围

- 本仓库交付到 M3；M4（AI 定点补译、发布门禁、正式交付）与 M5/M6 不在本次范围。
- 句组级编辑目前以整段编辑 + 句数变化「待核验」标记实现；真正的单句组编辑与语义重切句
  留在 M4.3 的单段重对齐辅助作业。
- PDF 查看使用浏览器原生 Range 渲染，未引入 PDF.js 依赖；功能等价于按页取流。
- 前端主包约 1.06MB（gzip 351KB），后续可按路由拆包。

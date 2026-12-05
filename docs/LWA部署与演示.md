# LWA 部署与演示

- 日期：2026-12-01
- 应用版本：`0.2.2`（2026-12-05 重新部署顶栏版本铭牌与全局状态栏，流水线绑定同步升至 `V0.3.3`；同日 12:46 整体复部署，上线右侧英文栏 Step 1～4 可视化与评审修复，版本号未变，见 6.11；历史实例记录见第 6 节，以 `/api/v1/health` 返回为准）
- 当前部署：**仅保留可写演示实例 `m5`**（生产只读实例 `lwa-source` 已按指示移除）
  - 实例：`m5`（LWA 显示名“翻译工作台（M5 可写演示）”）
  - 别名 / 地址：`https://<LAN-IP>:8443/translation-workbench-demo/`
  - 端口：`18017`
- 形态：LWA `python` / `docker-compose` / `backend-container`
- 本机实测：`https://10.180.106.155:8443/translation-workbench-demo/`

## 1. 部署结构

| 组件 | 位置 | 说明 |
| :--- | :--- | :--- |
| 前端 | 镜像内 `/app/src/web/dist` | `hostBuild` 在 LWA `current/` 构建，`VITE_BASE` 按当前别名派生（演示实例为 `/translation-workbench-demo/`） |
| 后端 | `uvicorn main:app` | `main.py` 把 `src` 加入 `sys.path`，不依赖 PYTHONPATH 注入 |
| 流水线 | 宿主仓库 → 容器 `/pipeline` | 只读模式 `:ro`；可写演示 `:rw` |
| 工作台数据 | LWA `apps/<实例>/data` → `/app/runtime/data` | 两个实例各用一份 SQLite、装配缓存（`cache/assembled`）、导出、备份、日志 |
| 配置 | `config/workbench.lwa.toml` / `config/workbench.lwa.demo.toml` | 由 `WORKBENCH_CONFIG` 选择，均显式设置 `runtime_dir = "runtime/data"` |

容器内不使用流水线的 macOS `.venv`：`pipeline_python` 指向镜像自带的
`/usr/local/bin/python`，依赖由根目录 `requirements.txt` 安装（与
`3-基础设施/requirements.txt` 同步维护）。只读模式据此把引擎标记为
`allow_write=false`，读取链路全部正常。

## 2. 当前实例：可写演示（仅测试目录，`m5`）

```bash
python3 scripts/deploy_lwa.py --mode test-write --instance m5 \
    --alias translation-workbench-demo --name "翻译工作台（M5 可写演示）"
```

- 配置：`config/workbench.lwa.demo.toml`
- 流水线：`:rw`
- 输出根：仅 `6-测试和对比`
- 效果：生产目录不会出现在工作区列表；未归档的测试批次可编辑、确认、提交，
  发布门禁、Word/Excel 往返、注意力度量与审计镜像全部可用。
- 首次导入时 LWA 会按显示名称推导实例 ID（本次为 `m5`）；脚本会按别名找回
  实际目录，后续更新用同一个 `--instance m5` 即可。
- 新建实例首次部署时脚本会执行 `lwa rebuild`：`restart` 不会执行 hostBuild，
  镜像里没有前端 `dist`，别名首页会 404。
- 演示批次：`6-测试和对比/20261130-M5完整形态演示`，由
  `20261120-生命无常-清单修复验证` 复制并移除 `SHA256SUMS.txt` 得到；
  15 块、31 条意见、含 `.ledger` 证据，可直接演练草稿、确认、预检与导出。
  其余带 `SHA256SUMS.txt` 的测试批次仍按归档只读。
- 新建演示批次时保持同一规则：复制到 `6-测试和对比/` 下、不要放
  `SHA256SUMS.txt`，且不要指向 `7-成果输出/`。

生产只读实例 `lwa-source` 已按指示删除（含磁盘文件），主别名
`/translation-workbench/` 同时下线；当前唯一入口是上面的
`/translation-workbench-demo/`。`config/workbench.lwa.toml` 与
`--mode readonly` 仍保留，需要时可重新部署一个只读实例。

## 3. 日常更新

```bash
python3 scripts/deploy_lwa.py --mode test-write --instance m5 \
    --alias translation-workbench-demo --name "翻译工作台（M5 可写演示）"
```

脚本依次执行：暂存干净源码 → `lwa import --update` → 回填 manifest 的
SQLite 挂载与资源档位 → 写 `docker/.env.local` → 配置 `hostBuild` 与
`extraVolume` → `lwa restart`。

**不要绕过脚本直接 `lwa import --update`**：扫描器会把 `hasDatabase` /
`database` 重置为未识别状态，导致 `data/` 不再挂载、SQLite 落进容器层。
脚本每次都会重新写回这两个字段。

源码暂存只复制 `main.py`、`requirements.txt`、`pyproject.toml`、`config/`、
`src/server/`、`src/web/`，排除 `runtime/`（含本地草稿库）、`tests/`、
`node_modules`、`dist`、缓存。直接导入工作目录会把本地 SQLite 打进镜像。

## 4. 运维命令

```bash
lwa status m5
lwa logs m5
lwa restart m5
lwa rebuild m5          # 改了 hostBuild / 前端源码后
lwa stop m5
lwa start m5
lwa access review m5
```

- 构建日志：`…/runtime/apps/m5/logs/build.log`
- 运行日志：`…/runtime/apps/m5/logs/run.log`
- 健康检查：`curl http://127.0.0.1:18017/api/v1/health`
- 数据目录：`…/runtime/apps/m5/data/`

## 5. 已知边界

- **只走别名**：前端按 `/translation-workbench-demo/` 构建，直连 `:18017`
  时 HTML 能返回但 `/assets` 会 404。
- **没有应用级认证**：LWA 的 token 只管管理面，不管业务实例；局域网内
  能打开别名的人就能读写工作台允许的范围。只读模式下生产不可写，但内容
  可见。对外演示前应确认网络范围。
- **流水线路径固定**：默认
  `/Users/fenix-macmini/Documents/VSCode/4-Paperwork/1-批量文字编辑和翻译/20260623-英文翻译第1—4卷/translation-workflow-20260623`，
  迁移后用 `--pipeline` 指定。
- **资源档位**：`medium`（1g / 1.5 CPU）。pipeline bridge 子进程会导入
  openpyxl、anthropic、PyMuPDF 等；如后续批次更大，可在
  `scripts/deploy_lwa.py` 调整 `resourceLimits`。
- **别名证书**：LWA 使用工作区自签 CA；首次用浏览器访问需要信任该 CA，
  `curl` 验证可加 `-k`。

## 6. 本次验证

### 6.1 只读部署（2026-11-30 18:55，0.1.24）

- 别名首页返回构建后的 HTML，资源路径为 `/translation-workbench/assets/...`
- `/api/v1/health`：应用版本 `0.1.24`、`available=true`、流水线 `V0.3.2`、
  `readonly=true`、关键模块全部 `ok`、`db.ok=true`
- 工作区列表返回 10 个生产批次；生产写入闸门为管理员关闭、未解锁
- 深链 `/translation-workbench/w/<wid>` 首次打开和刷新均正常渲染
- 无头 Chrome：无 console error、无 4xx/5xx 资源请求

### 6.2 可写演示部署（2026-11-30 19:38，0.1.24，实例 `m5`）

- `/api/v1/health`：`write_allowed=true`、`engine.readonly=false`、`db.ok=true`
- 工作区列表只含 4 个测试批次；`20261130-M5完整形态演示` 为 `readonly=false`，
  其余 3 个归档批次保持只读
- 草稿写入：`PUT .../drafts/U15-P0002` 返回 `rev=1`，列表可读回
- 预检：`POST .../commit/preflight` 正常返回，`archive` 检查为「批次可写」，
  `coverage` 按 15 块未确认与 17 条红线未决如实阻断
- 发布门禁：`release/targets` 返回 `batch_kind=test` 与卷二目标
- Word 往返：`POST .../exchange/word/export` 生成 47 KB 校对稿（4 处增删、15 行）
- 注意力度量：`/attention/report` 8 项指标可读，体检卡有样本
- 审计：`/audit/integrity` 链完整，JSONL 镜像 `ok=true`

### 6.3 最终状态：仅保留可写演示（2026-11-30 19:52）

- `m5`（`translation-workbench-demo`，18017）：`write_allowed=true`、
  `engine.readonly=false`，仅 4 个测试批次；`20261130-M5完整形态演示`
  可写，其余归档批次只读。首页 200，JS 资源 200。
- `lwa-source` 已按指示 `lwa remove --purge --force`（含磁盘文件），
  主别名 `/translation-workbench/` 同步下线；生产书稿未改动。
- 新实例首次部署只做 `restart` 不会执行 hostBuild，镜像内缺 `dist`，
  别名首页会 404；已补 `hostBuildPending` + `lwa rebuild`，脚本对首次导入
  自动走 `rebuild`，并新增单测覆盖。
- 旧生产深链（如 `/w/b24dbf8bbee9b7d7f67d`）现在会返回 404：该批次不在
  可写演示实例的输出根内，属于部署边界而不是数据丢失。

### 6.4 容器性能调优与复验（2026-11-30 20:15，实例 `m5`）

- 针对 LWA 容器（`1.5 CPU` + `virtiofs`）冷启动慢的问题，已启用只读常驻桥接 worker 池（R-01 按书/批次隔离）、装配 singleflight 去重、7 天持久化 `AssemblyCache`（落盘 `/app/runtime/data/cache/assembled`）、`proposals` / `release/status` 零冗余快路径及 SSE 安全的 GZip 压缩；
- 重新执行 `deploy_lwa.py --no-restart` + `lwa rebuild m5` 后冷态实测：JS 传输体积 `1.15 MB → 372 KB`、`release/status` `~8–10 s → 9.0 ms`、`proposals` `~1.7 s → 17.5 ms`、未缓存新章 `972–1,717 ms → 60–82 ms`、62 单元冷体检 `31.3 s → 3.3 s`（传输体积 `756 KB → 24.5 KB`），容器内存 `119.1 MiB / 1 GiB`。详细对照见 [延迟基线记录](延迟基线记录.md) 第 6 节。

### 6.5 缺陷修复重新部署（2026-12-01 13:53，实例 `m5`）

- 按第 2 节命令重新部署，LWA 决策为 `full_rebuild`，容器启动无失败；部署文件与工作区 SHA-256 逐文件一致（`middleware.py`、`app.py`、`gateway/cache.py`、`gateway/runner.py`、`services/workspaces.py`）。
- `/api/v1/health`：`status=ok`、应用版本 `0.1.24`、引擎 `V0.3.2` 可写、`db.ok=true`；别名首页 200，主 JS 仍返回 `content-encoding: gzip`。
- 原书 PDF：带 `Accept-Encoding: gzip` 请求返回 200、`content-length: 10292908`、无 `content-encoding`；`Range: bytes=0-1023` 返回 206、`content-range: bytes 0-1023/10292908`、`content-length: 1024`。整本 PDF 不再被压缩，Range 语义恢复。
- 大 JSON：demo 单元 `workspace` 响应 identity 为 113,472 B，gzip 为 21,316 B，带 `vary: Accept-Encoding`。
- 无头 Chrome：demo 章节 10 个块正常渲染，「原书参照」可打开，控制台 0 错误、0 个 ≥400 响应。
- 容器内常驻桥接进程 2 个；装配缓存目录 40 个文件 3.2 MB（启动清理只删除超过 7 天的条目，旧键文件到期回收）。

### 6.6 0.2.0 重新部署（2026-12-01 15:19，实例 `m5`）

- 应用版本升到 `0.2.0`（第四轮评审 BUG-127～135 的 9 项修复）；按第 2 节命令重新部署，`compose_build` 与启动均成功，部署文件与工作区逐文件 SHA-256 一致（`src/server/`、`pyproject.toml`、`src/web/package.json`）。
- 最终源码含独立复核补充：`lease`/`validate_refresh` 写前门禁固定走一次性子进程（WBS R-05），常驻进程书目重载增加绑定书目丢失保护；压缩响应把强 `ETag` 降级为弱校验器；获取常驻进程的耗时计入超时预算，单次管道写不超过 512 B；显式换别名按 `configure --no-follow-alias-base` → `rebuild` → `alias set` → 恢复跟随 执行。
- `/api/v1/health`：`status=ok`、`version=0.2.0`、引擎 `V0.3.2` 可写（8 个模块全 `ok`）、`db.ok=true`。
- 静态资源（主 JS 1,150,766 B）：带 `Accept-Encoding: gzip` 返回 200、无 `content-encoding`、`accept-ranges: bytes`、强 `ETag`；`Range: bytes=0-99` 携带匹配 `If-Range` 返回 206、`content-range: bytes 0-99/1150766`、同一未压缩表示与同一 ETag。静态 JS 不再 gzip 是 BUG-132 的既定取舍（见第 4 节运维说明与性能指南）。
- 大 JSON：demo 单元 `workspace` identity 34,456 B、gzip 6,742 B、`vary: Accept-Encoding, Origin`；`Accept-Encoding: gzip;q=0, identity;q=1` 返回 identity（BUG-133）。
- 原书 PDF：带 gzip 请求返回 200、`content-length: 10292908`、无 `content-encoding`；`Range: bytes=0-1023` 返回 206、`content-range: bytes 0-1023/10292908`、`content-length: 1024`。
- 容器日志无 traceback；上述请求全部 200/206。

### 6.7 残留加固重新部署（2026-12-01 15:24，实例 `m5`）

- 针对独立复核列出的 5 项非阻断残留：`gateway.books()` 的 300s 缓存改为书目 TOML 指纹
  （主 TOML 与每书覆盖目录的 `mtime_ns`/`size`）变化即失效；装配缓存已直接扫描覆盖目录
  TOML，不再依赖 `config_files` 是否已包含新文件；`_get_worker` 的排队/创建耗时从本次预算
  中扣减；`deploy_lwa.py` 省略 `--alias` 时按同源暂存目录 + 同挂载模式找回唯一派生实例。
  静态 JS/CSS 不 gzip 仍是 BUG-132 的既定取舍（`Accept-Ranges` 与强校验器优先）。
- 本次刻意用 `--instance lwa-demo` 且不传 `--alias` 重新部署，验证残留修复：脚本识别出
  唯一同源候选并回落到 `m5` 按更新处理，未再尝试新建，别名保持
  `/translation-workbench-demo/`。
- `/api/v1/health`：`status=ok`、`version=0.2.0`、引擎 `V0.3.2` 可写、`db.ok=true`；
  `/api/v1/config` 的书目列表返回 6 本（`fofa-buuyi`、`fofa-cluster`、`fofa-cluster2`、
  `fofa`、`kuaile`、`yonghao`）。
- 部署的 `src/server/gateway/runner.py`、`gateway/bridge_worker.py`、`services/workspaces.py`、
  `middleware.py`、`app.py` 与工作区 SHA-256 逐文件一致；容器日志无 traceback。
- 回归：`tests/unit/test_review_round4.py` 增至 26 项（书目指纹缓存失效、省略别名复用
  唯一派生实例、多候选不猜，以及拿锁瞬间超时、PIPE_BUF 写分块、派生失败清理三项边界补测）；
  离线全量 284 passed / 13 skipped。

### 6.8 LWA 验证告警消除（2026-12-01 15:46，实例 `m5`）

- **现象**：每次部署/重启都显示 `RUNNING（验证有警告）`，manifest 的
  `verificationSummary` 为 `degraded`：`optionalWarnings` 是「可选探针 /health 未计入
  API 证据」「能力证据未覆盖：api」，`probeNotes` 是「/health 返回 HTML（疑似 SPA 兜底
  或缺少路由前缀）」，`observedCapabilities` 只有 `ui`。
- **根因**：LWA 从源码发现 `GET /health` 作为可选能力探针，但应用此前只提供
  `/api/v1/health`；根路径 `/health` 落到 SPA 兜底路由，返回 `index.html`。平台规定
  HTML 响应不算 API 能力证据，于是实例验证长期降级。`lwa access review` 对 m5 本身的
  结论是 `ok`，`portDirectBlank` 只是「按别名构建、端口直达白屏」的已知边界，不是告警。
- **修复**：`src/server/app.py` 在 SPA 兜底路由之前注册轻量 `GET /health`，返回
  `{"status":"ok","version":"0.2.0"}`（`application/json`）；完整就绪信息
  （引擎/数据库/写权限）仍走 `/api/v1/health`，探针不触发昂贵的引擎体检。
- **复验**：重新部署后启动状态为 `RUNNING`（不再带「验证有警告」）；
  `verificationSummary.overallStatus=passed`、`optionalWarnings=[]`、
  `observedCapabilities=["api","ui"]`；`curl :18017/health` 返回 200 JSON，
  别名入口 `/translation-workbench-demo/health` 同样 200 JSON；`/api/v1/health`
  仍为 `version=0.2.0`、引擎 V0.3.2 可写、`db.ok=true`；容器日志无 traceback。
- **部署日志里的 A.R01**：`未确认应用消费 DATABASE_URL，跳过自动注入` 是 LWA 对
  SQLite 实例的保护性提示——本项目用 `runtime/data/workbench.db`，不读取
  `DATABASE_URL`，平台按设计不注入，不影响运行；不应为了消掉这行而伪造消费信号。

### 6.9 0.2.1 双皮肤与页面版本号（2026-12-03 16:23，实例 `m5`）

- 版本号统一升到 `0.2.1`：`src/server/__init__.py`、`pyproject.toml`、
  `src/web/package.json`、`src/web/package-lock.json`。
- 顶栏在引擎徽标左侧显示应用版本 `v0.2.1`，数据取自 `/api/v1/health` 的
  `version` 字段，不写死在前端；引擎徽标继续表示流水线版本 `V0.3.2`，两者不再混淆。
- 重新部署后 `/api/v1/health` 返回 `status=ok`、`version=0.2.1`、引擎 `V0.3.2`
  可写、`db.ok=true`；`verificationSummary=passed`，启动状态 `RUNNING`。
- Chrome 实测顶栏显示 `v0.2.1`；语言双段开关（中文高亮，切换后 English 高亮）与
  太阳/月亮主题图标在两套皮肤下均正常；560px 窄屏顶栏不横向溢出。
- 部署的 `App.tsx`、`i18n.ts`、`theme.css`、`package.json` 与工作区 SHA-256
  逐文件一致；容器日志无 traceback。

### 6.10 0.2.2 版本铭牌与全局状态栏部署（2026-12-05 01:19，实例 `m5`）

- 应用版本 `0.2.2`：顶栏版本信息重构为「版本」铭牌（引擎与 GUI 两个独立子栏），
  工作区底部真相条迁入全站底部状态栏插槽；按第 2 节命令部署。
- 首次部署时发现上游流水线已升至 `V0.3.3`（流水线仓 2026-12-04 提交
  `822084d`），而工作台绑定仍为 `V0.3.2`，引擎按设计降级只读
  （`write_allowed=false`，原因「流水线版本 V0.3.3 与绑定版本 V0.3.2 不一致」）。
  经用户确认，将绑定统一升至 `V0.3.3`：`config/workbench.lwa.demo.toml`、
  `config/workbench.lwa.toml`、`config/workbench.example.toml`、
  `src/server/config.py` 的 `DEFAULT_PIPELINE_VERSION` 与 `tests/real/_support.py`；
  `tests/contract/test_review_fixes.py` 的假引擎版本改为取自
  `settings.pipeline_version`。重新部署后恢复可写。
- 验收：`/api/v1/health` 返回 `status=ok`、`version=0.2.2`、`write_allowed=true`、
  `db.ok=true`，引擎 `V0.3.3`（`expected` 相同、`readonly=false`）；根 `/health`
  与别名 `/translation-workbench-demo/health` 均 200 JSON；别名首页 200，
  `assets/index-BFAaYxBA.js` 200（1,163,917 B）；工作区列表 4 个测试批次，
  演示批次可写、其余归档只读；无头 Chrome 版本铭牌
  `aria-label="版本（引擎：0.3.3；GUI：0.2.2）"`；容器日志无 traceback，
  实例 `RUNNING`。
- 部署文件与工作区 SHA-256 逐文件一致：`pyproject.toml`、
  `src/server/__init__.py`、`src/server/config.py`、
  `config/workbench.lwa.demo.toml`、`src/web/package.json`、`App.tsx`、
  `StatusBar.tsx`、`VersionPlate.tsx`、`theme.css`、`i18n.ts`。
- 回归：离线 `pytest 285`、`vitest 69`、`tsc` 全部通过；`check.sh --real`
  真实流水线用例 13 项通过（58.11s，临时副本），确认 V0.3.3 绑定兼容。

### 6.11 整体复部署：右侧英文栏 Step 1～4 可视化与评审修复（2026-12-05 12:46，实例 `m5`）

- 范围：工作区全部未提交改动一次上线——右侧英文栏 Step 1～4 与审阅成品可视化
  （吸顶控制条、差异浮层、无审阅 / 审阅修订双模式预览、切换前落盘与定位、抽屉
  版本演进、Alt+1～5 / Alt+V 快捷键）、评审反馈修复 BUG-156～165、英文工具栏
  窄屏溢出修复 BUG-166。应用版本仍为 `0.2.2`（本次未改版本号），流水线绑定 `V0.3.3`。
- 部署前：工作区在 12:37 被另一会话修改（BUG-166），等源码稳定后重跑
  `./scripts/check.sh --real --e2e --openapi --ledger`，退出码 0（pytest 312、
  vitest 25 文件 171 项、`tsc`、真实流水线 17 项、浏览器 24 场景、OpenAPI 零漂移、
  台账检查）；对将要部署的 142 个文件先记 SHA-256 清单，闸门前后一致。
- 命令：`python3 scripts/deploy_lwa.py --mode test-write --instance m5 --alias
  translation-workbench-demo --name "翻译工作台（M5 可写演示）" --workspace <runtime>
  --no-restart`，再 `lwa --workspace <runtime> rebuild m5`。源码指纹
  `f54a9c6b3706 → 7d89cf5a5703`，构建 #303 / #304（上一版 #302 保留，
  `lwa rollback m5 --to 302` 可回滚）；全流程约 25 秒，其中宿主预构建 12.66 秒
  （`npm ci` 303 个包，vite 1781 个模块）。
- 产物：`assets/index-DU2Trr0V.js`（1,205,319 B）、`assets/index-C-C3kqIo.css`
  （87,686 B），别名下均 200；别名首页 200；根 `/health` 与别名
  `/translation-workbench-demo/health` 均 200 JSON。
- `/api/v1/health`：`status=ok`、`version=0.2.2`、`write_allowed=true`、`db.ok=true`，
  引擎 `V0.3.3`（`expected` 相同、`readonly=false`，8 个模块全 `ok`）；LWA 验证
  `overallStatus=passed`、`observedCapabilities=["api","ui"]`，实例 `RUNNING`。
- 后端新字段已生效：演示章节 `卷二/生命无常` 的 `workspace` 响应带
  `available_steps=["step1","step2","step3","step4"]`、`step_notes`、`step_sources`。
- 部署一致性：暂存目录、`apps/m5/current/` 与工作区的 142 个源码文件 SHA-256
  逐文件一致（`current/` 只多出宿主构建的 `src/web/dist`）；容器日志启动正常、
  无 traceback。
- 无头 Chrome 经别名实测（只读操作）：版本铭牌「版本（引擎：0.3.3；GUI：0.2.2）」；
  控制条默认停在「审阅成品」，五档标签 Step 1～4 / 审阅成品；Step 4 无审阅预览
  27 处下划线、1 个删除锚点，浮层标题「Step 3 → Step 4 差异与修改意见」；审阅修订
  删除块 21 / 新增块 24、摘要卡 9 张；英文界面标签 Step 1～4 / Final、浮层标题
  「Step 3 → Step 4: changes and opinions」；1000px 中英文横向溢出均为 0px
  （英文工具栏操作组右缘 988px），980px 单列主区 980px / 控制条 980px、溢出 0px；
  console error 0、page error 0、≥400 响应 0。
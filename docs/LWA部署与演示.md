# LWA 部署与演示

- 日期：2026-11-30
- 应用版本：`0.1.18`（本节记录当时的部署实例；当前代码版本为 `0.1.24`，重新部署后以 `/api/v1/health` 返回为准）
- 实例：`lwa-source`（名称“翻译工作台（只读演示）”）
- 形态：LWA `python` / `docker-compose` / `backend-container`
- 别名入口：`https://<LAN-IP>:8443/translation-workbench/`
- 直连端口：`http://<LAN-IP>:18016`（仅供排障；前端资源按别名构建）
- 本机实测：`https://10.180.106.155:8443/translation-workbench/`

## 1. 部署结构

| 组件 | 位置 | 说明 |
| :--- | :--- | :--- |
| 前端 | 镜像内 `/app/src/web/dist` | `hostBuild` 在 LWA `current/` 用 `VITE_BASE=/translation-workbench/` 构建 |
| 后端 | `uvicorn main:app` | `main.py` 把 `src` 加入 `sys.path`，不依赖 PYTHONPATH 注入 |
| 流水线 | 宿主仓库 → 容器 `/pipeline` | 只读模式 `:ro`；可写演示 `:rw` |
| 工作台数据 | LWA `apps/lwa-source/data` → `/app/runtime/data` | SQLite、导出、备份、日志 |
| 配置 | `config/workbench.lwa.toml` / `config/workbench.lwa.demo.toml` | 由 `WORKBENCH_CONFIG` 选择 |

容器内不使用流水线的 macOS `.venv`：`pipeline_python` 指向镜像自带的
`/usr/local/bin/python`，依赖由根目录 `requirements.txt` 安装（与
`3-基础设施/requirements.txt` 同步维护）。只读模式据此把引擎标记为
`allow_write=false`，读取链路全部正常。

## 2. 两种模式

### 只读（默认，当前已部署）

- 配置：`config/workbench.lwa.toml`
- 流水线：`:ro`
- 输出根：`7-成果输出` + `6-测试和对比`
- 生产写入闸门：`allow_production_write=false`，正式批次不提供写入入口
- 效果：可浏览全部真实生产批次、意见、对照与导出；提交/回写被服务端拒绝。

### 可写演示（仅测试目录）

```bash
python3 scripts/deploy_lwa.py --mode test-write
```

- 配置：`config/workbench.lwa.demo.toml`
- 流水线：`:rw`
- 输出根：仅 `6-测试和对比`
- 效果：生产目录不会出现在工作区列表；未归档的测试批次可编辑、确认、提交。
- 当前机器上可扫描到 step4 的 3 个测试批次都带 `SHA256SUMS.txt`，因此
  该模式下目前仍全部只读。要演示写链路，需新建一个不带归档标记的测试
  批次，或经确认后解除某个测试批次的归档。

切回只读：

```bash
python3 scripts/deploy_lwa.py --mode readonly
```

## 3. 日常更新

```bash
python3 scripts/deploy_lwa.py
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
lwa status lwa-source
lwa logs lwa-source
lwa restart lwa-source
lwa stop lwa-source
lwa start lwa-source
lwa access review lwa-source
```

- 构建日志：`…/runtime/apps/lwa-source/logs/build.log`
- 运行日志：`…/runtime/apps/lwa-source/logs/run.log`
- 健康检查：`curl http://127.0.0.1:18016/api/v1/health`
- 数据目录：`…/runtime/apps/lwa-source/data/`

## 5. 已知边界

- **只走别名**：前端按 `/translation-workbench/` 构建，直连 `:18016`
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

- 别名首页返回构建后的 HTML，资源路径为 `/translation-workbench/assets/...`
- `/api/v1/health`：应用版本 `0.1.18`、`available=true`、流水线 `V0.3.2`、
  `readonly=true`、关键模块全部 `ok`、`db.ok=true`
- 工作区列表返回真实批次与统计
- 深链 `/translation-workbench/w/<wid>` 首次打开和刷新均正常渲染
- 无头 Chrome：无 console error、无 4xx/5xx 资源请求
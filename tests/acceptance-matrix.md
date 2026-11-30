# 验收矩阵（WBS 3.12 → 5.4 的唯一验收清单）

合并两份来源的必测场景，逐条注明 V1 的适用范围、已有证据与签收缺口。

- 来源一：ChatGPT 方案 §12.1 的 A01–A12（`design/plans/chatgpt/2026-11-26-网页版中英翻译与编辑对照工作台-详细方案.md`）
- 来源二：Kimi 方案 §15.2 的 15 项必测业务场景（`design/plans/kimi/2026-11-27-网页版中英对照翻译编辑工作台-详细方案.md`）

用例位置约定：`contract/test_x.py::test_y`、`real/test_x.py::test_y`（需 `WORKBENCH_REAL_PIPELINE=1`）、
`vitest <file>`（`src/web` 下）、`E2E <场景名>`（`python3 scripts/e2e_regression.py` 的浏览器场景）。
状态取值：**已覆盖**（列出的适用情形有直接证据）、**部分**（含待补或后置的子场景）、**人工待验**（须真人采证）、**后置**（V1 范围外）。「已覆盖」记录证据覆盖程度，阶段签收按 WBS §2.3。

离线回归用 `scripts/check.sh`；真实流水线与本机 Chrome 另加 `--real`、`--e2e`。真机、外部文档与试点证据按 WBS §2.3 归档。

## 一、ChatGPT A01–A12

| 编号 | 待验证情形 | 状态 | 用例 | 备注 |
| --- | --- | --- | --- | --- |
| A01 | 一章真实材料导入（标题、正文、页码锚点），身份/顺序/采纳稿/指纹可核对 | 已覆盖 | `real/test_equivalence.py::test_web_commit_is_byte_equivalent_to_manual_cli`；`real/test_release_gate.py::test_gate_panel_matches_cli_on_real_batch`；`contract/test_api_read.py::test_unit_workspace_shape`；E2E「工作区加载」 | 真实批次只在临时副本上跑，生产批次与台账前后 SHA-256 零变化 |
| A02 | 两卷同名章、同文两段、缺段稿各自独立；缺译以具体块显示 | 已覆盖 | `contract/test_review_fixes.py::test_export_filename_distinguishes_same_chapter_names`；`unit/test_qc.py::test_empty_translation_blocks`；`unit/test_bridge_worker.py::test_mount_md_opinions_skips_cross_block_duplicates`；`contract/test_review_fixes.py::test_scanner_orders_units_by_catalog_not_codepoint` | |
| A03 | 1:N / N:M 句组按组显示；无证据段显示待核；正文相同但句组不同触发待复核 | 已覆盖 | `contract/test_ai_proposals.py::test_same_text_upstream_group_change_requires_alignment_review`；`contract/test_ai_proposals.py::test_alignment_override_clears_pending_and_survives_until_text_changes`；`contract/test_commit_chain.py::test_preflight_blocks_confirmed_block_until_alignment_is_reviewed` | 人工已核句组的上游证据发生变化时，重新待核验并阻断落稿 |
| A04 | 同改一段的冲突、中途编辑他段、重开恢复 | 部分 | `unit/test_repository.py::test_draft_optimistic_lock`；`contract/test_api_write.py::test_draft_conflict_and_resolve`；E2E「双标签页 409 冲突合并」 | 同段冲突有证据；第三操作者独立段和重开恢复的复合场景待补。本机用多标签模拟，网络多人按 6.1 范围验收 |
| A05 | 组字、快速切段、长粘贴、网络超时、请求重放 | 部分 | E2E「打字后立刻切段」「打字后立刻切章」「长粘贴完整保存，光标停在粘贴尾部」「断网恢复」；`vitest src/lib/keyboard.test.ts`；`contract/test_review_fixes.py::test_client_draft_id_is_idempotent` | Chrome 交互、组字逻辑与幂等各有证据；真实输入法与超时后重放实测纳入 TST-012 |
| A06 | AI 链路齐全但补丁被拒；旧候选的人审意见不能帮当前稿通过 | 已覆盖 | `unit/test_state.py::test_guard_rejected_requires_explicit_decision`；`contract/test_review_fixes.py::test_guard_rescue_does_not_auto_accept`；`contract/test_review_batch.py::test_stale_decision_is_not_attached_after_opinion_change` | |
| A07 | 改已复核段、切候选、切换规范后核对证据失效与下载 | 部分 | `contract/test_release_gate.py::test_approval_is_a_live_projection_and_blocks_export_when_stale`；`contract/test_review_fixes.py::test_candidate_selection_changes_workspace`；`unit/test_repository.py::test_confirmation_invalidation` | 补候选和规范变化贯穿批准链的证据。V1 阻断失效的正式下载；保留上一成功发布供独立下载属后置策略 |
| A08 | 重启、回收租约、重复提交、写完 Word 后故障 | 部分 | `unit/test_repository.py::test_jobs_interrupted_on_restart`；`unit/test_repository.py::test_duplicate_active_job_rejected_atomically`；`contract/test_ai_proposals.py::test_lease_generation_change_marks_result_stale`；`contract/test_release_gate.py::test_export_is_withdrawn_when_docx_readback_mismatches`；`contract/test_commit_chain.py::test_commit_apply_failure_rolls_back` | 用例覆盖单点恢复和反读失败；补正式出件写盘后异常重启及重试的同目标对照 |
| A09 | 参考流程完整包 | 部分 | `real/test_equivalence.py::test_web_commit_is_byte_equivalent_to_manual_cli`；`real/test_real_pipeline.py::test_kuaile_test_batch_assembles_on_ledger_track`；`real/test_real_pipeline.py::test_fofa_batch_assembles_on_legacy_track` | 双轨有读取证据；台账轨单章落稿已比对，旧轨等价和真实批准完整包见 TST-010/011 |
| A09 | 普通 Markdown 独立译审及审批 | 后置 | — | 五方案对比报告 §9 将此路径后置，沿用源验收编号 |
| A10 | 批准后改文件 / 混入测试产物 / 导出删正文 → 阻断并指到文件或块；重生成后重批 | 已覆盖 | `contract/test_release_gate.py::test_approval_is_a_live_projection_and_blocks_export_when_stale`；`contract/test_release_gate.py::test_gate_report_parses_tools_and_locates_fail_to_block`；`contract/test_release_gate.py::test_export_is_withdrawn_when_docx_readback_mismatches`；E2E「发布门禁（真实流水线）」 | |
| A11 | 角色越权、跨书 ID、只读链接、恶意文档内容 | 部分 | `contract/test_api_write.py::test_comment_patch_rejects_wrong_workspace_scope`；`contract/test_exchange.py::test_word_import_rejects_dtd_entities_and_non_docx`；`contract/test_api_read.py::test_spa_never_serves_files_outside_dist`；`contract/test_invariants.py::test_i11_no_secret_in_responses_and_errors` | V1 默认先签收本机隔离；网络协作若纳入 V1，按 6.1 补角色矩阵和入口、直连验收，否则随 V2 |
| A12 | 三人实际试用同一章；长书连续工作 | 人工待验 | 长章自动化证据见 `scripts/stress_long_chapter.py` | 默认在 V1 单人本机环境按译者、复核人、批准人职责依次操作同一章，记录定位、保存、审校判断及交付依据，见 TST-012 |

## 二、Kimi 15 项必测业务场景

| # | 场景 | 状态 | 用例 |
| --- | --- | --- | --- |
| 1 | 中文一句对英文两句，不要求句数相等 | 已覆盖 | `contract/test_ai_proposals.py::test_validate_groups_requires_full_partition`；`unit/test_state.py::test_pending_alignment_degrades_to_pending_with_reason` |
| 2 | 中文两句对英文一句，意见仍锚定正确句组 | 已覆盖 | `contract/test_review_fixes.py::test_guard_sentence_dedupes_before_and_sent_no` |
| 3 | 多对多有分歧时显示待核验，不自动一对一 | 已覆盖 | `contract/test_review_fixes.py::test_sentence_count_change_marks_alignment_pending`；`contract/test_invariants.py::test_i03_pending_alignment_is_explicit` |
| 4 | 上游英文改变后，旧 E 号意见变待重看 | 已覆盖 | `contract/test_review_batch.py::test_stale_decision_is_not_attached_after_opinion_change`；`contract/test_review_batch.py::test_commit_snapshot_rejects_draft_changed_after_submit` |
| 5 | AI 执行中人工提交新版本，AI 返回后被拒收或进待处理 | 已覆盖 | `contract/test_invariants.py::test_i08_late_result_lands_in_pending_area_not_draft`；`contract/test_ai_proposals.py::test_late_result_never_overwrites_human_edit` |
| 6 | 两个标签页同时编辑，后提交者看到冲突 | 已覆盖 | `contract/test_api_write.py::test_draft_conflict_and_resolve`；E2E「双标签页 409 冲突合并」 |
| 7 | Worker 在引擎完成后崩溃，对账只补投影，不重复调用模型 | 部分 | `unit/test_repository.py::test_jobs_interrupted_on_restart`；`contract/test_commit_chain.py::test_refresh_retry_failure_remains_retryable`；`unit/test_repository.py::test_duplicate_active_job_rejected_atomically`；`vitest src/lib/jobRecovery.test.ts`。已有中断、刷新和状态恢复证据；补引擎已完成场景及模型调用次数的直接断言 |
| 8 | 历史文件存在但证据不足：只读导入，不显示验收通过 | 已覆盖 | `contract/test_review_fixes.py::test_certificate_without_upstream_is_not_green` |
| 9 | 人工改一个字后，旧批准与旧交付下载被标失效 | 已覆盖 | `contract/test_release_gate.py::test_approval_is_a_live_projection_and_blocks_export_when_stale`；`contract/test_invariants.py::test_i05_confirmation_is_bound_to_text_fingerprint` |
| 10 | 有阻断时可出审核材料，不能出正式交付 | 已覆盖 | `contract/test_api_write.py::test_exports_all_kinds_and_no_batch_writes`；`contract/test_release_gate.py::test_gate_report_parses_tools_and_locates_fail_to_block`；E2E「发布门禁（真实流水线）」 |
| 11 | 测试 profile 的产物不能进入正式输出根 | 已覆盖 | `real/test_equivalence.py::test_isolation_container_is_the_only_output_root`；`unit/test_runner.py::test_output_root_guards`；`contract/test_invariants.py::test_i09_writes_stay_inside_bound_output_root` |
| 12 | 同一命令幂等重试：不重复激活、批准、生成任务 | 部分 | `contract/test_review_fixes.py::test_client_draft_id_is_idempotent`；`unit/test_repository.py::test_duplicate_active_job_rejected_atomically`。草稿和任务已有用例；补批准重放，结构激活随 6.5 |
| 13 | 源文前部插入一段，后续旧块 ID 不整体顺移 | 已覆盖 | `contract/test_invariants.py::test_i02_stable_ids_survive_insertion` |
| 14 | 被安全门拦下的 step4 修订显示未应用，并形成待办 | 已覆盖 | `unit/test_state.py::test_guard_rejected_requires_explicit_decision`；`unit/test_step4_writer.py::test_block_boundary_and_inverted_underline_rejected` |
| 15 | 导出后逐块回查，产物正文与清单采用的 output_version 完全一致 | 已覆盖 | `contract/test_release_gate.py::test_export_is_withdrawn_when_docx_readback_mismatches`；`contract/test_api_write.py::test_exports_all_kinds_and_no_batch_writes`；`contract/test_review_fixes.py::test_fill_manifest_uses_normalized_text` |

## 三、M4 / M5 新增链路

| 链路 | 状态 | 用例 |
| --- | --- | --- |
| 发布门禁三项工具 + 批准实时投影 + 正式 Word 导出 | 部分 | `contract/test_release_gate.py` 覆盖首次批准、失效与导出；`real/test_release_gate.py` 覆盖三个隔离副本的门禁、真实 Word 回读与缺字拒绝；真实批次完整批准链仍待具备绿灯产物 |
| AI 提案只进提案表、采纳走草稿乐观锁、正式端点防呆 | 已覆盖 | `contract/test_ai_proposals.py`（9 项）；E2E「人工标记后出现补译面板」 |
| 审计哈希链、类别筛选、上下文抽屉 | 已覆盖 | `contract/test_audit_panel.py`（7 项）；E2E「审计面板与链完整性」 |
| Word 修订/批注导出 → 外部改动 → 逐条提案 → 采纳/改后接受/驳回 | 已覆盖 | `contract/test_exchange.py`（11 项）；`vitest features/exchange/ExchangeBar.test.tsx`；E2E「导出 → 导入 → 采纳 → 合并冲突 → 驳回」 |
| 审核表导出与回读（台账 readback / 旧轨 A–J 匹配，P 列防双源覆盖） | 已覆盖 | `contract/test_exchange.py::test_ledger_sheet_uses_pipeline_readback`；`contract/test_exchange.py::test_legacy_sheet_round_trip`；`contract/test_exchange.py::test_legacy_sheet_with_ten_columns_has_no_human_area` |
| 14 条不变量 | 部分 | `contract/test_invariants.py` 有 I-01～I-14 可定位用例。I-14 的现有用例覆盖正文、人工核定态和证书；补台账折叠状态及批准重建，再签收 5.4 |
| 中文名导出包 UTF-8 标志位 | 已覆盖 | `contract/test_invariants.py::test_export_zip_entries_with_chinese_names_carry_utf8_flag` |
| 注意力体检卡、开关与试点指标 | 部分 | `contract/test_attention.py`、`vitest features/attention/AttentionPage.test.tsx` 和 `scripts/metrics_report.py` 覆盖已有报表；补真人采样、返工率与告警分母，性能和数据安全按 WBS §4.2 单列 |
| 数据库备份恢复演练 | 已覆盖 | `unit/test_ops_scripts.py`（一致时通过、被篡改备份必须失败） |
| 生产写入闸门（管理员开关 + 手输短语 + 理由 + 时限） | 已覆盖 | `contract/test_production_gate.py::test_i09_*`（默认锁定、短语/理由校验、解锁与到期、拒绝时零字节改动）；`vitest features/workspace/ProductionGateBadge` 由 tsc 保障契约 |
| 审计 JSONL 镜像与断链告警 | 已覆盖 | `contract/test_audit_panel.py::test_audit_jsonl_mirror_is_append_only_and_detects_tamper`；`/api/v1/audit/integrity` 返回 `mirror`；真相条 `AuditIntegrityBadge` |
| 冷启动与往返延迟基线 | 部分 | [延迟基线记录](../docs/延迟基线记录.md) 有六项后端基线；浏览器真实章首屏、质检首调与热请求、保存及检索按 WBS §4.2 补测 |
| 原书 PDF、检索、历史恢复与上游结构变化 | 部分 | 现有内置 PDF 查看器、批次检索、草稿缓冲及磁盘冲突为基线。按 WBS 1.7/1.8/2.2/3.2 补完整验收或范围记录，见 TST-012 |

## 四、正式签收待办

1. TST-009：三书隔离备料及上游证据。
2. TST-010：双旧轨等价、三书落稿和批准前门禁。
3. TST-011：真实 AI 补译、批准、Word 回读与改字失效。
4. TST-012：Chrome 现有自动化为基线，补 Edge / Safari、真实输入法、A12 三职责试点及适用的文档往返，按 WBS §1.5 决定 A11 与 Excel 的适用范围。

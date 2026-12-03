---
name: reference-citation-manager
description: "Use when a manuscript or draft and a reference library/list are provided for citation insertion, relocation, renumbering, cross-reference synchronization, deduplication, style conversion, metadata/source verification, or claim-to-citation consistency checks. Includes audited, atomic numeric Markdown/text transactions. Supports numeric, author-date, and footnote workflows. Do not use for prose polishing without citation work or for literature discovery unrelated to a supplied manuscript."
---

# 参考文献与引用管理

## 目标与范围

基于实际稿件和文献库交付可继续编辑的主稿、按任务需要同步的参考文献表/规范库及可回溯审计。本 Skill 具备六类能力：引用插入与定位、编号及交叉引用更新、文献去重与归并、格式转换与字段处理、来源及论断匹配核验、正文—文献表双向一致性检查。**每例只执行 `task.md` 和 `output_contract` 要求的动作**；未要求的发现写入审计，不擅自合并、改样式、替换来源或改动科学论断。不得使用预制答案、题名猜测或虚构元数据。

## 1. 读取合同、界定动作并保存早期产物

1. 首先读取 `/input/case.json`、`/input/task.md` 和 `/input` 实际文件清单，再读取稿件、文献库、模板、原文及补充材料；不得按文件名或领域标签假定内容。PDF 须读取实际可得原文，不能把题名或摘要当作全文。
2. 保留原始 `case_id`，逐项记录 `output_contract` 的原始字段名、类型和必需产物。确认目标引用规范、受众、语言、文件格式、允许的文件改动及是否允许新增外部来源；未指定时保持原样式。
3. 建立六动作覆盖表，每项记录 `required`、`applicable`、`completed` 和具体理由。任务未要求的动作标为 `required=false`，不能用“不适用”掩盖未完成的要求。
4. 在 `/app/work` 处理，在 `/app/output` 按合同立即保存原样可编辑主稿副本和 `status=partial` 的 `result.json`，明确“尚未执行要求动作”，随后增量完善；不得覆盖 `/input`。主稿与合同结果优先于附加审计。
5. 为每个输入记录路径、SHA-256 和可用定位符（页码、段落、条目键、行号或表行）。材料缺失、无法读取、信息不足和工具失败分别记录，不混写为“无问题”。
6. 用单调时钟记录开始时间。到 600 秒停止可选检索和额外优化，最迟于 720 秒进入最终整理，保留至少 180 秒用于合同校验、必要预览与状态更新。只有运行环境实际暴露请求计数时才使用 48 次请求作为额外收敛信号；不得猜测计数。

## 2. 建立引用基线与修改计划

1. 为每条输入文献保留 `record_id`、原始文本、来源定位和全部原始字段；规范记录包含 DOI、题名、作者、年份、载体、卷期页或文章号、类型和版本关系。缺失值用 `null`，不得补猜。
2. DOI 规范化仅去除已知前缀并统一大小写，保留原值；题名规范化仅用于匹配。先列出原稿全部引用点及其最小论断，再列出文末条目与库记录；每项最终对应“保留、合并、替换、删除或待确认”。
3. 对支持的 `.md/.txt/.docx` 稿件及 `.bib/.ris/.enw/.json` 文献库，修改前运行 `scripts/citation_audit.py`，保存 `/app/work/citation_audit.before.json`。脚本只提供结构证据，不直接充当语义审计；用法见 `references/usage.md`。
4. 在 `/app/work/citation-plan.json` 写入计划后再修改。计划顶层包含 `base_sha256`；每项文本操作包含 `expected`、`replacement`、预期次数、理由及关联 `claim_id`/`record_id`；每项归并包含保留项、被合并项、证据、字段取舍和受影响引用。科学正文的强度或内容只有在任务授权时才修改。
5. 论断核验以“主体—条件—方法/比较—方向/数值—适用范围”为单位。`support_status` 分为 `direct`、`partial`、`background`、`contradicts`、`unverified`；另记 `evidence_depth`（元数据、摘要、全文等）和 `full_text_checked`。摘要逐字证据可直接支持其覆盖的窄论断，但仍须标明摘要深度；题名只用于相关性初筛。

## 3. 证据判据与事务式应用

1. 仅将“规范化 DOI 完全一致且核心字段无实质冲突”作为可自动归并的强依据；同 DOI 但题名、作者或类型冲突时核查异常。题名、第一作者和年份一致只是候选；预印本—正式版、会议—期刊版、中英文题名和不同数据库导出须依据作品关系处理。详见 `references/decision-rules.md`。
2. 对数字编码的 UTF-8 Markdown/文本，优先使用 `scripts/apply_citation_plan.py` 应用已审核计划。工具先核对原稿哈希和每项预期文本，再一次应用 `旧编号 → 新编号` 映射、去除同标记内重复、压缩连续区间并按新顺序重建参考文献表；禁止连续全局替换造成编号碰撞。
3. 计划的 `number_mapping` 覆盖正文及参考文献后章节中遇到的全部旧编号（包括值不变的恒等映射），新编号连续；`bibliography` 的编号集合与映射目标完全一致，条目文本不带重复数字前缀。任一哈希、次数、映射或条目检查失败时，工具返回非零且不写主稿。保留事务报告作为变更证据。
4. 对著者—出版年、脚注、DOCX 或脚本不支持的结构，不强行套用事务脚本；用实际可用编辑工具完成等价计划，保留原格式、同作品同一规范记录及旧键/旧编号追溯。脚本不可用不阻断可行的主稿交付，但须记录实际回退方法。
5. 一句多引须各自有独立作用；多句一引仅在归属无歧义时共用。引用标记紧随其支撑的最小论断，不把不同论断的来源统一堆到段末或图表注附近。没有已核验替代来源时标出具体缺口，不能为保留下引而夸大匹配。

## 4. 格式、来源与同步规则

1. 所有插入、删除、调序和归并完成后，再依据正文首次出现顺序确定最终映射；同步正文、文末列表、图表注、脚注/尾注、附录和交叉引用。著者—出版年制及脚注制按目标规范消歧和排序，不强加数字编号。
2. 按指定规范处理作者截断、类型标识、载体、卷期页/文章号、DOI、URL、日期、中英文标点及上标。模板或期刊细则优先；没有指定版本时说明沿用的原稿规则，不把文章号伪写为页码。基础映射见 `references/style-mappings.md`。
3. 外部检索仅在任务和环境允许时进行；每个 DOI 至多缓存一次结果，保存查询、URL/DOI、访问结果和定位。失败或错配标为 `unverified`/`conflict`，不得创造文献、字段、结论或访问成功状态。
4. 交付可编辑稿件，并在任务要求时提供独立同步文献表或规范库。Office 产物须以实际可用渲染器生成 PDF 或 PNG 预览并检查；无法保留格式时交付可编辑替代稿、说明损失并将状态至少定为 `partial`。

## 5. 最终复核与完成条件

1. 改稿后运行审计并保存 `/app/work/citation_audit.after.json`，不得覆盖 before 证据。数字编码且任务要求文末—文献库唯一映射时，增加 `--strict --require-resolved`；歧义、仅编号匹配或未映射条目不能作为已完成映射。非数字制由 Agent 按实际样式完成等价复核。随后用 `scripts/compare_citation_audits.py` 比较 before/after；若使用事务脚本，必须同时传入事务报告，验证 `source_sha256=before 稿件哈希` 且 `output_sha256=after 稿件哈希`。比较结果保存为 `/app/work/citation-comparison.json`，只陈述实测结构变化，不据此宣称语义正确或优于基础 Agent。
2. `/app/output` 至少包含合同主产物、`result.json` 和最终 `audit.json`。最终审计包含 `input_manifest`、六动作覆盖表、`claim_source_map`、`dedup_decisions`、`number_mapping`、`changes`、`final_checks`、`before_after_metrics` 以及 before/after 原始审计和比较结果引用；稳定 `claim_id`、`record_id` 关联各记录。空列表须在覆盖表给出无需变更或不适用的合同依据。
3. `result.json` 保留全部原始 `output_contract` 字段及类型，并在顶层包含 `case_id`、`status`、主结果/产物路径、`sources`、`uncertainty`、`changes`。运行 `scripts/validate_result.py` 核对实际合同、产物存在性、输出目录及状态语义；不支持的合同表达必须人工复核。
4. `success` 仅用于全部**任务要求**动作与产物完成、必需引用可解析且无必需范围内的阻断问题。可选或未要求的全文检索未完成，不自动导致 `partial`，但须标明证据深度。仍有必需来源未核验、归并歧义、格式损失或材料缺口时为 `partial`；没有可用主产物时为 `failed`。
5. 最终检查：要求动作均完成；全部章节和引用点已处理；每个被引编号恰能解析到一个规范条目（一个标记可含多个编号）；无未解释的孤立条目；编号连续且首次出现顺序正确；原条目均有处置；样式统一；论断支持状态有证据范围；所有改动可回溯；合同字段、路径与实际产物一致。
6. 文本类输入可重复运行审计和事务示例比较确定性。DOCX 审计会将主文档中直接以 `w:vertAlign=superscript` 格式化的相邻 run 合并标为 `<sup>`，并避免文本框嵌套段落重复计数；字符样式上标、域、页眉页脚、脚注/尾注、修订痕迹和其他原生格式仍须实际检查或列入限制。最终回复只概述真实产物、完成数量、核验范围和剩余确认项，不把本地检查写成平台评分。

## 6. 最小调用示例与边界

`examples/synthetic-transaction-before.md`、`synthetic-transaction-plan.json` 和 `synthetic-transaction-expected.md` 展示同 DOI 合成条目归并、原子重排及同步文献表；均为明确标注的合成接口示例，不是正式案例结果。调用和结果结构见 `references/usage.md`。`tests/smoke_test.py` 是随 Skill 分发的便携式合成回归题集，可在安装目录外通过 `python /skills/weekly-skill/tests/smoke_test.py` 独立复核。

本 Skill 不保证对付费全文、损坏文件或未公开元数据完成真实性核验。确定性工具不替代作品关系、全文语义或目标期刊最终排版判断；不支持的区域必须保留为具体限制。

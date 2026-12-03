# 调用、事务示例与限制

## 调用方式

将稿件、文献库、目标规范和任务约束一并提供给 Agent，并说明本例需要执行的引用动作。例如：

> 请依据 `draft.md` 和 `library.bib`，在不新增外部事实的前提下完成引用定位、去重和 GB/T 7714—2015 顺序编码制整理；输出可编辑改稿、同步文献表、逐条变更记录及未解决项。

官方运行环境中，原始输入位于 `/input`，工作和最终产物分别位于 `/app/work` 与 `/app/output`。实际产物名称及 `result.json` 字段以 `case.json` 的 `output_contract` 为准。本例未要求的动作只审计、不修改。

## 1. 修改前结构审计

从本 Skill 安装目录解析脚本，不依赖当前工作目录；先检查 `python` 或 `python3`：

```bash
python /skills/weekly-skill/scripts/citation_audit.py \
  --manuscript /input/draft.md \
  --library /input/library.bib \
  --output /app/work/citation_audit.before.json
```

`--strict` 在存在错误级审计项时返回 2；没有该参数时，审计完成但存在文献问题仍返回 0，问题写在 JSON 中。脚本返回 1 表示输入或执行失败。脚本不会自动修改稿件、合并文献或执行全文语义核验。

## 2. 审核并应用事务计划

对于数字编码的 UTF-8 Markdown/文本，将已审核决策写入 `/app/work/citation-plan.json`。计划包含：

- `base_sha256`：原稿当前 SHA-256；
- `operations`：可选的 `replace_text` 操作，每项有 `expected`、`replacement`、`count`、`reason`，并可关联 `claim_id`、`record_ids`；
- `number_mapping`：可选的旧编号到新编号映射，须覆盖待处理正文和参考文献后章节中的全部旧编号（包括恒等映射），目标编号须从 1 连续；
- `bibliography`：使用编号映射时必填，每项含不带数字前缀的 `text`，其编号集合须等于映射目标集合；
- `dedup_decisions`、`claim_source_map`：保留 Agent 的实际语义判据和证据范围，脚本不替 Agent 推断这些结论。

执行：

```bash
python /skills/weekly-skill/scripts/apply_citation_plan.py \
  --source /input/draft.md \
  --plan /app/work/citation-plan.json \
  --output /app/output/revised.md \
  --report /app/work/citation-transaction.json
```

工具先验证所有条件，再一次性生成新稿；失败返回 1 且不提交新主稿，原稿不会被覆盖。源文件、计划、主稿与报告必须是不同的非别名路径，主稿和报告均通过临时文件原子替换；报告提交失败时恢复原输出。一致的 LF 或 CRLF 输入均受支持，输出保留原换行风格；混合换行或孤立回车会被拒绝。Markdown 围栏代码和行内代码不参与编号替换。纯文本参考文献区若没有可识别的后续章节边界，事务脚本会拒绝重建，以免截断附录或其他尾部内容。著者—出版年、脚注、DOCX 和不支持的文本结构须用实际文档工具执行等价计划，不得强行套用此脚本。

## 3. 修改后复核与合同校验

```bash
python /skills/weekly-skill/scripts/citation_audit.py \
  --manuscript /app/output/revised.md \
  --library /input/library.bib \
  --output /app/work/citation_audit.after.json \
  --strict --require-resolved

python /skills/weekly-skill/scripts/validate_result.py \
  --case /input/case.json \
  --result /app/output/result.json \
  --output-root /app/output \
  --report /app/work/result-validation.json
```

`--require-resolved` 仅用于数字编码且任务要求文末—文献库唯一映射的情形：任何未映射、歧义、仅编号或仅题名匹配都会使返回码为 2；未提供文献库、未解析出文末条目或 crosswalk 为空同样不通过。没有文献库或不属于该范围时，由 Agent 按实际任务完成等价检查，不能把该参数的缺省当作语义成功。

结果校验器返回码 0 表示已识别规则下无错误，2 表示合同或产物错误，1 表示无法读取输入。`manual_review_required=true` 时仍须人工核对描述性合同。`partial` 必须给出具体限制；声明的产物必须真实存在且位于输出目录；成功的 Office 输出还须声明真实预览产物。

## 4. 前后对照、哈希链与便携测试

对同一修改流程的 before/after 审计运行：

```bash
python /skills/weekly-skill/scripts/compare_citation_audits.py \
  --before /app/work/citation_audit.before.json \
  --after /app/work/citation_audit.after.json \
  --transaction /app/work/citation-transaction.json \
  --output /app/work/citation-comparison.json \
  --require-after-clean
```

`--transaction` 在使用事务脚本时必传。比较器验证事务源稿哈希与 before 稿件一致、事务输出哈希与 after 稿件一致，再报告引用点、条目、重复候选、错误和未解析映射的实测差值。手工或 DOCX 编辑没有事务报告时可省略该参数，但 `transaction_link.verified=null`，不得声称存在脚本验证的因果链。`--require-after-clean` 只要求 after 的结构错误数为 0，不代表语义或任务整体成功。比较输出不得覆盖任何输入。

随附便携式合成测试只依赖 Python 标准库，从任意当前目录运行：

```bash
python /skills/weekly-skill/tests/smoke_test.py
```

测试覆盖代表性审计、精确事务输出、before—事务—after 哈希链、DOCX 直接格式化上标、CRLF 保留、过期计划拒绝和真实产物合同校验。测试使用临时目录，不修改 Skill 或 `/input`。

## 5. 最小合成事务示例（不是正式案例结果）

以下三个文件均为明确标注的合成接口示例：

- `examples/synthetic-transaction-before.md`：旧顺序为 `[2]`、`[1]`、`[2,3]`，其中旧 2 与旧 3 是具有相同合成 DOI 且核心字段兼容的重复记录；
- `examples/synthetic-transaction-plan.json`：归并旧 2/3，并使用映射 `{1→2, 2→1, 3→1}`；
- `examples/synthetic-transaction-expected.md`：期望改稿为 `[1]`、`[2]`、`[1]`，参考文献表仅含同步后的两条记录。

运行：

```bash
python /skills/weekly-skill/scripts/apply_citation_plan.py \
  --source /skills/weekly-skill/examples/synthetic-transaction-before.md \
  --plan /skills/weekly-skill/examples/synthetic-transaction-plan.json \
  --output /app/work/synthetic-transaction-output.md \
  --report /app/work/synthetic-transaction-report.json
```

实际事务报告结构节选：

```json
{
  "transaction_schema_version": "1.0",
  "status": "applied",
  "number_mapping": {"1": 2, "2": 1, "3": 1},
  "citation_marker_changes": [
    {"before": "[2]", "after": "[1]"},
    {"before": "[1]", "after": "[2]"},
    {"before": "[2,3]", "after": "[1]"}
  ],
  "semantic_verification": "agent_supplied_in_plan_not_independently_checked_by_script"
}
```

该节选省略路径、哈希和其他证据字段；实际值以运行结果为准。将输出与 `synthetic-transaction-expected.md` 比较可验证接口示例，但它不构成科学真实性或平台成绩证据。

合成 `result.json` 的结构示意如下。假设本例只要求上述归并和重排，因此未执行外部全文检索不构成阻断项：

```json
{
  "case_id": "synthetic-transaction-example",
  "status": "success",
  "manuscript_path": "revised.md",
  "artifacts": [
    {"path": "revised.md", "role": "editable_manuscript"},
    {"path": "audit.json", "role": "final_audit"}
  ],
  "sources": [
    {"record_id": "embedded:2", "path": "examples/synthetic-transaction-before.md", "locator": "reference entry 2"},
    {"record_id": "embedded:3", "path": "examples/synthetic-transaction-before.md", "locator": "reference entry 3"}
  ],
  "uncertainty": [],
  "changes": [
    {"action": "merge", "record_ids": ["embedded:2", "embedded:3"], "reason": "相同合成 DOI 且核心字段兼容"},
    {"action": "renumber", "number_mapping": {"1": 2, "2": 1, "3": 1}}
  ]
}
```

实际运行必须并入原 `output_contract` 的全部字段；最终 `audit.json` 还应包含 `input_manifest`、六动作覆盖表、`claim_source_map`、`dedup_decisions`、`number_mapping`、`changes`、`final_checks`、`before_after_metrics` 和 before/after 审计及比较结果引用。不得复制此示例作为正式答案。

## 支持范围

- 审计脚本读取 UTF-8 Markdown/文本、DOCX 主文档 XML、BibTeX、RIS、EndNote 标签格式和常见 JSON 记录数组；DOCX 仅将主文档中直接以 `w:vertAlign=superscript` 格式化的 run 转换为 `<sup>`，字符样式上标仍需另行检查。
- 事务脚本仅处理带可识别参考文献标题、使用一致 LF 或 CRLF 的数字编码 UTF-8 Markdown/文本；输出保留换行风格，不执行语义判断，不支持直接改写 DOCX。
- 比较脚本生成结构指标差值，并在提供事务报告时验证 before—事务—after 的稿件哈希链；不推断科学结论或相对基础 Agent 的质量增益。
- PDF、复杂 Office 域代码、修订痕迹、脚注/尾注、CNKI 非标准导出和大型二进制文献库需由运行环境的实际解析工具处理。
- 纯文本/DOCX 未识别到参考文献后的明确章节边界时，审计会报告 `post_reference_boundary_unverified`；不得声称附录或图注已覆盖。
- 数字编号可自动检查；著者—出版年及脚注的语义对齐仍需 Agent 按实际样式完成。
- 所有脚本输出都是结构或事务证据，不是来源真实性、作品版本关系、论断支持或平台得分结论。

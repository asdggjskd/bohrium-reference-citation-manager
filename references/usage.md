# 调用、示例与限制

## 调用方式

将稿件、文献库、目标规范和任务约束一并提供给 Agent，并说明需要执行的引用动作。例如：

> 请依据 `draft.md` 和 `library.bib`，在不新增外部事实的前提下完成引用定位、去重和 GB/T 7714—2015 顺序编码制整理；输出可编辑改稿、同步文献表、逐条变更记录及未解决项。

在官方运行环境中，原始输入位于 `/input`，工作和最终产物分别位于 `/app/work` 与 `/app/output`。实际产物名称及 `result.json` 字段以 `case.json` 的 `output_contract` 为准。

## 可选确定性审计

从本 Skill 安装目录解析脚本，不依赖当前工作目录：

```bash
python /skills/weekly-skill/scripts/citation_audit.py \
  --manuscript /app/output/revised.md \
  --library /input/library.bib \
  --output /app/work/citation_audit.raw.json \
  --strict
```

若环境只有 `python3`，替换命令名；若文件类型不受支持或脚本失败，保留可读错误并用实际文档工具完成等价检查。`--strict` 在存在错误级审计项时返回非零；没有 `--strict` 时，审计完成但存在文献问题仍返回零，问题写在 JSON 中。该脚本不会自动修改稿件或合并文献，也不会执行全文语义核验；其输出只是最终 `audit.json` 的原始结构证据。

## 结果合同校验

```bash
python /skills/weekly-skill/scripts/validate_result.py \
  --case /input/case.json \
  --result /app/output/result.json \
  --output-root /app/output \
  --report /app/work/result-validation.json
```

返回码 0 表示已识别规则下无错误，2 表示合同或产物错误，1 表示校验器无法读取输入。`manual_review_required=true` 时表示合同含描述性或不支持的类型表达，仍须人工核对，不能宣称全部字段类型已自动验证。`partial` 必须给出具体限制；声明的产物必须真实存在且位于输出目录。

## 最小合成示例（不是正式案例结果）

本目录的 `examples/synthetic-manuscript.md` 与 `examples/synthetic-library.bib` 为明确标注的合成输入，其中作品、DOI 与论断仅用于演示，不是真实文献。运行：

```bash
python /skills/weekly-skill/scripts/citation_audit.py \
  --manuscript /skills/weekly-skill/examples/synthetic-manuscript.md \
  --library /skills/weekly-skill/examples/synthetic-library.bib \
  --output /app/work/example-audit.json
```

示意输出节选：

```json
{
  "audit_schema_version": "1.0",
  "summary": {
    "citation_occurrences": 2,
    "embedded_reference_count": 2,
    "library_record_count": 2,
    "error_count": 0
  },
  "issues": [
    {
      "code": "possible_duplicate_title",
      "severity": "review"
    }
  ]
}
```

该节选仅说明接口结构；实际计数和问题以运行结果为准。合成输入故意让库内两个条目的规范化 DOI 相同，因此真实运行还会出现 DOI 重复组，归并前仍需核对核心字段。

完整的合成 `result.json` 结构示意如下；它不是正式案例输出，实际运行还须并入原 `output_contract` 的全部字段：

```json
{
  "case_id": "synthetic-example",
  "status": "partial",
  "manuscript_path": "revised.md",
  "artifacts": [
    {"path": "revised.md", "role": "editable_manuscript"},
    {"path": "audit.json", "role": "final_audit"}
  ],
  "sources": [
    {"record_id": "synthetic-alpha-a", "path": "examples/synthetic-library.bib", "locator": "entry synthetic-alpha-a"}
  ],
  "uncertainty": [
    {"code": "duplicate_merge_pending", "record_ids": ["synthetic-alpha-a", "synthetic-alpha-b"], "blocking": true}
  ],
  "changes": [
    {"claim_id": "synthetic-claim-1", "action": "retained", "reason": "合成编号结构有效，重复归并尚待确认"}
  ]
}
```

最终 `audit.json` 还应包含 `input_manifest`、`claim_source_map`、`dedup_decisions`、`number_mapping`、`changes`、`final_checks` 和原始脚本审计引用；不能把上述示例直接复制为正式答案。

## 支持范围

- 审计脚本直接读取 UTF-8 Markdown/文本、DOCX 主文档 XML、BibTeX、RIS、EndNote 标签格式和常见 JSON 记录数组。
- PDF、复杂 Office 域代码、修订痕迹、脚注/尾注、CNKI 非标准导出和大型二进制文献库需由运行环境的实际解析工具处理。
- 数字编号可自动检查；著者—出版年及脚注的语义对齐仍需 Agent 按实际样式完成。
- 脚本输出的是审计信号，不是来源真实性、作品版本关系或论断支持结论。

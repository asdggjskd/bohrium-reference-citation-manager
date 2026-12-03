#!/usr/bin/env python3
"""Portable synthetic smoke tests for the installed Skill; no third-party packages."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "scripts" / "citation_audit.py"
APPLY = ROOT / "scripts" / "apply_citation_plan.py"
COMPARE = ROOT / "scripts" / "compare_citation_audits.py"
VALIDATE = ROOT / "scripts" / "validate_result.py"


class SkillSmokeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="reference-citation-manager-test-")
        self.work = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def run_script(self, script, *arguments, expected=0):
        completed = subprocess.run(
            [sys.executable, "-B", str(script), *map(str, arguments)],
            cwd=self.work,
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(completed.returncode, expected, completed.stdout + "\n" + completed.stderr)
        return completed

    def audit(self, manuscript, output, strict=True):
        arguments = ["--manuscript", manuscript, "--output", output]
        if strict:
            arguments.append("--strict")
        self.run_script(AUDIT, *arguments)
        return json.loads(output.read_text(encoding="utf-8"))

    def apply_example(self, source, plan, output, report):
        self.run_script(
            APPLY, "--source", source, "--plan", plan,
            "--output", output, "--report", report,
        )
        return json.loads(report.read_text(encoding="utf-8"))

    def test_01_representative_structural_audit(self):
        output = self.work / "audit.json"
        result = self.audit(ROOT / "examples" / "synthetic-manuscript.md", output)
        self.assertEqual(result["summary"]["citation_occurrences"], 2)
        self.assertEqual(result["summary"]["embedded_reference_count"], 2)
        self.assertEqual(result["summary"]["error_count"], 0)

    def test_02_transaction_exactly_matches_expected(self):
        output = self.work / "revised.md"
        report = self.apply_example(
            ROOT / "examples" / "synthetic-transaction-before.md",
            ROOT / "examples" / "synthetic-transaction-plan.json",
            output,
            self.work / "transaction.json",
        )
        self.assertEqual(
            output.read_bytes(),
            (ROOT / "examples" / "synthetic-transaction-expected.md").read_bytes(),
        )
        self.assertEqual(report["status"], "applied")
        self.assertEqual(report["newline_style_preserved"], True)

    def test_03_before_transaction_after_hash_chain(self):
        before = self.work / "before.json"
        after = self.work / "after.json"
        output = self.work / "revised.md"
        transaction_path = self.work / "transaction.json"
        self.audit(ROOT / "examples" / "synthetic-transaction-before.md", before, strict=False)
        self.apply_example(
            ROOT / "examples" / "synthetic-transaction-before.md",
            ROOT / "examples" / "synthetic-transaction-plan.json",
            output,
            transaction_path,
        )
        self.audit(output, after)
        comparison_path = self.work / "comparison.json"
        self.run_script(
            COMPARE, "--before", before, "--after", after,
            "--transaction", transaction_path, "--output", comparison_path,
            "--require-after-clean",
        )
        comparison = json.loads(comparison_path.read_text(encoding="utf-8"))
        self.assertTrue(comparison["transaction_link"]["verified"])
        self.assertEqual(comparison["metrics"]["error_count"]["before"], 1)
        self.assertEqual(comparison["metrics"]["error_count"]["after"], 0)
        self.assertEqual(comparison["metrics"]["embedded_reference_count"]["before"], 3)
        self.assertEqual(comparison["metrics"]["embedded_reference_count"]["after"], 2)

    def test_04_docx_native_superscript_marker(self):
        xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
<w:p><w:r><w:t>Synthetic claim</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>1</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>-2</w:t></w:r><w:r><w:t>.</w:t></w:r></w:p>
<w:p><w:r><w:t>References</w:t></w:r></w:p>
<w:p><w:r><w:t>[1] Synthetic Alpha. 2024.</w:t></w:r></w:p>
<w:p><w:r><w:t>[2] Synthetic Beta. 2024.</w:t></w:r></w:p>
</w:body></w:document>"""
        docx = self.work / "superscript.docx"
        with zipfile.ZipFile(docx, "w") as archive:
            archive.writestr("word/document.xml", xml)
        result = self.audit(docx, self.work / "docx-audit.json")
        self.assertEqual(result["summary"]["citation_occurrences"], 1)
        self.assertEqual(result["summary"]["individual_citation_numbers"], 2)
        self.assertEqual(result["citation_occurrences"][0]["form"], "superscript")
        self.assertTrue(result["coverage"]["docx_direct_superscript_runs"])

    def test_05_crlf_transaction_preserves_line_endings(self):
        original = (ROOT / "examples" / "synthetic-transaction-before.md").read_text(encoding="utf-8")
        source = self.work / "crlf.md"
        source.write_bytes(original.replace("\n", "\r\n").encode("utf-8"))
        plan_data = json.loads((ROOT / "examples" / "synthetic-transaction-plan.json").read_text(encoding="utf-8"))
        plan_data["base_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
        plan = self.work / "crlf-plan.json"
        plan.write_text(json.dumps(plan_data), encoding="utf-8", newline="\n")
        output = self.work / "crlf-output.md"
        report = self.apply_example(source, plan, output, self.work / "crlf-transaction.json")
        expected = (ROOT / "examples" / "synthetic-transaction-expected.md").read_bytes().replace(b"\n", b"\r\n")
        self.assertEqual(output.read_bytes(), expected)
        self.assertEqual(report["source_newline"], "crlf")
        self.assertEqual(report["output_newline"], "crlf")

    def test_06_stale_plan_does_not_replace_output(self):
        source = ROOT / "examples" / "synthetic-transaction-before.md"
        plan_data = json.loads((ROOT / "examples" / "synthetic-transaction-plan.json").read_text(encoding="utf-8"))
        plan_data["base_sha256"] = "0" * 64
        plan = self.work / "stale.json"
        plan.write_text(json.dumps(plan_data), encoding="utf-8", newline="\n")
        output = self.work / "sentinel.md"
        output.write_bytes(b"sentinel\n")
        self.run_script(
            APPLY, "--source", source, "--plan", plan,
            "--output", output, "--report", self.work / "failed.json", expected=1,
        )
        self.assertEqual(output.read_bytes(), b"sentinel\n")

    def test_07_result_contract_and_real_artifact(self):
        output_root = self.work / "output"
        output_root.mkdir()
        (output_root / "revised.md").write_text("Synthetic claim[1].\n", encoding="utf-8", newline="\n")
        case = self.work / "case.json"
        case.write_text(json.dumps({
            "case_id": "portable-synthetic",
            "output_contract": {"manuscript_path": "string", "verified": "boolean"},
        }), encoding="utf-8", newline="\n")
        result = output_root / "result.json"
        result.write_text(json.dumps({
            "case_id": "portable-synthetic", "status": "success",
            "manuscript_path": "revised.md", "verified": True,
            "artifacts": [{"path": "revised.md", "role": "editable_manuscript"}],
            "sources": [{"record_id": "synthetic-1", "path": "synthetic-input"}],
            "uncertainty": [], "changes": [{"action": "retained", "reason": "synthetic smoke test"}],
        }), encoding="utf-8", newline="\n")
        report = self.work / "validation.json"
        self.run_script(
            VALIDATE, "--case", case, "--result", result,
            "--output-root", output_root, "--report", report,
        )
        self.assertTrue(json.loads(report.read_text(encoding="utf-8"))["valid"])

    def test_08_nested_textbox_and_adjacent_complete_superscripts(self):
        xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:v="urn:schemas-microsoft-com:vml"><w:body>
<w:p><w:r><w:t>Outer</w:t></w:r><w:pict><v:shape><v:textbox><w:txbxContent><w:p><w:r><w:t>Box</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>[1]</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>[2]</w:t></w:r></w:p></w:txbxContent></v:textbox></v:shape></w:pict></w:p>
<w:p><w:r><w:t>References</w:t></w:r></w:p>
<w:p><w:r><w:t>[1] Synthetic Alpha. 2024.</w:t></w:r></w:p>
<w:p><w:r><w:t>[2] Synthetic Beta. 2024.</w:t></w:r></w:p>
</w:body></w:document>"""
        docx = self.work / "nested.docx"
        with zipfile.ZipFile(docx, "w") as archive:
            archive.writestr("word/document.xml", xml)
        result = self.audit(docx, self.work / "nested-audit.json")
        self.assertEqual(result["summary"]["citation_occurrences"], 2)
        self.assertEqual(result["summary"]["individual_citation_numbers"], 2)
        self.assertEqual([item["numbers"] for item in result["citation_occurrences"]], [[1], [2]])

    def test_09_plan_crlf_is_normalized_before_lf_output(self):
        source = self.work / "lf.md"
        source.write_bytes(b"Alpha[1].\n\n## References\n\n[1] Old\n")
        plan = self.work / "lf-plan.json"
        plan.write_text(json.dumps({
            "base_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "operations": [{
                "action": "replace_text", "expected": "Old", "replacement": "First\r\nSecond",
                "count": 1, "reason": "synthetic plan newline regression",
            }],
        }), encoding="utf-8", newline="\n")
        output = self.work / "lf-output.md"
        report = self.apply_example(source, plan, output, self.work / "lf-transaction.json")
        self.assertEqual(output.read_bytes(), b"Alpha[1].\n\n## References\n\n[1] First\nSecond\n")
        self.assertNotIn(b"\r", output.read_bytes())
        self.assertEqual(report["output_newline"], "lf")


if __name__ == "__main__":
    unittest.main(verbosity=2)

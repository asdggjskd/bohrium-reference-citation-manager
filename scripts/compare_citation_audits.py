#!/usr/bin/env python3
"""Compare two structural citation audits and optionally verify their transaction link.

The comparison reports measured structural deltas only. It does not infer claim
support, semantic correctness, baseline-Agent gains, or an official score.
"""

import argparse
import json
import re
import sys
from pathlib import Path

from citation_audit import atomic_write_bytes, paths_alias, sha256_bytes


METRICS = (
    ("citation_occurrences", "informational"),
    ("individual_citation_numbers", "informational"),
    ("unique_citation_numbers", "informational"),
    ("embedded_reference_count", "informational"),
    ("library_record_count", "informational"),
    ("duplicate_candidate_group_count", "lower_is_better"),
    ("unresolved_crosswalk_count", "lower_is_better"),
    ("error_count", "lower_is_better"),
    ("warning_count", "lower_is_better"),
    ("review_count", "lower_is_better"),
)


def load_json(path, label):
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Cannot read {} '{}': {}".format(label, path, exc)) from exc
    if not isinstance(value, dict):
        raise ValueError("{} must be a JSON object".format(label))
    return value, sha256_bytes(raw)


def require_sha256(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("{} must be exactly 64 lowercase hexadecimal characters".format(label))
    return value


def manuscript_hash(audit, label):
    inputs = audit.get("inputs")
    if not isinstance(inputs, list):
        raise ValueError("{} audit has no inputs array".format(label))
    matches = [item for item in inputs if isinstance(item, dict) and item.get("role") == "manuscript"]
    if len(matches) != 1:
        raise ValueError("{} audit must contain exactly one manuscript input".format(label))
    return require_sha256(matches[0].get("sha256"), "{} manuscript SHA-256".format(label))


def library_hashes(audit):
    return [
        item.get("sha256")
        for item in audit.get("inputs", [])
        if isinstance(item, dict) and item.get("role") == "library"
    ]


def validate_audit(audit, label):
    if audit.get("audit_schema_version") != "1.0" or audit.get("audit_status") != "completed":
        raise ValueError("{} is not a completed citation audit schema 1.0".format(label))
    summary = audit.get("summary")
    if not isinstance(summary, dict):
        raise ValueError("{} audit has no summary object".format(label))
    for name, _ in METRICS:
        value = summary.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("{} summary.{} must be a nonnegative integer".format(label, name))


def compare(before, after, before_file_hash, after_file_hash, transaction=None, transaction_file_hash=None):
    validate_audit(before, "before")
    validate_audit(after, "after")
    before_manuscript = manuscript_hash(before, "before")
    after_manuscript = manuscript_hash(after, "after")
    metrics = {}
    for name, direction in METRICS:
        before_value = before["summary"][name]
        after_value = after["summary"][name]
        item = {
            "before": before_value,
            "after": after_value,
            "delta_after_minus_before": after_value - before_value,
            "direction": direction,
        }
        if direction == "lower_is_better":
            item["reduced"] = after_value < before_value
        metrics[name] = item

    link = {
        "kind": "audit_pair_only",
        "transaction_sha256": None,
        "transaction_status": None,
        "verified": None,
    }
    if transaction is not None:
        if transaction.get("transaction_schema_version") != "1.0" or transaction.get("status") != "applied":
            raise ValueError("transaction must be an applied transaction schema 1.0 report")
        source_transaction_hash = require_sha256(transaction.get("source_sha256"), "transaction source_sha256")
        output_transaction_hash = require_sha256(transaction.get("output_sha256"), "transaction output_sha256")
        if transaction.get("plan_sha256") is not None:
            require_sha256(transaction.get("plan_sha256"), "transaction plan_sha256")
        checks = {
            "source_matches_before_manuscript": source_transaction_hash == before_manuscript,
            "output_matches_after_manuscript": output_transaction_hash == after_manuscript,
        }
        failed = [name for name, passed in checks.items() if not passed]
        if failed:
            raise ValueError("Transaction hash chain failed: " + ", ".join(failed))
        link = {
            "kind": "verified_transaction_hash_chain",
            "transaction_sha256": transaction_file_hash,
            "transaction_status": transaction.get("status"),
            "plan_sha256": transaction.get("plan_sha256"),
            "source_manuscript_sha256": before_manuscript,
            "output_manuscript_sha256": after_manuscript,
            "verified": True,
            "checks": checks,
        }

    before_numbering = before.get("numbering", {})
    after_numbering = after.get("numbering", {})
    return {
        "comparison_schema_version": "1.0",
        "comparison_status": "completed",
        "evidence_scope": "structural_before_after_only",
        "semantic_or_score_claim": False,
        "before_audit_sha256": before_file_hash,
        "after_audit_sha256": after_file_hash,
        "before_manuscript_sha256": before_manuscript,
        "after_manuscript_sha256": after_manuscript,
        "same_library_snapshots": library_hashes(before) == library_hashes(after),
        "transaction_link": link,
        "metrics": metrics,
        "numbering": {
            "first_appearance_order_mismatch": {
                "before": before_numbering.get("first_appearance_order_mismatch"),
                "after": after_numbering.get("first_appearance_order_mismatch"),
            }
        },
        "after_error_free": after["summary"]["error_count"] == 0,
        "after_resolved_gate_passed": after["summary"].get("resolved_gate_passed"),
        "interpretation": "Deltas are measured structural changes, not proof of semantic correctness or relative Agent quality.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True, type=Path)
    parser.add_argument("--after", required=True, type=Path)
    parser.add_argument("--transaction", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--require-after-clean", action="store_true")
    args = parser.parse_args(argv)
    input_paths = [args.before, args.after] + ([args.transaction] if args.transaction else [])
    safe_failure_output = not any(paths_alias(args.output, path) for path in input_paths)
    try:
        for path in input_paths:
            if not path.is_file():
                raise ValueError("Input does not exist or is not a file: {}".format(path))
            if paths_alias(args.output, path):
                raise ValueError("Comparison output must not alias an input: {}".format(path))
        before, before_file_hash = load_json(args.before, "before")
        after, after_file_hash = load_json(args.after, "after")
        transaction = None
        transaction_file_hash = None
        if args.transaction:
            transaction, transaction_file_hash = load_json(args.transaction, "transaction")
        result = compare(before, after, before_file_hash, after_file_hash, transaction, transaction_file_hash)
        atomic_write_bytes(
            args.output,
            (json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        )
    except (OSError, ValueError) as exc:
        failure = {
            "comparison_schema_version": "1.0",
            "comparison_status": "failed",
            "evidence_scope": "structural_before_after_only",
            "semantic_or_score_claim": False,
            "transaction_link": {"verified": False},
            "error": str(exc),
        }
        if safe_failure_output:
            try:
                atomic_write_bytes(
                    args.output,
                    (json.dumps(failure, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"),
                )
            except OSError:
                pass
        print("compare_citation_audits: {}".format(exc), file=sys.stderr)
        return 1
    print(
        "Citation audit comparison completed; after errors={}; output={}".format(
            result["metrics"]["error_count"]["after"], args.output
        )
    )
    if args.require_after_clean and not result["after_error_free"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

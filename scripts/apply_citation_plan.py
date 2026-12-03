#!/usr/bin/env python3
"""Apply an explicit citation-editing plan to UTF-8 Markdown/text atomically.

The Agent supplies semantic decisions; this script verifies the source snapshot,
checks expected-before text, maps citation numbers without cascading replacements,
and rebuilds a synchronized numbered bibliography. It never infers claim support
or work identity and never modifies the input manuscript.
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from citation_audit import (
    NUMERIC_RE,
    SUPERSCRIPT_RE,
    atomic_write_bytes,
    expand_numbers,
    mask_markdown_code,
    paths_alias,
    sha256_bytes,
    split_manuscript,
)


def normalize_plan_text(value, label):
    if not isinstance(value, str):
        raise ValueError("{} must be a string".format(label))
    crlf_count = value.count("\r\n")
    if value.count("\r") != crlf_count:
        raise ValueError("{} contains isolated carriage returns".format(label))
    if crlf_count and value.count("\n") != crlf_count:
        raise ValueError("{} mixes LF and CRLF line endings".format(label))
    return value.replace("\r\n", "\n")


def positive_int_mapping(value):
    if not isinstance(value, dict) or not value:
        raise ValueError("number_mapping must be a nonempty object of old positive integers to new positive integers")
    mapping = {}
    for old, new in value.items():
        if not str(old).isdigit() or int(old) < 1 or isinstance(new, bool) or not isinstance(new, int) or new < 1:
            raise ValueError("Invalid number mapping entry: {!r} -> {!r}".format(old, new))
        old_number = int(old)
        if old_number in mapping:
            raise ValueError("Duplicate old-number mapping after integer normalization: {!r}".format(old))
        mapping[old_number] = new
    targets = set(mapping.values())
    if targets != set(range(1, len(targets) + 1)):
        raise ValueError("New citation numbers must be contiguous from 1 through N")
    return mapping


def compact_numbers(numbers):
    numbers = sorted(set(numbers))
    if not numbers:
        raise ValueError("A citation marker mapped to no references")
    runs = []
    start = previous = numbers[0]
    for number in numbers[1:]:
        if number == previous + 1:
            previous = number
            continue
        runs.append((start, previous))
        start = previous = number
    runs.append((start, previous))
    pieces = []
    for start, end in runs:
        if end - start >= 2:
            pieces.append("{}-{}".format(start, end))
        elif end == start + 1:
            pieces.extend((str(start), str(end)))
        else:
            pieces.append(str(start))
    return ",".join(pieces)


def map_citation_markers(text, mapping):
    masked_text = "\n".join(mask_markdown_code(text.split("\n")))
    superscript_spans = [match.span() for match in SUPERSCRIPT_RE.finditer(masked_text)]
    matches = [(match, "superscript") for match in SUPERSCRIPT_RE.finditer(masked_text)]
    matches.extend(
        (match, "bracket")
        for match in NUMERIC_RE.finditer(masked_text)
        if not any(start <= match.start() < end for start, end in superscript_spans)
    )
    changes = []
    for match, form in sorted(matches, key=lambda item: item[0].start(), reverse=True):
        old_numbers, problems = expand_numbers(match.group(1))
        if problems:
            raise ValueError("Cannot apply numeric mapping: {}".format("; ".join(problems)))
        unmapped = sorted(set(old_numbers) - set(mapping))
        if unmapped:
            raise ValueError("Citation marker {!r} has unmapped old numbers {}".format(match.group(0), unmapped))
        replacement_numbers = compact_numbers(mapping[number] for number in old_numbers)
        if form == "superscript":
            relative_start = match.start(1) - match.start(0)
            relative_end = match.end(1) - match.start(0)
            replacement = match.group(0)[:relative_start] + replacement_numbers + match.group(0)[relative_end:]
        else:
            replacement = "[" + replacement_numbers + "]"
        changes.append({
            "before": match.group(0),
            "after": replacement,
            "old_numbers": old_numbers,
            "new_numbers": sorted({mapping[number] for number in old_numbers}),
        })
        text = text[:match.start()] + replacement + text[match.end():]
    changes.reverse()
    return text, changes


def bibliography_records(plan, target_numbers):
    entries = plan.get("bibliography")
    if not isinstance(entries, list) or not entries:
        raise ValueError("number_mapping requires a nonempty bibliography array")
    by_number = {}
    for index, item in enumerate(entries, 1):
        if not isinstance(item, dict) or isinstance(item.get("number"), bool) or not isinstance(item.get("number"), int):
            raise ValueError("bibliography entry {} needs an integer number".format(index))
        number = item["number"]
        text = normalize_plan_text(item.get("text"), "bibliography entry {} text".format(index))
        if number < 1 or number in by_number or not isinstance(text, str) or not text.strip():
            raise ValueError("bibliography entry {} has a duplicate number or empty text".format(index))
        if re.match(r"^\s*(?:\[\d+\]|\d+[.)、])", text):
            raise ValueError("bibliography text must omit its numeric prefix; entry {}".format(index))
        by_number[number] = text.strip()
    if set(by_number) != set(target_numbers):
        raise ValueError("Bibliography numbers must exactly equal the distinct targets of number_mapping")
    return by_number


def apply_plan(source, output, plan):
    if source.suffix.casefold() not in (".md", ".markdown", ".txt", ".text"):
        raise ValueError("Transactional apply supports only UTF-8 Markdown/text; use actual document tools for other formats")
    if source.resolve() == output.resolve():
        raise ValueError("Refusing to overwrite the source manuscript")
    source_data = source.read_bytes()
    actual_hash = sha256_bytes(source_data)
    if plan.get("base_sha256") != actual_hash:
        raise ValueError("base_sha256 does not match the current source; regenerate or revalidate the plan")
    try:
        original = source_data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Source manuscript is not UTF-8: {}".format(exc)) from exc
    crlf_count = original.count("\r\n")
    carriage_returns = original.count("\r")
    line_feeds = original.count("\n")
    if carriage_returns != crlf_count:
        raise ValueError("Source contains isolated carriage returns; use consistent LF or CRLF line endings")
    if crlf_count and line_feeds != crlf_count:
        raise ValueError("Source mixes LF and CRLF line endings; normalize explicitly before planning")
    newline_style = "crlf" if crlf_count else "lf"
    normalized_original = original.replace("\r\n", "\n")

    text = normalized_original
    operations = plan.get("operations", [])
    if not isinstance(operations, list):
        raise ValueError("operations must be an array")
    applied_operations = []
    for index, operation in enumerate(operations, 1):
        if not isinstance(operation, dict) or operation.get("action") != "replace_text":
            raise ValueError("operation {} must be an object with action=replace_text".format(index))
        expected = normalize_plan_text(operation.get("expected"), "operation {} expected".format(index))
        replacement = normalize_plan_text(operation.get("replacement"), "operation {} replacement".format(index))
        count = operation.get("count", 1)
        reason = operation.get("reason")
        if not isinstance(expected, str) or not expected or not isinstance(replacement, str):
            raise ValueError("operation {} needs nonempty expected text and string replacement".format(index))
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError("operation {} count must be a positive integer".format(index))
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("operation {} needs a reason".format(index))
        actual_count = text.count(expected)
        if actual_count != count:
            raise ValueError("operation {} expected {} occurrence(s), found {}".format(index, count, actual_count))
        text = text.replace(expected, replacement)
        applied_operations.append({
            "operation": index,
            "action": "replace_text",
            "count": count,
            "reason": reason,
            "claim_id": operation.get("claim_id"),
            "record_ids": operation.get("record_ids", []),
        })

    mapping_value = plan.get("number_mapping")
    if mapping_value is None and plan.get("bibliography") is not None:
        raise ValueError("bibliography requires number_mapping")
    marker_changes = []
    mapping = None
    if mapping_value is not None:
        mapping = positive_int_mapping(mapping_value)
        lines = text.splitlines()
        _, _, section, _ = split_manuscript(lines)
        if section is None:
            raise ValueError("A recognizable reference heading is required for bibliography synchronization")
        if section["boundary"] == "unverified_plain_text_to_document_end":
            raise ValueError("Refusing to rebuild an unbounded plain-text reference section; establish an explicit following-section boundary or edit with actual document tools")
        reference_index = section["heading_line"] - 1
        end_index = section["end_line"]
        pre_text, pre_changes = map_citation_markers("\n".join(lines[:reference_index]), mapping)
        post_text, post_changes = map_citation_markers("\n".join(lines[end_index:]), mapping)
        marker_changes = pre_changes + post_changes
        entries = bibliography_records(plan, set(mapping.values()))
        reference_lines = []
        for number in sorted(entries):
            reference_lines.extend(("[{}] {}".format(number, entries[number]), ""))
        pieces = [pre_text.rstrip("\n"), lines[reference_index], "\n".join(reference_lines).rstrip("\n")]
        if post_text.strip():
            pieces.append(post_text.strip("\n"))
        text = "\n\n".join(piece for piece in pieces if piece != "").rstrip() + "\n"
    elif not operations:
        raise ValueError("Plan contains neither text operations nor number_mapping")

    if text == normalized_original:
        raise ValueError("Plan would not change the manuscript")
    output_text = text if newline_style == "lf" else text.replace("\n", "\r\n")
    output_data = output_text.encode("utf-8")
    return output_data, {
        "transaction_schema_version": "1.0",
        "status": "applied",
        "source_path": str(source.resolve()),
        "output_path": str(output.resolve()),
        "source_sha256": actual_hash,
        "output_sha256": sha256_bytes(output_data),
        "source_newline": newline_style,
        "output_newline": newline_style,
        "newline_style_preserved": True,
        "operations": applied_operations,
        "number_mapping": {str(key): value for key, value in sorted(mapping.items())} if mapping else {},
        "citation_marker_changes": marker_changes,
        "dedup_decisions": plan.get("dedup_decisions", []),
        "claim_source_map": plan.get("claim_source_map", []),
        "semantic_verification": "agent_supplied_in_plan_not_independently_checked_by_script",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args(argv)
    output_committed = False
    safe_failure_report = not any(
        paths_alias(args.report, other)
        for other in (args.source, args.plan, args.output)
    )
    try:
        if not args.source.is_file():
            raise ValueError("Source manuscript does not exist: {}".format(args.source))
        if not args.plan.is_file():
            raise ValueError("Plan does not exist: {}".format(args.plan))
        paths = (args.source, args.plan, args.output, args.report)
        for index, first in enumerate(paths):
            for second in paths[index + 1:]:
                if paths_alias(first, second):
                    raise ValueError("Source, plan, output and report must be distinct non-aliased paths: {} and {}".format(first, second))
        if args.output.exists() and not args.output.is_file():
            raise ValueError("Output exists but is not a regular file: {}".format(args.output))
        if args.report.exists() and not args.report.is_file():
            raise ValueError("Report exists but is not a regular file: {}".format(args.report))
        plan_bytes = args.plan.read_bytes()
        plan_hash = sha256_bytes(plan_bytes)
        plan = json.loads(plan_bytes.decode("utf-8-sig"))
        if not isinstance(plan, dict):
            raise ValueError("Plan must be a JSON object")
        output_data, report = apply_plan(args.source, args.output, plan)
        report["plan_sha256"] = plan_hash
        report_data = (json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        old_output = args.output.read_bytes() if args.output.exists() else None
        atomic_write_bytes(args.output, output_data)
        output_committed = True
        try:
            atomic_write_bytes(args.report, report_data)
        except OSError:
            if old_output is None:
                args.output.unlink(missing_ok=True)
            else:
                atomic_write_bytes(args.output, old_output)
            output_committed = False
            raise
    except (OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        failure = {"transaction_schema_version": "1.0", "status": "failed", "error": str(exc), "output_written": output_committed}
        if safe_failure_report:
            try:
                failure_data = (json.dumps(failure, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                atomic_write_bytes(args.report, failure_data)
            except OSError:
                pass
        print("apply_citation_plan: {}".format(exc), file=sys.stderr)
        return 1
    print("Citation plan applied; output={}; report={}".format(args.output, args.report))
    return 0


if __name__ == "__main__":
    sys.exit(main())

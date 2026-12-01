#!/usr/bin/env python3
"""Validate a case result against common output_contract representations.

No third-party packages are required. Unsupported contract constructs are
reported for manual review instead of being treated as validated.
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

TYPE_NAMES = {
    "str": "string",
    "str.": "string",
    "string": "string",
    "text": "string",
    "int": "integer",
    "integer": "integer",
    "float": "number",
    "number": "number",
    "bool": "boolean",
    "boolean": "boolean",
    "dict": "object",
    "object": "object",
    "list": "array",
    "array": "array",
    "null": "null",
}
CONTRACT_KEYS = {
    "$schema",
    "title",
    "description",
    "type",
    "properties",
    "required",
    "additionalProperties",
    "$defs",
    "definitions",
}


def load_object(path, label):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Cannot read {} JSON '{}': {}".format(label, path, exc)) from exc
    if not isinstance(data, dict):
        raise ValueError("{} must be a JSON object: {}".format(label, path))
    return data


def normalize_type(value):
    if isinstance(value, list):
        return [item for item in (normalize_type(entry) for entry in value) if item]
    if not isinstance(value, str):
        return None
    return TYPE_NAMES.get(value.strip().casefold().rstrip("."))


SUPPORTED_SCHEMA_KEYS = {"type", "title", "description", "default", "examples", "required"}


def schema_constraint_warnings(name, specification):
    if not isinstance(specification, dict):
        return []
    unsupported = sorted(set(specification) - SUPPORTED_SCHEMA_KEYS)
    return [
        "Field '{}' has unsupported schema constraint '{}'; manual review is required".format(name, key)
        for key in unsupported
    ]


def contract_fields(contract):
    """Return (field specifications, warnings); each spec has name/type/required."""
    warnings = []
    fields = []
    if contract is None:
        return fields, ["case.json has no output_contract; manual contract review is required"]
    if isinstance(contract, list):
        for index, item in enumerate(contract, 1):
            if isinstance(item, str):
                fields.append({"name": item, "type": None, "required": True})
            elif isinstance(item, dict):
                name = item.get("name", item.get("key", item.get("field")))
                if not isinstance(name, str) or not name:
                    warnings.append("output_contract list item {} has no recognizable name".format(index))
                    continue
                fields.append(
                    {
                        "name": name,
                        "type": normalize_type(item.get("type")),
                        "required": item.get("required", True) is not False,
                    }
                )
            else:
                warnings.append("output_contract list item {} is unsupported".format(index))
        return fields, warnings
    if not isinstance(contract, dict):
        return fields, ["Unsupported output_contract type; manual contract review is required"]
    if isinstance(contract.get("properties"), dict):
        required_raw = contract.get("required", [])
        if isinstance(required_raw, list) and all(isinstance(item, str) for item in required_raw):
            required_names = set(required_raw)
        else:
            required_names = set()
            warnings.append("JSON-Schema-like required must be an array of field names; manual review is required")
        if "additionalProperties" in contract:
            warnings.append("additionalProperties is not enforced; manual review is required")
        for name, specification in contract["properties"].items():
            if isinstance(specification, dict):
                field_type = normalize_type(specification.get("type"))
                if field_type is None and specification.get("type") is not None:
                    warnings.append("Unsupported type for output field '{}'".format(name))
                warnings.extend(schema_constraint_warnings(name, specification))
            else:
                field_type = normalize_type(specification)
            fields.append(
                {
                    "name": name,
                    "type": field_type,
                    "required": name in required_names,
                }
            )
        if not contract.get("required"):
            warnings.append(
                "JSON-Schema-like output_contract has no required list; properties were checked only when present"
            )
        return fields, warnings
    if isinstance(contract.get("fields"), (list, dict)):
        nested = contract["fields"]
        if isinstance(nested, dict):
            nested = [
                {"name": name, **(spec if isinstance(spec, dict) else {"type": spec})}
                for name, spec in nested.items()
            ]
        nested_fields, nested_warnings = contract_fields(nested)
        return nested_fields, nested_warnings
    for name, specification in contract.items():
        if name in CONTRACT_KEYS:
            continue
        if isinstance(specification, dict):
            field_type = normalize_type(specification.get("type"))
            required = specification.get("required", True) is not False
            if field_type is None and specification.get("type") is not None:
                warnings.append("Unsupported type for output field '{}'".format(name))
            warnings.extend(schema_constraint_warnings(name, specification))
        else:
            field_type = normalize_type(specification)
            required = True
            if isinstance(specification, str) and field_type is None:
                warnings.append(
                    "Field '{}' has a descriptive contract value; presence is checked but type needs manual review".format(name)
                )
        fields.append({"name": name, "type": field_type, "required": required})
    return fields, warnings


def matches_type(value, expected):
    if expected is None:
        return True
    if isinstance(expected, list):
        return any(matches_type(value, item) for item in expected)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "null":
        return value is None
    return False


def paths_alias(first, second):
    if first.resolve() == second.resolve():
        return True
    try:
        return os.path.samefile(str(first), str(second))
    except (OSError, ValueError):
        return False


def atomic_write_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temporary), str(path))
    finally:
        if temporary.exists():
            temporary.unlink()


def inside_output(path, output_root):
    try:
        path.resolve().relative_to(output_root.resolve())
        return True
    except ValueError:
        return False


def resolve_output_path(value, output_root):
    path = Path(value)
    if not path.is_absolute():
        path = output_root / path
    return path.resolve()


def uncertainty_entries(value):
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        for key in ("items", "uncertainties", "entries"):
            if isinstance(value.get(key), list):
                return [item for item in value[key] if isinstance(item, dict)]
        if any(key in value for key in ("blocking", "severity", "code", "type")):
            return [value]
        return [item for item in value.values() if isinstance(item, dict)]
    return []


def validate_result(case, result, output_root):
    errors = []
    warnings = []
    checked_fields = []

    def error(code, details):
        errors.append({"code": code, "details": details})

    def warn(code, details):
        warnings.append({"code": code, "details": details})

    case_id = case.get("case_id", case.get("id"))
    if case_id is None:
        error("missing_case_id_in_case", "case.json has neither case_id nor id")
    if "case_id" not in result:
        error("missing_case_id", "result.json must preserve case_id")
    elif case_id is not None and result["case_id"] != case_id:
        error("case_id_mismatch", {"expected": case_id, "actual": result["case_id"]})

    status = result.get("status")
    if status not in ("success", "partial", "failed"):
        error("invalid_status", {"allowed": ["success", "partial", "failed"], "actual": status})
    for name in ("sources", "uncertainty", "changes"):
        if name not in result:
            error("missing_runtime_field", name)
        elif not isinstance(result[name], (list, dict)):
            error("invalid_runtime_field_type", {"field": name, "expected": "array or object"})

    fields, contract_warnings = contract_fields(case.get("output_contract"))
    for message in contract_warnings:
        warn("contract_manual_review", message)
    for specification in fields:
        name = specification["name"]
        if name not in result:
            if specification["required"]:
                error("missing_output_contract_field", name)
            continue
        checked_fields.append(name)
        expected = specification["type"]
        if expected is not None and not matches_type(result[name], expected):
            error(
                "output_contract_type_mismatch",
                {
                    "field": name,
                    "expected": expected,
                    "actual_type": type(result[name]).__name__,
                },
            )

    artifact_paths = []
    artifacts = result.get("artifacts")
    if artifacts is not None:
        if not isinstance(artifacts, list):
            error("invalid_artifacts_type", "artifacts must be an array when present")
        else:
            for index, item in enumerate(artifacts, 1):
                path_value = item if isinstance(item, str) else item.get("path") if isinstance(item, dict) else None
                if not isinstance(path_value, str) or not path_value.strip():
                    error("artifact_path_missing", "artifact {}".format(index))
                else:
                    artifact_paths.append(path_value)
    for name in ("manuscript_path", "output_path", "primary_output_path", "editable_manuscript_path"):
        if isinstance(result.get(name), str) and result[name].strip():
            artifact_paths.append(result[name])
    for name, value in result.items():
        if name in ("sources", "changes"):
            continue
        if name in ("main_result", "result"):
            if (
                isinstance(value, str)
                and "\n" not in value
                and len(value) < 1024
                and Path(value.strip()).suffix.casefold()
                in (".md", ".txt", ".docx", ".json", ".bib", ".ris", ".enw", ".pdf", ".png", ".pptx", ".odt", ".odp")
            ):
                artifact_paths.append(value)
            continue
        if isinstance(value, str) and (
            name.endswith("_file")
            or name.endswith("_path")
            or (
                name
                in (
                    "manuscript",
                    "editable_manuscript",
                    "revised_manuscript",
                    "main_manuscript",
                    "bibliography",
                    "reference_list",
                )
                and Path(value.strip()).suffix.casefold()
                in (".md", ".txt", ".docx", ".json", ".bib", ".ris", ".enw", ".pdf", ".png")
            )
        ):
            artifact_paths.append(value)

    artifact_paths = list(dict.fromkeys(artifact_paths))
    existing_artifacts = 0
    for value in artifact_paths:
        path = resolve_output_path(value, output_root)
        if not inside_output(path, output_root):
            error("artifact_outside_output_root", value)
        elif not path.is_file():
            error("artifact_not_found", value)
        else:
            existing_artifacts += 1
    office_outputs = [
        value for value in artifact_paths
        if Path(value).suffix.casefold() in (".docx", ".pptx", ".odt", ".odp")
    ]
    preview_outputs = [
        value for value in artifact_paths
        if Path(value).suffix.casefold() in (".pdf", ".png", ".jpg", ".jpeg")
    ]
    if status == "success" and office_outputs and not preview_outputs:
        error("office_preview_missing", "Successful Office/slide outputs must declare a real PDF or PNG/JPEG preview artifact")
    main_result = next(
        (
            result[name]
            for name in ("main_result", "result", "outputs", "deliverables")
            if name in result and result[name] not in (None, "", [], {})
        ),
        None,
    )
    if not artifact_paths and main_result is None and status != "failed":
        error("no_main_result_or_artifacts", "Provide a main result or at least one explicit artifact path")
    elif artifact_paths and not existing_artifacts and status != "failed":
        error("no_usable_artifact", "No declared artifact exists under the output root")

    sources = result.get("sources")
    uncertainty = result.get("uncertainty")
    if status == "success" and sources in ([], {}, None):
        error("empty_sources_on_success", "A successful citation result needs traceable sources")
    if status == "success":
        blocking = [
            item
            for item in uncertainty_entries(uncertainty)
            if item.get("blocking") is True or item.get("severity") in ("error", "blocking")
        ]
        if blocking:
            error("blocking_uncertainty_on_success", blocking)
    if status == "partial" and uncertainty in ([], {}, None) and result.get("limitations") in (None, "", [], {}):
        error("partial_without_limits", "A partial result must identify its limits in uncertainty or limitations")

    return {
        "validation_schema_version": "1.0",
        "valid": not errors,
        "case_id": result.get("case_id"),
        "status": status,
        "output_root": str(output_root.resolve()),
        "checked_output_contract_fields": checked_fields,
        "declared_artifact_count": len(artifact_paths),
        "existing_artifact_count": existing_artifacts,
        "errors": errors,
        "warnings": warnings,
        "manual_review_required": bool(contract_warnings),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--output-root", type=Path, default=Path("/app/output"))
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        case = load_object(args.case, "case")
        result = load_object(args.result, "result")
        for input_path in (args.case, args.result):
            if paths_alias(args.report, input_path):
                raise ValueError("Validation report must not alias input '{}'".format(input_path))
        report = validate_result(case, result, args.output_root)
        report_data = (json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        atomic_write_bytes(args.report, report_data)
    except (OSError, ValueError) as exc:
        print("validate_result: {}".format(exc), file=sys.stderr)
        return 1
    print(
        "Result validation: {}; {} error(s), {} warning(s); report={}".format(
            "valid" if report["valid"] else "invalid",
            len(report["errors"]),
            len(report["warnings"]),
            args.report,
        )
    )
    return 0 if report["valid"] else 2


if __name__ == "__main__":
    sys.exit(main())

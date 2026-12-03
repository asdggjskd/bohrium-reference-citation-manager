#!/usr/bin/env python3
"""Deterministic citation audit using only the Python standard library.

The script never edits a manuscript or merges references. It reports numeric
citation structure, embedded-reference alignment, metadata gaps, and duplicate
candidates. Semantic claim support and version relationships require review.
"""

import argparse
import hashlib
import html
import json
import os
import re
import sys
import tempfile
import unicodedata
import zipfile
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree

AUDIT_SCHEMA_VERSION = "1.0"
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s<>\"]+", re.IGNORECASE)
REFERENCE_HEADING_RE = re.compile(
    r"^(?:references|bibliography|reference list|参考文献|参考文献列表|文献目录)$",
    re.IGNORECASE,
)
POST_REFERENCE_HEADING_RE = re.compile(
    r"^(?:appendix(?:\s+[a-z0-9]+)?|appendices|supplementary(?:\s+material|s)?|"
    r"notes?|endnotes?|figure captions?|table captions?|acknowledg(?:e)?ments?|"
    r"附录(?:\s*[A-Z0-9一二三四五六七八九十]+)?|补充材料|注释|尾注|图注|表注|致谢)$",
    re.IGNORECASE,
)
NUMERIC_RE = re.compile(
    r"\[\s*(\d+(?:\s*(?:[,，;；]|[-–—])\s*\d+)*)\s*\]"
)
SUPERSCRIPT_RE = re.compile(
    r"<sup[^>]*>\s*\[?\s*(\d+(?:\s*(?:[,，;；]|[-–—])\s*\d+)*)"
    r"\s*\]?\s*</sup>",
    re.IGNORECASE,
)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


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


def clean_value(value):
    if value is None:
        return None
    value = html.unescape(str(value)).strip()
    while len(value) >= 2 and (
        (value[0] == "{" and value[-1] == "}")
        or (value[0] == '"' and value[-1] == '"')
    ):
        value = value[1:-1].strip()
    return re.sub(r"\s+", " ", value).strip() or None


def normalize_doi(value):
    value = clean_value(value)
    if not value:
        return None
    value = re.sub(
        r"^(?:doi\s*:\s*|https?://(?:dx\.)?doi\.org/)", "", value, flags=re.I
    )
    return value.strip().rstrip(".,;，。；").casefold() or None


def normalize_title(value):
    value = clean_value(value)
    if not value:
        return None
    value = unicodedata.normalize("NFKC", value.replace("{", "").replace("}", ""))
    return "".join(ch for ch in value.casefold() if ch.isalnum()) or None


def normalize_work_type(value):
    normalized = normalize_title(value)
    aliases = {
        "article": "journal_article",
        "journalarticle": "journal_article",
        "jour": "journal_article",
        "book": "book",
        "wholebook": "book",
        "inproceedings": "conference_paper",
        "conferencepaper": "conference_paper",
        "cproc": "conference_paper",
        "phdthesis": "thesis",
        "mastersthesis": "thesis",
        "thes": "thesis",
        "techreport": "report",
        "rprt": "report",
    }
    return aliases.get(normalized, normalized)


def normalize_person(value):
    value = clean_value(value)
    if not value:
        return None
    value = value.replace("{", "").replace("}", "").strip()
    if "," in value:
        value = value.split(",", 1)[0]
    elif " " in value:
        value = value.split()[-1]
    return normalize_title(value)


def extract_year(value):
    if value is None:
        return None
    match = re.search(r"(?:18|19|20|21)\d{2}", str(value))
    return match.group(0) if match else None


def extract_doi(value):
    if not value:
        return None
    match = DOI_RE.search(str(value))
    return match.group(0) if match else None


def author_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        result = []
        for item in value:
            if isinstance(item, dict):
                name = item.get("name")
                if not name:
                    name = " ".join(
                        str(item.get(key, "")).strip()
                        for key in ("given", "family")
                        if item.get(key)
                    )
                if name:
                    result.append(str(name))
            elif item is not None:
                result.append(str(item))
        return result
    if isinstance(value, dict):
        return author_list([value])
    return [part.strip() for part in re.split(r"\s+and\s+", str(value), flags=re.I) if part.strip()]


def infer_embedded_title(raw):
    """Conservatively recover common GB/T or APA display titles."""
    match = re.search(
        r"\.\s*([^.]+?)\[(?:J|M|C|D|R|EB|OL|S|P|N)(?:/[A-Z]+)?\]",
        raw,
        flags=re.I,
    )
    if match:
        return clean_value(match.group(1))
    match = re.search(
        r"\(\s*(?:18|19|20|21)\d{2}[^)]*\)\.\s*(.+?)\.\s+", raw
    )
    return clean_value(match.group(1)) if match else None


def make_record(record_id, source_file, locator, raw, fields=None, number=None, key=None):
    fields = fields or {}
    authors = fields.get("authors")
    if authors is None:
        authors = author_list(fields.get("author"))
    elif not isinstance(authors, list):
        authors = author_list(authors)
    doi = fields.get("doi") or extract_doi(raw)
    title = clean_value(fields.get("title")) or infer_embedded_title(raw)
    record = {
        "record_id": record_id,
        "source_file": str(source_file),
        "locator": locator,
        "reference_number": number,
        "entry_key": key,
        "type": clean_value(fields.get("type")),
        "title": title,
        "authors": [str(item) for item in authors],
        "year": extract_year(fields.get("year") or fields.get("date") or raw),
        "venue": clean_value(fields.get("venue") or fields.get("journal") or fields.get("booktitle")),
        "volume": clean_value(fields.get("volume")),
        "issue": clean_value(fields.get("issue") or fields.get("number")),
        "pages": clean_value(fields.get("pages")),
        "article_number": clean_value(fields.get("article_number") or fields.get("eid")),
        "url": clean_value(fields.get("url")),
        "publisher": clean_value(fields.get("publisher")),
        "address": clean_value(fields.get("address") or fields.get("place")),
        "edition": clean_value(fields.get("edition")),
        "date": clean_value(fields.get("date")),
        "language": clean_value(fields.get("language")),
        "isbn": clean_value(fields.get("isbn")),
        "issn": clean_value(fields.get("issn")),
        "doi": clean_value(doi),
        "normalized_doi": normalize_doi(doi),
        "normalized_title": normalize_title(title),
        "original_fields": fields,
        "raw": raw.strip(),
    }
    return record


def read_docx_lines(path):
    try:
        with zipfile.ZipFile(str(path)) as archive:
            data = archive.read("word/document.xml")
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        raise ValueError("Cannot read DOCX main document: {}".format(exc)) from exc
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise ValueError("Invalid DOCX document XML: {}".format(exc)) from exc
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraph_tag = namespace + "p"
    run_tag = namespace + "r"

    def direct_runs(node):
        for child in node:
            if child.tag == paragraph_tag:
                continue
            if child.tag == run_tag:
                yield child
            else:
                yield from direct_runs(child)

    lines = []
    for paragraph in root.iter(paragraph_tag):
        pieces = []
        superscript_parts = []

        def flush_superscript():
            if superscript_parts:
                pieces.append("<sup>" + "".join(superscript_parts) + "</sup>")
                superscript_parts.clear()

        for run in direct_runs(paragraph):
            run_pieces = []
            for node in run.iter():
                if node.tag == namespace + "t" and node.text:
                    run_pieces.append(node.text)
                elif node.tag == namespace + "tab":
                    run_pieces.append("\t")
                elif node.tag in (namespace + "br", namespace + "cr"):
                    run_pieces.append("\n")
            run_text = "".join(run_pieces)
            if not run_text:
                continue
            properties = run.find(namespace + "rPr")
            alignment = properties.find(namespace + "vertAlign") if properties is not None else None
            is_superscript = (
                alignment is not None
                and alignment.get(namespace + "val", "").casefold() == "superscript"
            )
            if is_superscript:
                if (
                    superscript_parts
                    and superscript_parts[-1].rstrip().endswith("]")
                    and run_text.lstrip().startswith("[")
                ):
                    flush_superscript()
                superscript_parts.append(run_text)
            else:
                flush_superscript()
                pieces.append(run_text)
        flush_superscript()
        text = "".join(pieces)
        lines.extend(text.splitlines() or [""])
    return lines


def read_manuscript(path):
    if path.suffix.casefold() == ".docx":
        return read_docx_lines(path)
    if path.suffix.casefold() not in (".md", ".markdown", ".txt", ".text"):
        raise ValueError(
            "Unsupported manuscript format '{}'; use .md, .txt, or .docx".format(path.suffix)
        )
    try:
        return path.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeDecodeError as exc:
        raise ValueError("Manuscript is not valid UTF-8: {}".format(exc)) from exc


def heading_title(line):
    match = re.match(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$", line)
    if match:
        title = match.group(2).strip()
    else:
        title = line.strip()
    title = re.sub(r"^(?:第?[0-9一二三四五六七八九十]+[.、章节]?\s*)", "", title).strip()
    return title.rstrip(":：").strip()


def mask_markdown_code(lines):
    """Blank fenced/inline code while preserving line and column positions."""
    masked_lines = []
    fence = None
    for line in lines:
        fence_match = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence is not None:
            masked_lines.append(" " * len(line))
            if fence_match and fence_match.group(1)[0] == fence[0] and len(fence_match.group(1)) >= fence[1]:
                fence = None
            continue
        if fence_match:
            marker = fence_match.group(1)
            fence = (marker[0], len(marker))
            masked_lines.append(" " * len(line))
            continue
        masked_lines.append(re.sub(r"(`+)([^\n]*?)\1", lambda match: " " * len(match.group(0)), line))
    return masked_lines


def split_manuscript(lines):
    structural_lines = mask_markdown_code(lines)
    reference_start = None
    markdown_level = None
    for index, line in enumerate(structural_lines):
        markdown = re.match(r"^\s*(#{1,6})\s+", line)
        title = heading_title(line)
        if REFERENCE_HEADING_RE.fullmatch(title):
            reference_start = index
            markdown_level = len(markdown.group(1)) if markdown else None
            break
    if reference_start is None:
        return lines, [], None, list(range(1, len(lines) + 1))
    end = len(lines)
    boundary = "markdown_level_or_document_end" if markdown_level is not None else "unverified_plain_text_to_document_end"
    if markdown_level is not None:
        for index in range(reference_start + 1, len(lines)):
            match = re.match(r"^\s*(#{1,6})\s+", structural_lines[index])
            if match and len(match.group(1)) <= markdown_level:
                end = index
                boundary = "markdown_level"
                break
    else:
        # Plain text and the current DOCX text adapter do not expose reliable
        # outline levels. Recognize only explicit post-reference headings; never
        # claim arbitrary trailing text was audited when no boundary is known.
        for index in range(reference_start + 1, len(lines)):
            if POST_REFERENCE_HEADING_RE.fullmatch(heading_title(structural_lines[index])):
                end = index
                boundary = "recognized_post_reference_heading"
                break
    body_lines = lines[:reference_start] + lines[end:]
    body_line_numbers = list(range(1, reference_start + 1)) + list(
        range(end + 1, len(lines) + 1)
    )
    return (
        body_lines,
        lines[reference_start + 1 : end],
        {
            "heading_line": reference_start + 1,
            "heading": lines[reference_start].strip(),
            "end_line": end,
            "boundary": boundary,
            "post_reference_content_audited": end < len(lines) and boundary != "unverified_plain_text_to_document_end",
        },
        body_line_numbers,
    )


def parse_embedded_references(lines, source_file, line_offset=0, id_prefix="embedded"):
    records = []
    current = None
    start_pattern = re.compile(r"^\s*(?:\[(\d+)\]|(\d+)[.)、])\s+(.+?)\s*$")
    for index, line in enumerate(lines):
        match = start_pattern.match(line)
        if match:
            if current:
                records.append(current)
            number = int(match.group(1) or match.group(2))
            current = {
                "number": number,
                "line": line_offset + index + 1,
                "parts": [match.group(3)],
            }
        elif current and line.strip():
            current["parts"].append(line.strip())
    if current:
        records.append(current)
    result = []
    for index, item in enumerate(records, 1):
        raw = " ".join(item["parts"])
        result.append(
            make_record(
                "{}:{}".format(id_prefix, index),
                source_file,
                "line {}".format(item["line"]),
                raw,
                number=item["number"],
            )
        )
    return result


def split_top_level(text, delimiter=","):
    parts = []
    start = 0
    stack = []
    quote = False
    escaped = False
    pairs = {"}": "{", ")": "("}
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == '"':
            quote = not quote
            continue
        if not quote:
            if char in "{(":
                stack.append(char)
            elif char in "})" and stack and stack[-1] == pairs[char]:
                stack.pop()
            elif char == delimiter and not stack:
                parts.append(text[start:index])
                start = index + 1
    parts.append(text[start:])
    return parts


def parse_bibtex(text, source_file):
    records = []
    pattern = re.compile(r"@(\w+)\s*([({])")
    position = 0
    while True:
        match = pattern.search(text, position)
        if not match:
            break
        entry_type = match.group(1).casefold()
        opener = match.group(2)
        closer = "}" if opener == "{" else ")"
        depth = 1
        index = match.end()
        escaped = False
        while index < len(text) and depth:
            char = text[index]
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == opener:
                depth += 1
            elif char == closer:
                depth -= 1
            index += 1
        if depth:
            raise ValueError("Unclosed BibTeX entry starting at character {}".format(match.start()))
        content = text[match.end() : index - 1]
        position = index
        if entry_type in ("comment", "preamble", "string"):
            continue
        pieces = split_top_level(content)
        if not pieces:
            continue
        key = pieces[0].strip()
        fields = {"type": entry_type}
        for piece in pieces[1:]:
            if "=" not in piece:
                continue
            name, value = piece.split("=", 1)
            fields[name.strip().casefold()] = clean_value(value)
        fields["authors"] = author_list(fields.get("author"))
        records.append(
            make_record(
                "bib:{}".format(key or len(records) + 1),
                source_file,
                "entry {}".format(key or len(records) + 1),
                text[match.start() : index],
                fields,
                key=key or None,
            )
        )
    return records


def tag_values(record, *tags):
    values = []
    for tag in tags:
        values.extend(record.get(tag, []))
    return values


def first_tag(record, *tags):
    values = tag_values(record, *tags)
    return values[0] if values else None


def records_from_tags(tagged, source_file, kind):
    records = []
    for index, item in enumerate(tagged, 1):
        if kind == "ris":
            fields = {
                "type": first_tag(item, "TY"),
                "title": first_tag(item, "TI", "T1"),
                "authors": tag_values(item, "AU", "A1"),
                "year": first_tag(item, "PY", "Y1", "DA"),
                "venue": first_tag(item, "JO", "JF", "T2"),
                "volume": first_tag(item, "VL"),
                "issue": first_tag(item, "IS"),
                "doi": first_tag(item, "DO"),
                "url": first_tag(item, "UR"),
            }
            start = first_tag(item, "SP")
            end = first_tag(item, "EP")
            fields["pages"] = "-".join(part for part in (start, end) if part) or None
        else:
            fields = {
                "type": first_tag(item, "%0"),
                "title": first_tag(item, "%T"),
                "authors": tag_values(item, "%A"),
                "year": first_tag(item, "%D"),
                "venue": first_tag(item, "%J", "%B"),
                "volume": first_tag(item, "%V"),
                "issue": first_tag(item, "%N"),
                "pages": first_tag(item, "%P"),
                "doi": first_tag(item, "%R"),
                "url": first_tag(item, "%U"),
            }
        fields["original_tags"] = {tag: list(values) for tag, values in item.items()}
        raw = "\n".join(
            "{}  - {}".format(tag, value) if kind == "ris" else "{} {}".format(tag, value)
            for tag, values in item.items()
            for value in values
        )
        records.append(
            make_record(
                "{}:{}".format(kind, index),
                source_file,
                "record {}".format(index),
                raw,
                fields,
            )
        )
    return records


def parse_ris(text, source_file):
    tagged = []
    current = None
    last_tag = None
    for line in text.splitlines():
        match = re.match(r"^([A-Z][A-Z0-9])  - ?(.*)$", line)
        if match:
            tag, value = match.group(1), match.group(2).strip()
            if tag == "TY":
                if current:
                    tagged.append(current)
                current = defaultdict(list)
            if current is None:
                continue
            current[tag].append(value)
            last_tag = tag
            if tag == "ER":
                tagged.append(current)
                current = None
                last_tag = None
        elif current is not None and last_tag and line.strip():
            current[last_tag][-1] += " " + line.strip()
    if current:
        tagged.append(current)
    return records_from_tags(tagged, source_file, "ris")


def parse_endnote(text, source_file):
    tagged = []
    current = None
    last_tag = None
    for line in text.splitlines():
        match = re.match(r"^(%[A-Z0-9])\s?(.*)$", line)
        if match:
            tag, value = match.group(1), match.group(2).strip()
            if tag == "%0" and current:
                tagged.append(current)
                current = None
            if current is None:
                current = defaultdict(list)
            current[tag].append(value)
            last_tag = tag
        elif current is not None and last_tag and line.strip():
            current[last_tag][-1] += " " + line.strip()
    if current:
        tagged.append(current)
    return records_from_tags(tagged, source_file, "endnote")


def parse_json_records(text, source_file):
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("references", data.get("items", data.get("records")))
    if not isinstance(data, list):
        raise ValueError("JSON library must be a list or contain references/items/records list")
    records = []
    for index, item in enumerate(data, 1):
        if not isinstance(item, dict):
            raise ValueError("JSON reference {} is not an object".format(index))
        fields = dict(item)
        fields["authors"] = author_list(item.get("authors", item.get("author")))
        fields["issue"] = item.get("issue", item.get("number"))
        fields["venue"] = item.get("venue", item.get("journal", item.get("booktitle")))
        key = item.get("id", item.get("key"))
        number = None
        if isinstance(key, int) or (isinstance(key, str) and key.isdigit()):
            number = int(key)
        records.append(
            make_record(
                "json:{}".format(index),
                source_file,
                "record {}".format(index),
                json.dumps(item, ensure_ascii=False, sort_keys=True),
                fields,
                number=number,
                key=str(key) if key is not None else None,
            )
        )
    return records


def parse_library(path):
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Library is not valid UTF-8: {}".format(exc)) from exc
    suffix = path.suffix.casefold()
    if suffix in (".bib", ".bibtex") or re.search(r"@\w+\s*[({]", text):
        records = parse_bibtex(text, str(path))
    elif suffix == ".ris" or re.search(r"(?m)^TY  -", text):
        records = parse_ris(text, str(path))
    elif suffix in (".enw", ".endnote") or re.search(r"(?m)^%0\s", text):
        records = parse_endnote(text, str(path))
    elif suffix == ".json":
        records = parse_json_records(text, str(path))
    elif suffix in (".md", ".markdown", ".txt", ".text"):
        records = parse_embedded_references(text.splitlines(), str(path), id_prefix="text-library")
    else:
        raise ValueError(
            "Unsupported library format '{}'; use BibTeX, RIS, EndNote, JSON, or numbered UTF-8 text".format(suffix)
        )
    return records


def expand_numbers(content):
    numbers = []
    problems = []
    for component in re.split(r"[,，;；]", content):
        component = component.strip()
        range_match = re.fullmatch(r"(\d+)\s*[-–—]\s*(\d+)", component)
        if range_match:
            start, end = int(range_match.group(1)), int(range_match.group(2))
            if end < start:
                problems.append("descending range {}".format(component))
            elif end - start > 500:
                problems.append("range too large {}".format(component))
            else:
                numbers.extend(range(start, end + 1))
        elif component.isdigit():
            numbers.append(int(component))
        elif component:
            problems.append("unparsed component {}".format(component))
    return numbers, problems


def citation_occurrences(body_lines, line_numbers=None):
    occurrences = []
    problems = []
    line_numbers = line_numbers or list(range(1, len(body_lines) + 1))
    if len(line_numbers) != len(body_lines):
        raise ValueError("Internal line-number mapping length mismatch")
    masked_lines = mask_markdown_code(body_lines)
    for line_index, line in enumerate(masked_lines, 1):
        original_line = line_numbers[line_index - 1]
        source_line = body_lines[line_index - 1]
        superscript_spans = []
        matches = []
        for match in SUPERSCRIPT_RE.finditer(line):
            superscript_spans.append(match.span())
            matches.append((match, "superscript"))
        for match in NUMERIC_RE.finditer(line):
            if any(start <= match.start() < end for start, end in superscript_spans):
                continue
            matches.append((match, "bracket"))
        for match, form in sorted(matches, key=lambda item: item[0].start()):
            numbers, number_problems = expand_numbers(match.group(1))
            for problem in number_problems:
                problems.append({"line": original_line, "problem": problem})
            occurrences.append(
                {
                    "marker": match.group(0),
                    "form": form,
                    "line": original_line,
                    "column": match.start() + 1,
                    "numbers": numbers,
                    "context": source_line.strip()[:300],
                }
            )
    return occurrences, problems


def duplicate_candidates(records, scope):
    groups = []
    by_doi = defaultdict(list)
    by_title = defaultdict(list)
    for record in records:
        if record["normalized_doi"]:
            by_doi[record["normalized_doi"]].append(record["record_id"])
        if record["normalized_title"]:
            by_title[record["normalized_title"]].append(record["record_id"])
    record_by_id = {record["record_id"]: record for record in records}
    for doi, ids in sorted(by_doi.items()):
        if len(ids) < 2:
            continue
        members = [record_by_id[item] for item in ids]
        titles = {item["normalized_title"] for item in members if item["normalized_title"]}
        years = {item["year"] for item in members if item["year"]}
        first_authors = {
            normalize_person(item["authors"][0])
            for item in members
            if item["authors"]
        }
        work_types = {
            normalize_work_type(item["type"])
            for item in members
            if item["type"]
        }
        conflicts = []
        if len(titles) > 1:
            conflicts.append("title")
        if len(years) > 1:
            conflicts.append("year")
        if len(first_authors) > 1:
            conflicts.append("first_author")
        if len(work_types) > 1:
            conflicts.append("type")
        groups.append(
            {
                "scope": scope,
                "kind": "same_doi",
                "key": doi,
                "record_ids": sorted(ids),
                "conflicts": conflicts,
                "auto_merge_safe": not conflicts,
                "required_action": "review_conflict" if conflicts else "merge_with_provenance",
            }
        )
    for title, ids in sorted(by_title.items()):
        if len(ids) < 2:
            continue
        members = [record_by_id[item] for item in ids]
        dois = {item["normalized_doi"] for item in members if item["normalized_doi"]}
        groups.append(
            {
                "scope": scope,
                "kind": "same_normalized_title",
                "key": title,
                "record_ids": sorted(ids),
                "distinct_dois": sorted(dois),
                "auto_merge_safe": False,
                "required_action": "review_version_and_metadata",
            }
        )
    return groups


def reconcile_embedded_with_library(embedded, libraries):
    """Build an evidence-labelled crosswalk; a shared number alone is not identity."""
    if not libraries:
        return []
    crosswalk = []
    for source in embedded:
        doi_matches = sorted(
            {
                record["record_id"]
                for record in libraries
                if source["normalized_doi"]
                and record["normalized_doi"] == source["normalized_doi"]
            }
        )
        title_matches = sorted(
            {
                record["record_id"]
                for record in libraries
                if source["normalized_title"]
                and record["normalized_title"] == source["normalized_title"]
            }
        )
        number_matches = sorted(
            {
                record["record_id"]
                for record in libraries
                if source["reference_number"] is not None
                and record["reference_number"] == source["reference_number"]
            }
        )
        matched = None
        status = "unmapped"
        if doi_matches and title_matches:
            combined = sorted(set(doi_matches).intersection(title_matches))
            if not combined:
                status = "metadata_mismatch"
            elif len(combined) == 1:
                matched, status = combined[0], "doi_and_title_match"
            else:
                status = "ambiguous_match"
        elif doi_matches:
            if len(doi_matches) == 1:
                matched, status = doi_matches[0], "doi_match"
            else:
                status = "ambiguous_match"
        elif title_matches:
            if len(title_matches) == 1:
                matched, status = title_matches[0], "title_match_requires_review"
            else:
                status = "ambiguous_match"
        elif number_matches:
            status = "number_only_unverified"
        if matched:
            target = next(record for record in libraries if record["record_id"] == matched)
            if (
                source["normalized_doi"]
                and target["normalized_doi"]
                and source["normalized_doi"] != target["normalized_doi"]
            ) or (
                source["normalized_title"]
                and target["normalized_title"]
                and source["normalized_title"] != target["normalized_title"]
            ):
                status = "metadata_mismatch"
                matched = None
        if matched and number_matches and matched not in number_matches:
            status = "metadata_mismatch"
            matched = None
        crosswalk.append(
            {
                "embedded_record_id": source["record_id"],
                "reference_number": source["reference_number"],
                "canonical_record_id": matched,
                "status": status,
                "doi_match_ids": doi_matches,
                "title_match_ids": title_matches,
                "same_number_ids": number_matches,
                "identity_rule": "DOI/title evidence required; shared number alone is not sufficient",
            }
        )
    return crosswalk


def build_audit(manuscript_path, library_paths):
    manuscript_path = manuscript_path.resolve()
    lines = read_manuscript(manuscript_path)
    body_lines, reference_lines, reference_section, body_line_numbers = split_manuscript(lines)
    embedded = parse_embedded_references(
        reference_lines,
        manuscript_path,
        line_offset=(reference_section["heading_line"] if reference_section else 0),
        id_prefix="embedded",
    )
    libraries = []
    used_record_ids = defaultdict(int)
    for library_ordinal, library_path in enumerate(library_paths, 1):
        parsed_records = parse_library(library_path.resolve())
        for record in parsed_records:
            source_record_id = record["record_id"]
            base_id = "library{}:{}".format(library_ordinal, source_record_id)
            used_record_ids[base_id] += 1
            if used_record_ids[base_id] > 1:
                record["record_id"] = "{}:duplicate{}".format(
                    base_id, used_record_ids[base_id]
                )
            else:
                record["record_id"] = base_id
            record["source_record_id"] = source_record_id
            libraries.append(record)
    occurrences, citation_problems = citation_occurrences(body_lines, body_line_numbers)
    for index, occurrence in enumerate(occurrences, 1):
        occurrence["occurrence_id"] = "citation:{:04d}".format(index)
    crosswalk = reconcile_embedded_with_library(embedded, libraries)
    canonical_by_number = {
        item["reference_number"]: item["canonical_record_id"] for item in crosswalk
    }
    for occurrence in occurrences:
        occurrence["canonical_record_ids"] = {
            str(number): canonical_by_number.get(number) for number in occurrence["numbers"]
        }
    cited_numbers = []
    for occurrence in occurrences:
        cited_numbers.extend(occurrence["numbers"])
    first_appearance = list(dict.fromkeys(cited_numbers))
    embedded_numbers = [record["reference_number"] for record in embedded]
    library_numbers = [
        record["reference_number"] for record in libraries if record["reference_number"] is not None
    ]
    available_numbers = embedded_numbers if embedded_numbers else library_numbers
    cited_set = set(cited_numbers)
    available_set = set(available_numbers)
    missing = sorted(cited_set - available_set) if available_numbers else []
    uncited = sorted(available_set - cited_set) if available_numbers else []
    gaps = []
    if available_numbers:
        gaps = sorted(set(range(1, max(available_numbers) + 1)) - available_set)
    expected_order = list(range(1, len(first_appearance) + 1))
    order_mismatch = bool(available_numbers) and first_appearance != expected_order
    issues = []
    post_reference_coverage = reference_section is None or reference_section["boundary"] != "unverified_plain_text_to_document_end"

    def add_issue(code, severity, details, locator=None):
        item = {"code": code, "severity": severity, "details": details}
        if locator is not None:
            item["locator"] = locator
        issues.append(item)

    if not occurrences:
        add_issue(
            "no_numeric_citations_detected",
            "warning",
            "No bracketed or HTML-superscript numeric markers were found; author-date and other styles require Agent review.",
        )
    if not post_reference_coverage:
        add_issue(
            "post_reference_boundary_unverified",
            "warning",
            "Plain-text/DOCX reference content has no recognized following-section boundary; inspect appendices, notes and captions with actual document tools.",
        )
    for problem in citation_problems:
        add_issue("invalid_numeric_marker", "error", problem["problem"], "line {}".format(problem["line"]))
    if missing:
        add_issue("citations_without_reference_number", "error", {"numbers": missing})
    if uncited:
        add_issue("reference_numbers_not_cited", "error", {"numbers": uncited})
    if gaps:
        add_issue("noncontiguous_reference_numbers", "error", {"missing_numbers": gaps})
    if order_mismatch:
        add_issue(
            "first_appearance_order_mismatch",
            "error",
            {"observed": first_appearance, "expected": expected_order},
        )
    if len(available_numbers) != len(available_set):
        add_issue("duplicate_reference_numbers", "error", {"numbers": available_numbers})
    if not available_numbers and occurrences:
        add_issue(
            "numeric_alignment_not_determinable",
            "warning",
            "No numbered reference list was parsed; map citation numbers to library keys before judging missing or unused entries.",
        )
    for record in libraries:
        missing_fields = [
            field
            for field, present in (
                ("title", bool(record["title"])),
                ("authors", bool(record["authors"])),
                ("year", bool(record["year"])),
            )
            if not present
        ]
        if missing_fields:
            add_issue(
                "incomplete_core_metadata",
                "warning",
                {"missing_fields": missing_fields, "record_id": record["record_id"]},
                record["locator"],
            )
    for item in crosswalk:
        if item["status"] == "metadata_mismatch":
            add_issue(
                "manuscript_library_metadata_mismatch",
                "error",
                item,
            )
        elif item["status"] == "ambiguous_match":
            add_issue("manuscript_library_ambiguous_match", "review", item)
        elif item["status"] in ("unmapped", "number_only_unverified"):
            add_issue("manuscript_library_unverified_mapping", "warning", item)
    if manuscript_path.suffix.casefold() == ".docx":
        add_issue(
            "docx_partial_coverage",
            "warning",
            "Only word/document.xml text and directly formatted w:vertAlign=superscript runs were audited. Character-style superscript, fields, headers, footnotes, endnotes, comments, tracked changes and other native formatting require separate inspection; strict exit zero alone cannot justify case success.",
        )
    groups = duplicate_candidates(libraries, "library") + duplicate_candidates(embedded, "embedded")
    for group in groups:
        if group["kind"] == "same_doi":
            code = "conflicting_duplicate_doi" if group["conflicts"] else "duplicate_doi"
            severity = "error" if group["conflicts"] else "review"
        else:
            code = "possible_duplicate_title"
            severity = "review"
        add_issue(code, severity, group)
    inputs = [
        {
            "role": "manuscript",
            "path": str(manuscript_path),
            "sha256": sha256_bytes(manuscript_path.read_bytes()),
            "bytes": manuscript_path.stat().st_size,
        }
    ]
    for library_path in library_paths:
        resolved = library_path.resolve()
        inputs.append(
            {
                "role": "library",
                "path": str(resolved),
                "sha256": sha256_bytes(resolved.read_bytes()),
                "bytes": resolved.stat().st_size,
            }
        )
    error_count = sum(issue["severity"] == "error" for issue in issues)
    warning_count = sum(issue["severity"] == "warning" for issue in issues)
    review_count = sum(issue["severity"] == "review" for issue in issues)
    unresolved_crosswalk_count = sum(
        item["status"] not in ("doi_and_title_match", "doi_match")
        for item in crosswalk
    )
    resolved_gate_passed = bool(embedded) and len(crosswalk) == len(embedded) and unresolved_crosswalk_count == 0
    return {
        "audit_schema_version": AUDIT_SCHEMA_VERSION,
        "audit_status": "completed",
        "semantic_verification": "not_performed_by_script",
        "coverage": {
            "numeric_citation_text": True,
            "content_after_reference_section": post_reference_coverage,
            "manuscript_library_crosswalk": bool(crosswalk),
            "docx_main_document_only": manuscript_path.suffix.casefold() == ".docx",
            "docx_direct_superscript_runs": manuscript_path.suffix.casefold() == ".docx",
            "native_docx_formatting_and_fields": False,
            "author_date_and_footnote_semantics": False,
            "claim_source_semantics": False,
            "note": "A completed structural audit is not equivalent to full case success.",
        },
        "inputs": inputs,
        "reference_section": reference_section,
        "citation_occurrences": occurrences,
        "embedded_references": embedded,
        "library_records": libraries,
        "manuscript_library_crosswalk": crosswalk,
        "numbering": {
            "first_appearance": first_appearance,
            "available_numbers": sorted(available_set),
            "missing_reference_numbers": missing,
            "uncited_reference_numbers": uncited,
            "numbering_gaps": gaps,
            "first_appearance_order_mismatch": order_mismatch,
        },
        "duplicate_candidates": groups,
        "issues": issues,
        "summary": {
            "citation_occurrences": len(occurrences),
            "individual_citation_numbers": len(cited_numbers),
            "unique_citation_numbers": len(cited_set),
            "embedded_reference_count": len(embedded),
            "library_record_count": len(libraries),
            "duplicate_candidate_group_count": len(groups),
            "unresolved_crosswalk_count": unresolved_crosswalk_count,
            "resolved_gate_passed": resolved_gate_passed,
            "error_count": error_count,
            "warning_count": warning_count,
            "review_count": review_count,
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manuscript", required=True, type=Path)
    parser.add_argument("--library", action="append", default=[], type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return exit code 2 when the completed audit contains error-severity issues.",
    )
    parser.add_argument(
        "--require-resolved",
        action="store_true",
        help="Return exit code 2 when any embedded reference lacks a unique DOI-based library mapping.",
    )
    args = parser.parse_args(argv)
    try:
        if not args.manuscript.is_file():
            raise ValueError("Manuscript does not exist or is not a file: {}".format(args.manuscript))
        for library in args.library:
            if not library.is_file():
                raise ValueError("Library does not exist or is not a file: {}".format(library))
        for input_path in [args.manuscript] + list(args.library):
            if paths_alias(args.output, input_path):
                raise ValueError("Audit output must not alias an input file: {}".format(input_path))
        audit = build_audit(args.manuscript, args.library)
        output_data = (json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        atomic_write_bytes(args.output, output_data)
    except (OSError, ValueError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
        print("citation_audit: {}".format(exc), file=sys.stderr)
        return 1
    print(
        "Audit completed: {} error(s), {} warning(s), {} review item(s); output={}".format(
            audit["summary"]["error_count"],
            audit["summary"]["warning_count"],
            audit["summary"]["review_count"],
            args.output,
        )
    )
    if args.strict and audit["summary"]["error_count"]:
        return 2
    if args.require_resolved and not audit["summary"]["resolved_gate_passed"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

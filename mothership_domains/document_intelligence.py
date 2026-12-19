"""Document intelligence: extraction that carries its evidence.

OCR / layout parsing for scans is a host seam.  For text the host
hands over, every extracted field must point at a verbatim quote
with a character offset that actually contains the value -- an
extraction without a checkable location is a guess wearing a
uniform.  Deterministic extractors (dates, amounts, markdown
tables, sections) run locally; model-proposed fields go through
the same quote gate.
"""
import datetime
import re

from ._common import (JsonStore, PatternError, SEAM_LABEL, clean,
                      now, sha256_text)

__all__ = ["DocumentIntelligence"]

_DATE_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|"
    r"Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{4}\b")
_AMOUNT_RE = re.compile(
    r"\b(?:Rp|IDR|USD|\$)\s?\d[\d.,]*\b|\b\d[\d.,]*\s?"
    r"(?:rupiah|dollars?)\b", re.I)


def _validate_date_value(value):
    """ISO-shaped dates must be real dates (2026-99-99 is not
    verified extraction, P1-5)."""
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value)
    if match:
        try:
            datetime.date(*(int(g) for g in match.groups()))
        except ValueError:
            raise PatternError(
                f"impossible calendar date: {value}")


class DocumentIntelligence:
    def __init__(self, path):
        self.store = JsonStore(path, "domain-documents")

    def ingest(self, doc_ref, text, doc_type="text", ts=None):
        if not isinstance(text, str) or len(text.strip()) < 8:
            raise PatternError("document text is required")
        if len(text) > 2_000_000:
            raise PatternError("document exceeds 2 MB cap")
        sections = []
        current = {"heading": "(preamble)", "start": 0}
        offset = 0
        for line in text.splitlines(keepends=True):
            if line.startswith("#"):
                current["end"] = offset
                if current["end"] > current["start"]:
                    sections.append(current)
                current = {"heading": line.strip("# ").strip()
                           or "(untitled)", "start": offset}
            offset += len(line)
        current["end"] = len(text)
        sections.append(current)
        item = {"id": self.store.next_id("document"),
                "status": "ingested",
                "doc_ref": clean(doc_ref, "doc_ref", 500),
                "doc_type": clean(doc_type, "doc_type", 50),
                "doc_sha256": sha256_text(text), "chars": len(text),
                "sections": sections, "extractions": [],
                "ocr": SEAM_LABEL, "ingested_at": now(ts)}
        # Text itself is not duplicated into the store; the host
        # keeps the document, we keep the pin + evidence offsets.
        self.store.put(item, "document.ingest", ts=ts)
        return item

    def _check_quote(self, item, text, value, quote):
        if sha256_text(text) != item["doc_sha256"]:
            raise PatternError(
                "text does not match the ingested document pin")
        quote = clean(quote, "quote", 2000)
        start = text.find(quote)
        if start < 0:
            raise PatternError("quote is not verbatim in document")
        # Whole-token binding (P1-5): value "10" inside quote
        # "total 1000" is a substring accident, not extraction.
        if not re.search(
                r"(?<![\w.\-])" + re.escape(value)
                + r"(?![\w.\-])", quote):
            raise PatternError(
                "extracted value does not appear as a whole "
                "token inside its quote")
        _validate_date_value(value)
        return {"quote": quote, "quote_sha256": sha256_text(quote),
                "offset": start}

    def extract_field(self, document_id, text, field, value, quote,
                      ts=None):
        item = self.store.get(document_id)
        value = clean(str(value), "value", 500)
        evidence = self._check_quote(item, text, value, quote)
        extraction = {"field": clean(field, "field", 100),
                      "value": value, "status": "verified",
                      **evidence, "extracted_at": now(ts)}
        item["extractions"].append(extraction)
        self.store.put(item, "document.extract", ts=ts)
        return extraction

    def extract_patterns(self, document_id, text, ts=None):
        item = self.store.get(document_id)
        if sha256_text(text) != item["doc_sha256"]:
            raise PatternError(
                "text does not match the ingested document pin")
        found = []
        for field, pattern in (("date", _DATE_RE),
                               ("amount", _AMOUNT_RE)):
            for match in pattern.finditer(text):
                if field == "date":
                    try:
                        _validate_date_value(match.group(0))
                    except PatternError:
                        continue  # impossible date: not extracted
                line_start = text.rfind("\n", 0, match.start()) + 1
                line_end = text.find("\n", match.end())
                quote = text[line_start:
                             line_end if line_end >= 0
                             else len(text)].strip()
                if len(quote) < 8:
                    quote = text[max(0, match.start() - 20):
                                 match.end() + 20].strip()
                extraction = {
                    "field": field, "value": match.group(0),
                    "status": "verified", "quote": quote,
                    "quote_sha256": sha256_text(quote),
                    "offset": text.find(quote),
                    "extracted_at": now(ts)}
                item["extractions"].append(extraction)
                found.append(extraction)
        self.store.put(item, "document.patterns", ts=ts)
        return found

    def extract_table(self, document_id, text, ts=None):
        item = self.store.get(document_id)
        if sha256_text(text) != item["doc_sha256"]:
            raise PatternError(
                "text does not match the ingested document pin")
        rows = []
        for line in text.splitlines():
            stripped = line.strip()
            if not (stripped.startswith("|")
                    and stripped.endswith("|")):
                continue
            cells = [c.strip() for c in stripped.strip("|")
                     .split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue  # markdown separator row
            rows.append({"cells": cells, "quote": stripped,
                         "quote_sha256": sha256_text(stripped),
                         "offset": text.find(stripped)})
        extraction = {"field": "table", "value": f"{len(rows)} rows",
                      "status": "verified", "rows": rows,
                      "extracted_at": now(ts)}
        item["extractions"].append(extraction)
        self.store.put(item, "document.table", ts=ts)
        return extraction

    def verify_audit(self):
        return self.store.audit.verify()

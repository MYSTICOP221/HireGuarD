"""Bulk audit: read a CSV of postings, audit each, export the results. No Streamlit imports."""
from __future__ import annotations

import csv
import io
from dataclasses import asdict

from rules_engine import audit_posting
from ui_helpers import BROKEN_FORM, BROKEN_POSTING, CLEAN_POSTING

MAX_ROWS = 200
MAX_BYTES = 5_000_000

ALIASES = {
    "posting_text": ("posting_text", "posting", "text", "description", "job_description", "ad"),
    "requisition_id": ("requisition_id", "requisition", "req_id", "req", "id"),
    "role_title": ("role_title", "title", "role", "job_title"),
    "application_form_text": ("application_form_text", "application_form", "form", "questions"),
}

RESULT_LABEL = {"NON_COMPLIANT": "Needs fixes", "COMPLIANT": "Compliant", "EXEMPT": "Not required"}


def _norm(h: str) -> str:
    return h.strip().lower().replace(" ", "_").replace("-", "_")


def parse_csv(raw: bytes) -> tuple[list[dict], list[str]]:
    """Return (rows, messages). Rows without posting text are skipped with a message."""
    if len(raw) > MAX_BYTES:
        return [], [f"That file is over {MAX_BYTES // 1_000_000} MB. Split it into smaller files."]
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], ["The file is empty."]

    heads = {_norm(h): h for h in reader.fieldnames if h}
    col: dict[str, str] = {}
    for key, names in ALIASES.items():
        for n in names:
            if n in heads:
                col[key] = heads[n]
                break
    if "posting_text" not in col:
        return [], [f"No posting column found. Add a column named posting_text. Columns in your file: {', '.join(reader.fieldnames)}."]

    def cell(rec: dict, key: str) -> str:
        return (rec.get(col[key]) or "").strip() if key in col else ""

    rows: list[dict] = []
    messages: list[str] = []
    for i, rec in enumerate(reader, start=2):  # row 1 is the header
        if len(rows) >= MAX_ROWS:
            messages.append(f"Only the first {MAX_ROWS} postings were read.")
            break
        posting = cell(rec, "posting_text")
        if not posting:
            messages.append(f"Row {i} has no posting text, so it was skipped.")
            continue
        rows.append(
            {
                "row": i,
                "requisition_id": cell(rec, "requisition_id") or f"ROW-{i}",
                "role_title": cell(rec, "role_title") or "Untitled role",
                "posting": posting,
                "form": cell(rec, "application_form_text"),
            }
        )
    if not rows and not messages:
        messages.append("No postings found in the file.")
    return rows, messages


def audit_rows(rows: list[dict], **params) -> list[dict]:
    """Audit every row with the same settings. `params` go straight to audit_posting."""
    out = []
    for r in rows:
        report = audit_posting(posting_text=r["posting"], application_form_text=r["form"], **params)
        findings = [asdict(f) for f in report.findings]
        out.append(
            {
                **r,
                "report": report,
                "findings": findings,
                "status": report.overall_status,
                "score": report.compliance_score,
                "problems": [f["title"] for f in findings if f["status"] == "FAIL"],
                "notes": [f["title"] for f in findings if f["status"] == "WARNING"],
            }
        )
    return out


def _safe(cell: str) -> str:
    """Stop spreadsheet apps from running a cell that starts with = + - @ as a formula."""
    return "'" + cell if cell[:1] in ("=", "+", "-", "@") else cell


def results_csv(results: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["requisition_id", "role_title", "result", "score", "problems", "notes"])
    for r in results:
        w.writerow(
            [
                _safe(r["requisition_id"]),
                _safe(r["role_title"]),
                RESULT_LABEL[r["status"]],
                r["score"],
                "; ".join(r["problems"]),
                "; ".join(r["notes"]),
            ]
        )
    return buf.getvalue()


def template_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["requisition_id", "role_title", "posting_text", "application_form_text"])
    w.writerow(["REQ-001", "Junior Data Analyst", BROKEN_POSTING, BROKEN_FORM])
    w.writerow(["REQ-002", "Junior Data Analyst", CLEAN_POSTING, ""])
    return buf.getvalue()

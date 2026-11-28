"""Rendering helpers for the HireGuarD UI. No Streamlit imports, so they can be tested alone.

All HTML returned here is a single line with no blank lines. Streamlit's markdown parser
ends an HTML block at a blank line, and treats $...$ as math, so both are handled here.
"""
from __future__ import annotations

import difflib
import html

STATUS_WORD = {"FAIL": "Fix", "WARNING": "Check", "PASS": "Pass", "EXEMPT": "Not required"}
STATUS_CLASS = {"FAIL": "fail", "WARNING": "warn", "PASS": "pass", "EXEMPT": "exempt"}


def esc(text: str) -> str:
    """Escape for HTML and for Streamlit's markdown ($ would start LaTeX)."""
    return html.escape(text or "").replace("$", "&#36;").replace("\n", "<br>")


def numbered(findings: list[dict]) -> list[tuple[int, dict]]:
    """Number only the findings that need action, in report order."""
    todo = [f for f in findings if f["status"] in ("FAIL", "WARNING")]
    return [(i + 1, f) for i, f in enumerate(todo)]


def mark_up(text: str, nums: list[tuple[int, dict]]) -> str:
    """Return `text` as HTML with every evidence span highlighted and tagged with its finding number."""
    spans: list[tuple[int, int, int]] = []
    for n, f in nums:
        quote = f.get("evidence_quote") or ""
        for piece in quote.split(" | "):
            piece = piece.strip()
            if not piece:
                continue
            i = text.find(piece)
            if i >= 0:
                spans.append((i, i + len(piece), n))
    spans.sort()
    out: list[str] = []
    pos = 0
    for start, end, n in spans:
        if start < pos:  # overlapping span, skip
            continue
        out.append(esc(text[pos:start]))
        out.append(f'<mark class="hit">{esc(text[start:end])}</mark><sup class="n">{n}</sup>')
        pos = end
    out.append(esc(text[pos:]))
    return "".join(out)


def sheet(inner_html: str, label: str = "") -> str:
    head = f'<div class="sheet-label">{esc(label)}</div>' if label else ""
    return f'<div class="sheet">{head}<div class="sheet-body">{inner_html}</div></div>'


def ledger(findings: list[dict], show_passed: bool = False) -> str:
    """Findings that need action, as cards keyed to the numbers in the marked-up text."""
    cards: list[str] = []
    for n, f in numbered(findings):
        cls = STATUS_CLASS[f["status"]]
        fix = f'<p class="fix"><b>What to do:</b> {esc(f["remediation"])}</p>' if f.get("remediation") else ""
        cards.append(
            f'<div class="finding {cls}"><div class="fhead"><span class="fnum">{n}</span>'
            f'<span class="ftitle">{esc(f["title"])}</span><span class="fstatus">{STATUS_WORD[f["status"]]}</span></div>'
            f'<div class="fref">{esc(f["section_ref"])}</div><p>{esc(f["message"])}</p>{fix}</div>'
        )
    if show_passed:
        for f in findings:
            if f["status"] in ("PASS", "EXEMPT"):
                cls = STATUS_CLASS[f["status"]]
                cards.append(
                    f'<div class="finding {cls} slim"><div class="fhead"><span class="ftitle">{esc(f["title"])}</span>'
                    f'<span class="fstatus">{STATUS_WORD[f["status"]]}</span></div>'
                    f'<div class="fref">{esc(f["section_ref"])}</div></div>'
                )
    return "".join(cards)


def diff_html(original: str, revised: str) -> str:
    """Line diff as a document: removed lines struck through, added lines highlighted."""
    a, b = original.splitlines(), revised.splitlines()
    out: list[str] = []

    def line(cls: str, text: str) -> str:
        return f'<div class="dl {cls}">{esc(text) if text.strip() else "&nbsp;"}</div>'

    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
        if tag == "equal":
            out += [line("same", t) for t in a[i1:i2]]
        else:
            out += [line("del", t) for t in a[i1:i2] if t.strip()]
            out += [line("add", t) for t in b[j1:j2] if t.strip()]
    return "".join(out)


def table(headers: list[str], rows: list[list[str]]) -> str:
    """Plain ledger table. Cells must already be escaped / safe HTML."""
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tablewrap"><table class="ledger"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def sla_label(sla: dict) -> tuple[str, str]:
    """(text, css class) for a 45-day tracker row."""
    s, d = sla["status"], sla["days_remaining"]
    if s == "NOTIFIED_ON_TIME":
        return "Notified on time", "pass"
    if s == "NOTIFIED_LATE":
        return "Notified late", "fail"
    if s == "OVERDUE_VIOLATION":
        return f"{abs(d)} day{'s' if abs(d) != 1 else ''} overdue", "fail"
    if s == "DUE_WITHIN_7_DAYS":
        return ("Due today" if d == 0 else f"Due in {d} day{'s' if d != 1 else ''}"), "warn"
    return f"{d} days left", "pass"


BROKEN_POSTING = """Junior Data Analyst, MapleLeaf Logistics Inc.

We are hiring a Junior Data Analyst to build weekly reporting for our dispatch team in Mississauga.

Requirements:
- Minimum 1 year of Canadian work experience.
- Comfortable with SQL and Excel.
- Please include your previous salary in your cover letter.

Salary: $60,000 - $125,000 per year.

Apply by December 15."""

BROKEN_FORM = (
    "Do you have at least 1 year of Canadian work experience?\n"
    "Please provide your salary history."
)

CLEAN_POSTING = """Junior Data Analyst, MapleLeaf Logistics Inc.

We are hiring a Junior Data Analyst to build weekly reporting for our dispatch team in Mississauga.

Requirements:
- Comfortable with SQL and Excel.
- Able to explain findings to non-technical colleagues.

Expected pay: $68,000 - $85,000 per year.

This posting is for an existing vacancy.

We use artificial intelligence (AI) tools to help screen and assess applicants for this position.

Apply by December 15."""


def check_bar(passed: int, fix: int, check: int) -> str:
    """Thin segmented bar: how the checks split between passed, fix and check."""
    total = max(passed + fix + check, 1)
    seg = lambda n, cls: f'<span class="seg {cls}" style="width:{n * 100 / total:.1f}%"></span>' if n else ""
    return f'<div class="bar" role="img" aria-label="{passed} passed, {fix} to fix, {check} to check">{seg(passed, "p")}{seg(check, "w")}{seg(fix, "f")}</div>'

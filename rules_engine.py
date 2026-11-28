from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal, Optional

Severity = Literal["PASS", "FAIL", "WARNING", "EXEMPT"]
JurisdictionCode = Literal["ON", "BC", "PE", "CA-GEN"]

JURISDICTION_LABELS: dict[str, str] = {
    "ON": "Ontario (ESA Part III.1 & O. Reg. 476/24)",
    "BC": "British Columbia (Pay Transparency Act)",
    "PE": "Prince Edward Island (Employment Standards Act)",
    "CA-GEN": "Canada-Wide / Federal & Other Provinces (Best-Practice & Human Rights Audit)",
}


@dataclass
class RuleFinding:
    rule_id: str
    jurisdiction: str
    section_ref: str
    title: str
    status: Severity
    message: str
    evidence_quote: Optional[str] = None
    remediation: Optional[str] = None


@dataclass
class ParsedPosting:
    pay_mentioned: bool = False
    pay_min_annual: Optional[float] = None
    pay_max_annual: Optional[float] = None
    pay_quote: Optional[str] = None

    canadian_exp_violations: list[str] = field(default_factory=list)
    pay_history_violations: list[str] = field(default_factory=list)

    ai_disclosure_present: bool = False
    ai_disclosure_quote: Optional[str] = None

    vacancy_statement_present: bool = False
    is_existing_vacancy: Optional[bool] = None
    vacancy_quote: Optional[str] = None


@dataclass
class AuditReport:
    jurisdiction: str
    overall_status: Literal["COMPLIANT", "NON_COMPLIANT", "EXEMPT"]
    compliance_score: int
    parsed: ParsedPosting
    findings: list[RuleFinding] = field(default_factory=list)

    @property
    def failed_count(self) -> int:
        return sum(1 for f in self.findings if f.status == "FAIL")


CANADIAN_EXP_PATTERNS = [
    r"[^.\n]*\bcanadian\s+(?:work\s+)?experience\b[^.\n]*\.?",
    r"[^.\n]*\bexperience\s+(?:working\s+)?in\s+canada\b[^.\n]*\.?",
    r"[^.\n]*\bcanadian\s+(?:education|degree|diploma|credentials?)\b[^.\n]*\.?",
    r"[^.\n]*\bestablished\s+canadian\s+(?:network|client\s+base)\b[^.\n]*\.?",
    r"[^.\n]*\blocal\s+(?:canadian\s+)?experience\s+(?:required|mandatory|preferred|asset)\b[^.\n]*\.?",
]

PAY_HISTORY_PATTERNS = [
    r"[^.\n]*\b(?:previous|prior|past|current)\s+(?:salary|compensation|wage|pay)\b[^.\n]*\.?",
    r"[^.\n]*\bsalary\s+history\b[^.\n]*\.?",
    r"[^.\n]*\bprovide\s+(?:your\s+)?(?:current|past)\s+(?:pay|earnings|salary)\b[^.\n]*\.?",
]


def _near_negation(snippet: str, terms: str) -> bool:
    """True if the sentence negates the term, e.g. 'No Canadian experience required'."""
    return bool(
        re.search(rf"\b(?:no|not|without|never)\b[^.\n]{{0,40}}\b(?:{terms})\b", snippet, flags=re.IGNORECASE)
        or re.search(rf"\b(?:{terms})\b[^.\n]{{0,40}}\b(?:not|never)\b", snippet, flags=re.IGNORECASE)
        or re.search(r"\b(?:don't|doesn't|do\s+not|does\s+not|won't|will\s+not|isn't|aren't)\b", snippet, flags=re.IGNORECASE)
    )


_CAN_TERMS = r"canadian|in\s+canada"
_PAY_TERMS = r"salary|compensation|pay|wage|earnings|history"


def parse_compensation(text: str) -> tuple[bool, Optional[float], Optional[float], Optional[str]]:
    """Extract verbatim pay span and normalize annual CAD equivalents."""
    range_rx = (
        r"\$\s?(\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s*(k)?\s*"
        r"(?:-|–|—|to)\s*"
        r"\$\s?(\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s*(k)?"
        r"(?:\s*(?:CAD|USD)?\s*(?:per\s+(?:year|annum|hour|hr)|/\s*(?:yr|year|hr|hour)))?"
    )
    m = re.search(range_rx, text, flags=re.IGNORECASE)
    if m:
        quote = m.group(0).strip()
        low = float(m.group(1).replace(",", "")) * (1000.0 if m.group(2) else 1.0)
        high = float(m.group(3).replace(",", "")) * (1000.0 if m.group(4) else 1.0)
        if re.search(r"(?:per\s+(?:hour|hr)|/\s*(?:hr|hour)\b)", quote, flags=re.IGNORECASE):
            low *= 2080.0
            high *= 2080.0
        return True, round(low, 2), round(high, 2), quote

    single_rx = (
        r"\$\s?(\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s*(k)?"
        r"(?:\s*(?:CAD|USD)?\s*(?:per\s+(?:year|annum|hour|hr)|/\s*(?:yr|year|hr|hour)))"
    )
    s = re.search(single_rx, text, flags=re.IGNORECASE)
    if s:
        quote = s.group(0).strip()
        val = float(s.group(1).replace(",", "")) * (1000.0 if s.group(2) else 1.0)
        if re.search(r"(?:per\s+(?:hour|hr)|/\s*(?:hr|hour)\b)", quote, flags=re.IGNORECASE):
            val *= 2080.0
        return True, round(val, 2), round(val, 2), quote

    return False, None, None, None


def extract_spans(raw_text: str) -> ParsedPosting:
    """Deterministic span extraction: every quote is guaranteed verbatim from raw_text."""
    pay_ok, pay_min, pay_max, pay_quote = parse_compensation(raw_text)

    can_hits: list[str] = []
    for pat in CANADIAN_EXP_PATTERNS:
        for match in re.finditer(pat, raw_text, flags=re.IGNORECASE):
            snippet = match.group(0).strip()
            if snippet and snippet not in can_hits and not _near_negation(snippet, _CAN_TERMS):
                can_hits.append(snippet)

    pay_hist_hits: list[str] = []
    for pat in PAY_HISTORY_PATTERNS:
        for match in re.finditer(pat, raw_text, flags=re.IGNORECASE):
            snippet = match.group(0).strip()
            if snippet and snippet not in pay_hist_hits and not _near_negation(snippet, _PAY_TERMS):
                pay_hist_hits.append(snippet)

    ai_quote = None
    for ai_match in re.finditer(
        r"[^.\n]*\b(?:artificial\s+intelligence|\bAI\b|automated\s+decision|algorithmic)\b"
        r"[^.\n]*\b(?:screen|assess|select|rank|filter|evaluat)\w*[^.\n]*\.?",
        raw_text,
        flags=re.IGNORECASE,
    ):
        candidate = ai_match.group(0).strip()
        # "We do not use AI to screen applicants" is not a disclosure that AI is used.
        if re.search(r"\b(?:do|does|will)\s+not\b|\bdon't\b|\bdoesn't\b|\bnever\b|\bwithout\b|\bno\s+(?:ai|artificial)", candidate, flags=re.IGNORECASE):
            continue
        ai_quote = candidate
        break

    vac_match = re.search(
        r"[^.\n]*\b(?:existing\s+vacancy|not\s+for\s+an\s+existing\s+vacancy|no\s+existing\s+vacancy)\b[^.\n]*\.?",
        raw_text,
        flags=re.IGNORECASE,
    )
    vac_quote = vac_match.group(0).strip() if vac_match else None
    is_existing: Optional[bool] = None
    if vac_quote:
        is_existing = not bool(
            re.search(r"\b(?:not\s+for\s+an\s+existing|no\s+existing)\b", vac_quote, flags=re.IGNORECASE)
        )

    return ParsedPosting(
        pay_mentioned=pay_ok,
        pay_min_annual=pay_min,
        pay_max_annual=pay_max,
        pay_quote=pay_quote,
        canadian_exp_violations=can_hits,
        pay_history_violations=pay_hist_hits,
        ai_disclosure_present=bool(ai_quote),
        ai_disclosure_quote=ai_quote,
        vacancy_statement_present=bool(vac_quote),
        is_existing_vacancy=is_existing,
        vacancy_quote=vac_quote,
    )


def audit_posting(
    posting_text: str,
    application_form_text: str = "",
    jurisdiction: JurisdictionCode = "ON",
    employer_employee_count: int = 25,
    is_publicly_advertised: bool = True,
    uses_ai_screening: Optional[bool] = True,
) -> AuditReport:
    """Audit a job posting + application form against Canadian provincial hiring compliance rules."""
    combined = f"{posting_text}\n\n{application_form_text}".strip()
    parsed = extract_spans(combined)
    findings: list[RuleFinding] = []

    if not is_publicly_advertised:
        findings.append(
            RuleFinding(
                rule_id="CA-SCOPE-00",
                jurisdiction=jurisdiction,
                section_ref="Public Advertisement Scope",
                title="Public Posting Scope",
                status="EXEMPT",
                message="Internal-only or non-public postings are exempt from public job-posting transparency rules.",
            )
        )
        return AuditReport(jurisdiction=jurisdiction, overall_status="EXEMPT", compliance_score=100, parsed=parsed, findings=findings)

    # --- ONTARIO RULES ---
    if jurisdiction == "ON":
        if employer_employee_count < 25:
            findings.append(
                RuleFinding(
                    rule_id="ON-SCOPE-00",
                    jurisdiction="ON",
                    section_ref="O. Reg. 476/24, s. 2",
                    title="Ontario 25-Employee Threshold",
                    status="EXEMPT",
                    message="Employer has fewer than 25 employees on the posting date; exempt from ESA Part III.1.",
                )
            )
            return AuditReport(jurisdiction="ON", overall_status="EXEMPT", compliance_score=100, parsed=parsed, findings=findings)

        high_earner_exempt = (
            (parsed.pay_min_annual is not None and parsed.pay_min_annual > 200_000)
            or (parsed.pay_max_annual is not None and parsed.pay_max_annual > 200_000)
        )
        if high_earner_exempt:
            findings.append(
                RuleFinding(
                    rule_id="ON-PAY-01",
                    jurisdiction="ON",
                    section_ref="ESA s. 8.2(2); O. Reg. 476/24 s. 3",
                    title="Compensation Disclosure (> $200k Exemption)",
                    status="EXEMPT",
                    message="Expected compensation exceeds $200,000/year; pay disclosure is exempt.",
                    evidence_quote=parsed.pay_quote,
                )
            )
        elif not parsed.pay_mentioned or parsed.pay_min_annual is None or parsed.pay_max_annual is None:
            findings.append(
                RuleFinding(
                    rule_id="ON-PAY-01",
                    jurisdiction="ON",
                    section_ref="ESA s. 8.2(1)",
                    title="Expected Compensation Disclosure",
                    status="FAIL",
                    message="Missing expected pay or pay range.",
                    remediation="Disclose a specific salary/hourly rate or a range with <= $50,000 annual spread.",
                )
            )
        else:
            spread = round(parsed.pay_max_annual - parsed.pay_min_annual, 2)
            if spread > 50_000:
                findings.append(
                    RuleFinding(
                        rule_id="ON-PAY-02",
                        jurisdiction="ON",
                        section_ref="ESA s. 8.2(3); O. Reg. 476/24 s. 4",
                        title="Maximum $50,000 Annual Range Spread",
                        status="FAIL",
                        message=f"Posted spread is ${spread:,.0f}/year (${parsed.pay_min_annual:,.0f} – ${parsed.pay_max_annual:,.0f}), exceeding Ontario's $50,000 cap.",
                        evidence_quote=parsed.pay_quote,
                        remediation="Narrow the advertised salary range so (max - min) <= $50,000/year.",
                    )
                )
            else:
                findings.append(
                    RuleFinding(
                        rule_id="ON-PAY-02",
                        jurisdiction="ON",
                        section_ref="ESA s. 8.2(1),(3); O. Reg. 476/24 s. 4",
                        title="Compensation Disclosure & $50,000 Range Cap",
                        status="PASS",
                        message=f"Compliant compensation disclosed (${parsed.pay_min_annual:,.0f} – ${parsed.pay_max_annual:,.0f}; spread ${spread:,.0f} <= $50,000).",
                        evidence_quote=parsed.pay_quote,
                    )
                )

        if parsed.canadian_exp_violations:
            findings.append(
                RuleFinding(
                    rule_id="ON-CANEXP-03",
                    jurisdiction="ON",
                    section_ref="ESA s. 8.3",
                    title="Ban on Canadian Experience Requirements",
                    status="FAIL",
                    message="Prohibited Canadian experience/credential requirement detected.",
                    evidence_quote=" | ".join(parsed.canadian_exp_violations),
                    remediation="Remove all Canadian work experience, Canadian education, or Canadian network requirements.",
                )
            )
        else:
            findings.append(
                RuleFinding(
                    rule_id="ON-CANEXP-03",
                    jurisdiction="ON",
                    section_ref="ESA s. 8.3",
                    title="Ban on Canadian Experience Requirements",
                    status="PASS",
                    message="No Canadian experience requirement detected.",
                )
            )

        if parsed.pay_history_violations:
            findings.append(
                RuleFinding(
                    rule_id="ON-HIST-06",
                    jurisdiction="ON",
                    section_ref="Best practice (banned in BC and PE; not an Ontario ESA prohibition)",
                    title="Salary History Question",
                    status="WARNING",
                    message="Asking applicants for past or current pay is prohibited in BC and PE and widely discouraged. The rewrite removes it.",
                    evidence_quote=" | ".join(parsed.pay_history_violations),
                    remediation="Remove the question unless you have a specific reason to keep it.",
                )
            )

        if uses_ai_screening is True and not parsed.ai_disclosure_present:
            findings.append(
                RuleFinding(
                    rule_id="ON-AI-04",
                    jurisdiction="ON",
                    section_ref="ESA s. 8.4",
                    title="AI Screening / Assessment Disclosure",
                    status="FAIL",
                    message="AI is used in screening/assessment, but no disclosure statement was found.",
                    remediation="Add an explicit statement disclosing that AI is used to screen, assess, or select applicants.",
                )
            )
        elif uses_ai_screening is None and not parsed.ai_disclosure_present:
            findings.append(
                RuleFinding(
                    rule_id="ON-AI-04",
                    jurisdiction="ON",
                    section_ref="ESA s. 8.4",
                    title="AI Screening / Assessment Disclosure",
                    status="WARNING",
                    message="No AI disclosure found. Confirm whether your ATS uses AI to rank or filter applicants.",
                    remediation="If your ATS uses AI screening, insert an AI disclosure clause before publishing.",
                )
            )
        else:
            findings.append(
                RuleFinding(
                    rule_id="ON-AI-04",
                    jurisdiction="ON",
                    section_ref="ESA s. 8.4",
                    title="AI Screening / Assessment Disclosure",
                    status="PASS",
                    message="AI screening disclosure requirement satisfied.",
                    evidence_quote=parsed.ai_disclosure_quote,
                )
            )

        if not parsed.vacancy_statement_present:
            findings.append(
                RuleFinding(
                    rule_id="ON-VAC-05",
                    jurisdiction="ON",
                    section_ref="ESA s. 8.5",
                    title="Existing Vacancy Disclosure",
                    status="FAIL",
                    message="Missing mandatory statement on whether the posting is for an existing vacancy.",
                    remediation="State explicitly: 'This posting is for an existing vacancy.' (or 'is not for an existing vacancy.').",
                )
            )
        else:
            findings.append(
                RuleFinding(
                    rule_id="ON-VAC-05",
                    jurisdiction="ON",
                    section_ref="ESA s. 8.5",
                    title="Existing Vacancy Disclosure",
                    status="PASS",
                    message="Existing vacancy statement present.",
                    evidence_quote=parsed.vacancy_quote,
                )
            )

    # --- BRITISH COLUMBIA & PRINCE EDWARD ISLAND RULES ---
    elif jurisdiction in ("BC", "PE"):
        act_ref = "BC Pay Transparency Act, s. 2" if jurisdiction == "BC" else "PEI Employment Standards Act"
        if not parsed.pay_mentioned:
            findings.append(
                RuleFinding(
                    rule_id=f"{jurisdiction}-PAY-01",
                    jurisdiction=jurisdiction,
                    section_ref=act_ref,
                    title="Mandatory Expected Pay / Range Disclosure",
                    status="FAIL",
                    message=f"Publicly advertised jobs in {jurisdiction} must specify expected pay or a pay range.",
                    remediation="Add an explicit hourly wage or annual salary range.",
                )
            )
        else:
            findings.append(
                RuleFinding(
                    rule_id=f"{jurisdiction}-PAY-01",
                    jurisdiction=jurisdiction,
                    section_ref=act_ref,
                    title="Expected Pay / Range Disclosure",
                    status="PASS",
                    message="Expected compensation disclosed.",
                    evidence_quote=parsed.pay_quote,
                )
            )

        if parsed.pay_history_violations:
            findings.append(
                RuleFinding(
                    rule_id=f"{jurisdiction}-HIST-02",
                    jurisdiction=jurisdiction,
                    section_ref=f"{jurisdiction} Pay History Prohibition",
                    title="Ban on Pay History Inquiries",
                    status="FAIL",
                    message="Detected prohibited request for applicant's past or current salary history.",
                    evidence_quote=" | ".join(parsed.pay_history_violations),
                    remediation="Remove any question asking applicants to disclose prior compensation.",
                )
            )
        else:
            findings.append(
                RuleFinding(
                    rule_id=f"{jurisdiction}-HIST-02",
                    jurisdiction=jurisdiction,
                    section_ref=f"{jurisdiction} Pay History Prohibition",
                    title="Ban on Pay History Inquiries",
                    status="PASS",
                    message="No prohibited salary-history questions detected.",
                )
            )

        if parsed.canadian_exp_violations:
            findings.append(
                RuleFinding(
                    rule_id=f"{jurisdiction}-HR-03",
                    jurisdiction=jurisdiction,
                    section_ref="Provincial Human Rights Code Guidance",
                    title="Canadian Experience Barrier Warning",
                    status="WARNING",
                    message="Requiring Canadian experience can trigger human rights discrimination complaints across Canada.",
                    evidence_quote=" | ".join(parsed.canadian_exp_violations),
                    remediation="Assess international skills/competencies directly instead of requiring Canadian experience.",
                )
            )

    # --- CANADA-WIDE / GENERAL AUDIT ---
    else:
        if parsed.pay_mentioned:
            findings.append(
                RuleFinding(
                    rule_id="CA-PAY-01",
                    jurisdiction="CA-GEN",
                    section_ref="Canadian Pay Transparency Standard",
                    title="Compensation Transparency",
                    status="PASS",
                    message="Compensation range or figure is clearly stated.",
                    evidence_quote=parsed.pay_quote,
                )
            )
        else:
            findings.append(
                RuleFinding(
                    rule_id="CA-PAY-01",
                    jurisdiction="CA-GEN",
                    section_ref="Canadian Pay Transparency Standard",
                    title="Compensation Transparency",
                    status="WARNING",
                    message="No compensation disclosed. Required in ON, BC, and PE (and for remote roles open to those provinces).",
                    remediation="Include an expected CAD pay range so the posting is compliant nationwide.",
                )
            )

        if parsed.canadian_exp_violations:
            findings.append(
                RuleFinding(
                    rule_id="CA-HR-02",
                    jurisdiction="CA-GEN",
                    section_ref="Canadian Human Rights / Fair Access Principles",
                    title="Canadian Experience Barrier Check",
                    status="FAIL",
                    message="Detected 'Canadian experience' requirement—illegal in Ontario and a human rights risk nationwide.",
                    evidence_quote=" | ".join(parsed.canadian_exp_violations),
                    remediation="Remove 'Canadian experience' phrasing and list objective technical/role competencies.",
                )
            )
        else:
            findings.append(
                RuleFinding(
                    rule_id="CA-HR-02",
                    jurisdiction="CA-GEN",
                    section_ref="Canadian Human Rights / Fair Access Principles",
                    title="Canadian Experience Barrier Check",
                    status="PASS",
                    message="No Canadian experience barrier detected.",
                )
            )

        if parsed.pay_history_violations:
            findings.append(
                RuleFinding(
                    rule_id="CA-HIST-03",
                    jurisdiction="CA-GEN",
                    section_ref="Pay Equity & Transparency Best Practice",
                    title="Salary History Inquiry Check",
                    status="FAIL",
                    message="Posting/form asks for prior salary history (prohibited in BC, PE, and NS).",
                    evidence_quote=" | ".join(parsed.pay_history_violations),
                    remediation="Remove questions requesting previous compensation.",
                )
            )

    applicable = [f for f in findings if f.status in ("PASS", "FAIL", "WARNING")]
    passed = sum(1 for f in applicable if f.status == "PASS")
    score = round((passed / len(applicable)) * 100) if applicable else 100
    overall = "NON_COMPLIANT" if any(f.status == "FAIL" for f in findings) else "COMPLIANT"

    return AuditReport(
        jurisdiction=jurisdiction,
        overall_status=overall,
        compliance_score=score,
        parsed=parsed,
        findings=findings,
    )


def _add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, month=3, day=1)


def evaluate_interview_sla(
    last_interview_date: date,
    notified_date: Optional[date] = None,
    today: Optional[date] = None,
) -> dict:
    """Compute 45-day post-interview applicant notification status."""
    today = today or date.today()
    deadline = last_interview_date + timedelta(days=45)

    if notified_date is not None:
        on_time = notified_date <= deadline
        return {
            "deadline": deadline.isoformat(),
            "status": "NOTIFIED_ON_TIME" if on_time else "NOTIFIED_LATE",
            "days_remaining": 0,
            "retain_until": _add_years(notified_date, 3).isoformat(),
        }

    days_remaining = (deadline - today).days
    if days_remaining < 0:
        status = "OVERDUE_VIOLATION"
    elif days_remaining <= 7:
        status = "DUE_WITHIN_7_DAYS"
    else:
        status = "ON_TRACK"

    return {
        "deadline": deadline.isoformat(),
        "status": status,
        "days_remaining": days_remaining,
        "retain_until": None,
    }
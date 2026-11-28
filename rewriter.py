from __future__ import annotations

import re
from datetime import date

from rules_engine import AuditReport


def generate_compliant_posting(
    posting_text: str,
    report: AuditReport,
    is_existing_vacancy: bool = True,
    uses_ai_screening: bool = True,
    pay_min: float | None = None,
    pay_max: float | None = None,
) -> str:
    """Deterministically remediate violations in a Canadian job posting.

    Pay is never invented. If the posting has no usable range and the caller does not pass
    pay_min/pay_max, a bracketed placeholder is inserted so the re-audit still flags it.
    """
    revised = posting_text.strip()
    parsed = report.parsed

    # 1. Strip lines containing Canadian experience or pay-history violations.
    #    Only the offending sentence is cut; the rest of the line (e.g. a pay range) is kept.
    blocked_snippets = parsed.canadian_exp_violations + parsed.pay_history_violations
    if blocked_snippets:
        cleaned_lines = []
        for original in revised.splitlines():
            line = original
            for b in blocked_snippets:
                line = re.sub(re.escape(b), "", line, flags=re.IGNORECASE)
            # keep originally blank lines; drop lines we emptied (or reduced to a bullet marker)
            if not original.strip() or line.strip(" \t-*\u2022"):
                cleaned_lines.append(line.rstrip())
        revised = "\n".join(cleaned_lines).strip()

    # 2. Compensation: missing, or (Ontario) spread over $50,000 and not in the >$200k exemption.
    has_override = pay_min is not None and pay_max is not None and 0 < pay_min <= pay_max
    override_text = f"${pay_min:,.0f} - ${pay_max:,.0f} CAD per year" if has_override else None
    high_earner = any(v is not None and v > 200_000 for v in (parsed.pay_min_annual, parsed.pay_max_annual))

    if parsed.pay_mentioned and parsed.pay_min_annual is not None and parsed.pay_max_annual is not None:
        spread = parsed.pay_max_annual - parsed.pay_min_annual
        if report.jurisdiction == "ON" and spread > 50_000 and not high_earner and parsed.pay_quote:
            replacement = override_text or "[NARROW PAY RANGE: annual spread must be $50,000 or less]"
            revised = revised.replace(parsed.pay_quote, replacement, 1)
    elif not parsed.pay_mentioned:
        revised += f"\n\nExpected Compensation: {override_text or '[ADD EXPECTED PAY RANGE]'}"

    # 3. Ontario-specific statutory disclosures
    if report.jurisdiction == "ON":
        if not parsed.vacancy_statement_present:
            vac_clause = (
                "This posting is for an existing vacancy."
                if is_existing_vacancy
                else "This posting is not for an existing vacancy."
            )
            revised += f"\n\nVacancy Disclosure: {vac_clause}"

        if uses_ai_screening and not parsed.ai_disclosure_present:
            revised += (
                "\n\nArtificial Intelligence Disclosure: We use artificial intelligence (AI) "
                "tools to assist in screening, assessing, or selecting applicants for this position."
            )

    return re.sub(r"\n{3,}", "\n\n", revised).strip()


def draft_45_day_candidate_notice(
    candidate_name: str,
    role_title: str,
    employer_name: str,
    interview_date: str,
    decision_made: bool,
    outcome_note: str = "",
) -> str:
    """Draft statutory post-interview applicant update notice."""
    today_str = date.today().isoformat()
    decision_line = (
        f"We are writing to confirm that a hiring decision has been made regarding the {role_title} position."
        if decision_made
        else f"We are writing to inform you that a final hiring decision has not yet been made regarding the {role_title} position, and your candidacy remains under active consideration."
    )
    extra = f"\n\nAdditional Update: {outcome_note.strip()}" if outcome_note.strip() else ""
    return (
        f"Subject: Application Status Update — {role_title} ({employer_name})\n"
        f"Date: {today_str}\n\n"
        f"Dear {candidate_name},\n\n"
        f"Thank you for interviewing with {employer_name} on {interview_date} for the {role_title} role. "
        f"{decision_line}{extra}\n\n"
        f"Sincerely,\n"
        f"Hiring Team — {employer_name}"
    )
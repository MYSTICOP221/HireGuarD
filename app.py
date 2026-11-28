from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date

import streamlit as st

from bulk import RESULT_LABEL, audit_rows, parse_csv, results_csv, template_csv
from rewriter import draft_45_day_candidate_notice, generate_compliant_posting
from rules_engine import JURISDICTION_LABELS, audit_posting, extract_spans
from ui_helpers import (
    BROKEN_FORM,
    BROKEN_POSTING,
    CLEAN_POSTING,
    check_bar,
    diff_html,
    esc,
    ledger,
    mark_up,
    numbered,
    sheet,
    sla_label,
    table,
)
from vault_db import (
    add_interview,
    init_db,
    list_interviews,
    list_posting_versions,
    mark_requisition_removed,
    record_candidate_notification,
    save_posting_version,
    vault_status,
)

st.set_page_config(page_title="HireGuarD", layout="wide")
init_db()

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Public+Sans:wght@400;500;600;700&family=Source+Serif+4:opsz,wght@8..60,400;8..60,600;8..60,700&display=swap');

:root {
  --page:#F1F4F8; --sheet:#FFFFFF; --ink:#14202B; --muted:#586574; --rule:#CBD5E0; --rule-soft:#E4EAF1;
  --accent:#1D4F91; --accent-dark:#163E73; --accent-wash:#E7EEF8;
  --mark:#FFE066; --fail:#B3261E; --warn:#8A5A00; --pass:#1E6B4B;
  --serif:'Source Serif 4', Georgia, 'Times New Roman', serif;
  --sans:'Public Sans', system-ui, -apple-system, 'Segoe UI', sans-serif;
}
.stApp, .stApp p, .stApp label, .stApp li, .stApp h1, .stApp h2, .stApp h3, .stApp h4,
.stApp textarea, .stApp input, .stApp button, [data-baseweb="tab"] { font-family: var(--sans); }
.stApp { background: var(--page); color: var(--ink); }
#MainMenu, footer, .stAppDeployButton, [data-testid="stDeployButton"] { visibility:hidden; display:none; }
.block-container { max-width: 1200px; padding-top: 2.4rem; padding-bottom: 5rem; }

[data-testid="stSidebar"] { background:#E1E9F2; border-right:1px solid var(--rule); }
[data-testid="stSidebar"] .block-container { padding-top: 2rem; }
.sb-group { font-weight:700; font-size:.92rem; margin:1.1rem 0 .1rem; }
.sb-group:first-child { margin-top:0; }

.wordmark { font-family: var(--serif); font-weight:700; font-size:2.5rem; letter-spacing:-.02em; line-height:1.05; }
.tagline { color:var(--muted); font-size:1.02rem; margin:.5rem 0 1.8rem; max-width:60ch; line-height:1.55; }

[data-baseweb="tab-list"] { gap:2.2rem; border-bottom:1px solid var(--rule); }
[data-baseweb="tab"] { padding:0 0 .7rem; font-weight:600; font-size:.98rem; color:var(--muted); background:none; }
[data-baseweb="tab"][aria-selected="true"] { color:var(--accent); }
[data-baseweb="tab-highlight"] { background:var(--accent); height:3px; }
[data-baseweb="tab-border"] { display:none; }

button[kind="primary"] { background:var(--accent); border:1px solid var(--accent); color:#fff; border-radius:3px; font-weight:600; }
button[kind="primary"]:hover { background:var(--accent-dark); border-color:var(--accent-dark); color:#fff; }
button[kind="secondary"] { border-radius:3px; border:1px solid var(--rule); background:var(--sheet); font-weight:500; }
button[kind="secondary"]:hover { border-color:var(--accent); color:var(--accent); }
textarea, input { border-radius:3px !important; }
:focus-visible { outline:2px solid var(--accent) !important; outline-offset:2px; }

h2, h3 { font-weight:600; letter-spacing:-.01em; }
h3 { font-family: var(--serif); font-size:1.7rem; }
.hint { color:var(--muted); font-size:.95rem; max-width:68ch; margin:-.2rem 0 1.2rem; line-height:1.55; }

/* Empty-state steps: a real sequence, so numbered */
ol.steps { counter-reset:s; list-style:none; padding:0; margin:1.6rem 0 0; display:flex; gap:2.4rem; flex-wrap:wrap; }
ol.steps li { counter-increment:s; max-width:22ch; font-size:.95rem; line-height:1.5; color:var(--muted); }
ol.steps li::before { content:counter(s); display:block; font-family:var(--serif); font-weight:700; font-size:1.6rem; color:var(--accent); line-height:1.2; }
ol.steps li b { color:var(--ink); }

/* The document: stacked paper, like versions of the same page */
.sheet { background:var(--sheet); border:1px solid var(--rule); border-radius:2px; padding:1.4rem 1.9rem 1.7rem;
  margin:0 6px 1.4rem 0; box-shadow:5px 5px 0 -1px var(--sheet), 5px 5px 0 0 var(--rule); }
.sheet-label { font-size:.82rem; font-weight:600; color:var(--muted); border-bottom:1px solid var(--rule-soft); padding-bottom:.55rem; margin-bottom:1.1rem; }
.sheet-body { font-family:var(--serif); font-size:1.06rem; line-height:1.78; max-width:68ch; }
mark.hit { background:linear-gradient(180deg, transparent 40%, var(--mark) 40%, var(--mark) 94%, transparent 94%);
  color:var(--ink); padding:0 .12em; -webkit-box-decoration-break:clone; box-decoration-break:clone; }
sup.n { font-family:var(--sans); font-weight:700; font-size:.68rem; color:var(--fail); margin-left:.18rem; }

.verdict { border-left:4px solid var(--accent); padding:.15rem 0 .2rem 1.1rem; margin:1.4rem 0 1.8rem; }
.verdict.fail { border-color:var(--fail); } .verdict.pass { border-color:var(--pass); } .verdict.warn { border-color:var(--warn); }
.vmain { font-family:var(--serif); font-weight:600; font-size:2rem; line-height:1.2; letter-spacing:-.01em; }
.vsub { color:var(--muted); margin-top:.35rem; }
.bar { display:flex; height:6px; max-width:26rem; margin-top:.8rem; background:var(--rule-soft); border-radius:3px; overflow:hidden; }
.bar .seg.p { background:var(--pass); } .bar .seg.w { background:var(--warn); } .bar .seg.f { background:var(--fail); }

.finding { border-left:3px solid var(--rule); padding:.1rem 0 .1rem 1rem; margin-bottom:1.3rem; }
.finding.fail { border-color:var(--fail); } .finding.warn { border-color:var(--warn); }
.finding.pass { border-color:var(--pass); } .finding.exempt { border-color:var(--muted); }
.finding.slim { margin-bottom:.75rem; }
.fhead { display:flex; align-items:baseline; gap:.55rem; }
.fnum { font-weight:700; font-size:.85rem; color:var(--fail); min-width:1ch; }
.finding.warn .fnum { color:var(--warn); }
.ftitle { font-weight:600; flex:1; line-height:1.35; }
.fstatus { font-size:.82rem; font-weight:600; color:var(--muted); }
.finding.fail .fstatus { color:var(--fail); } .finding.warn .fstatus { color:var(--warn); } .finding.pass .fstatus { color:var(--pass); }
.fref { font-size:.82rem; color:var(--muted); margin:.15rem 0 .4rem; }
.finding p { margin:.25rem 0; font-size:.95rem; line-height:1.55; }

.dl { font-family:var(--serif); font-size:1.02rem; line-height:1.65; padding:.05rem .5rem; margin-left:-.5rem; }
.dl.del { background:#F9DEDC; text-decoration:line-through; text-decoration-color:var(--fail); color:#6B2A26; }
.dl.add { background:#DCEFE4; }
.dl.same { color:var(--muted); }

.note { border:1px solid var(--rule); background:var(--sheet); padding:.85rem 1.1rem; margin:.9rem 0; font-size:.95rem; line-height:1.5; border-radius:2px; }
.note.fail { border-left:4px solid var(--fail); } .note.pass { border-left:4px solid var(--pass); } .note.warn { border-left:4px solid var(--warn); }
.note code { font-size:.85rem; }

.tablewrap { overflow-x:auto; margin:.5rem 0 1.4rem; border:1px solid var(--rule); background:var(--sheet); border-radius:2px; }
table.ledger { width:100%; border-collapse:collapse; font-size:.93rem; }
table.ledger th { text-align:left; font-weight:600; color:var(--muted); font-size:.84rem; padding:.7rem .95rem; border-bottom:1px solid var(--rule); white-space:nowrap; background:#F7F9FC; }
table.ledger td { padding:.7rem .95rem; border-bottom:1px solid var(--rule-soft); vertical-align:top; white-space:nowrap; }
table.ledger tr:last-child td { border-bottom:none; }
table.ledger tbody tr:hover td { background:#F7F9FC; }
td .sub { color:var(--muted); font-size:.84rem; }
td .wrapcell { white-space:normal; min-width:20rem; line-height:1.45; }
.st-fail, .st-warn, .st-pass { font-weight:600; }
.st-fail::before, .st-warn::before, .st-pass::before { content:""; display:inline-block; width:.5em; height:.5em; border-radius:50%; background:currentColor; margin-right:.45em; }
.st-fail { color:var(--fail); } .st-warn { color:var(--warn); } .st-pass { color:var(--pass); }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


# ---------- state helpers ----------
def _load_broken() -> None:
    st.session_state["posting_text"] = BROKEN_POSTING
    st.session_state["app_form_text"] = BROKEN_FORM


def _load_clean() -> None:
    st.session_state["posting_text"] = CLEAN_POSTING
    st.session_state["app_form_text"] = ""


st.session_state.setdefault("posting_text", "")
st.session_state.setdefault("app_form_text", "")

# ---------- sidebar: who is hiring, and under which rules ----------
_all_interviews = list_interviews()
_overdue = sum(1 for i in _all_interviews if i["sla"]["status"] == "OVERDUE_VIOLATION")

with st.sidebar:
    st.markdown('<div class="sb-group">Which rules apply</div>', unsafe_allow_html=True)
    jurisdiction = st.selectbox(
        "Province",
        options=list(JURISDICTION_LABELS.keys()),
        format_func=lambda k: JURISDICTION_LABELS[k],
    )
    emp_count = st.number_input("Employees on the posting date", min_value=1, value=45)
    is_public = st.checkbox("Posting is publicly advertised", value=True)
    if jurisdiction == "ON":
        st.caption("Ontario's pay, AI and vacancy rules only apply to employers with 25 or more employees.")

    st.markdown('<div class="sb-group">About this posting</div>', unsafe_allow_html=True)
    employer_name = st.text_input("Employer", value="MapleLeaf Logistics Inc.")
    req_code = st.text_input("Requisition ID", value="REQ-2026-014")
    role_title = st.text_input("Role title", value="Junior Data Analyst")
    is_existing_vac = st.checkbox("Posting is for an existing vacancy", value=True)
    ai_choice = st.selectbox(
        "Do you use AI to screen or rank applicants?", options=["Yes", "No", "Unsure"]
    )
    uses_ai = {"Yes": True, "No": False, "Unsure": None}[ai_choice]

    if _overdue:
        st.markdown(
            f'<div class="note fail"><b>{_overdue} follow-up{"s" if _overdue != 1 else ""} overdue.</b> '
            "See the Interview follow-ups tab.</div>",
            unsafe_allow_html=True,
        )

st.markdown('<div class="wordmark">HireGuarD</div>', unsafe_allow_html=True)
st.markdown(
    '<div class="tagline">Check a Canadian job posting before you publish it, '
    "follow up with interviewed applicants on time, and keep the records for three years.</div>",
    unsafe_allow_html=True,
)

tab_audit, tab_bulk, tab_sla, tab_vault = st.tabs(
    ["Audit a posting", "Bulk audit", "Interview follow-ups", "Records vault"]
)

# =====================================================================
# TAB 1: AUDIT
# =====================================================================
with tab_audit:
    in_left, in_right = st.columns([3, 2], gap="large")
    with in_left:
        posting_text = st.text_area(
            "Job posting",
            key="posting_text",
            height=240,
            placeholder="Paste the public job ad here.",
        )
    with in_right:
        app_form_text = st.text_area(
            "Application form questions",
            key="app_form_text",
            height=240,
            placeholder="Paste screening questions here. They are checked for Canadian-experience and salary-history questions.",
        )

    b1, b2, b3, _ = st.columns([1.5, 1, 1, 2.5])
    run = b1.button("Audit and save to vault", type="primary", disabled=not posting_text.strip())
    b2.button("Try a bad posting", on_click=_load_broken)
    b3.button("Try a clean one", on_click=_load_clean)

    if run:
        report = audit_posting(
            posting_text=posting_text,
            application_form_text=app_form_text,
            jurisdiction=jurisdiction,
            employer_employee_count=int(emp_count),
            is_publicly_advertised=is_public,
            uses_ai_screening=uses_ai,
        )
        rec_id, ver_num, created = save_posting_version(
            jurisdiction=jurisdiction,
            requisition_code=req_code.strip() or "REQ-DEFAULT",
            role_title=role_title.strip() or "Untitled role",
            posting_text=posting_text,
            application_form_text=app_form_text,
            overall_status=report.overall_status,
            compliance_score=report.compliance_score,
            findings=[asdict(f) for f in report.findings],
        )
        st.session_state["last_run"] = {
            "report": report,
            "posting": posting_text,
            "form": app_form_text,
            "params": dict(
                jurisdiction=jurisdiction,
                employer_employee_count=int(emp_count),
                is_publicly_advertised=is_public,
                uses_ai_screening=uses_ai,
            ),
            "existing_vacancy": is_existing_vac,
        }
        if created:
            st.toast(f"Saved {req_code} as version {ver_num}.")
        else:
            st.toast(f"Nothing changed since version {ver_num} of {req_code}, so no new version was saved.")

    last = st.session_state.get("last_run")
    if last:
        report = last["report"]
        findings = [asdict(f) for f in report.findings]
        todo = numbered(findings)
        n_fail = report.failed_count
        n_warn = sum(1 for _, f in todo if f["status"] == "WARNING")
        applicable = [f for f in findings if f["status"] in ("PASS", "FAIL", "WARNING")]
        n_pass = sum(1 for f in applicable if f["status"] == "PASS")

        if report.overall_status == "EXEMPT":
            main, sub, cls = "This posting is outside the rules you selected.", findings[0]["message"], "pass"
        elif report.overall_status == "NON_COMPLIANT":
            main = f"{n_fail} problem{'s' if n_fail != 1 else ''} to fix before you publish."
            sub = f"{n_pass} of {len(applicable)} checks passed." + (f" {n_warn} more to check." if n_warn else "")
            cls = "fail"
        elif n_warn:
            main, sub, cls = "Nothing required, but check the notes below.", f"{n_pass} of {len(applicable)} checks passed.", "warn"
        else:
            main, sub, cls = "No problems found.", f"All {len(applicable)} checks passed.", "pass"

        bar = check_bar(n_pass, n_fail, n_warn) if applicable else ""
        st.markdown(
            f'<div class="verdict {cls}"><div class="vmain">{esc(main)}</div><div class="vsub">{esc(sub)}</div>{bar}</div>',
            unsafe_allow_html=True,
        )

        doc_col, led_col = st.columns([3, 2], gap="large")
        with doc_col:
            st.markdown(sheet(mark_up(last["posting"], todo), "Job posting, problems highlighted"), unsafe_allow_html=True)
            if last["form"].strip():
                st.markdown(sheet(mark_up(last["form"], todo), "Application form"), unsafe_allow_html=True)
        with led_col:
            if todo:
                st.markdown(ledger(findings), unsafe_allow_html=True)
            passed = [f for f in findings if f["status"] in ("PASS", "EXEMPT")]
            if passed:
                with st.expander(f"Passed or not required ({len(passed)})"):
                    st.markdown(ledger(passed, show_passed=True), unsafe_allow_html=True)

        # ---------- suggested rewrite ----------
        if report.overall_status == "NON_COMPLIANT":
            st.divider()
            st.subheader("Suggested rewrite")
            st.markdown(
                '<div class="hint">Lines that ask for Canadian experience or pay history are removed, and missing '
                "disclosures are added. Pay is never guessed: if it's missing or too wide, you set it here.</div>",
                unsafe_allow_html=True,
            )

            pay_failed = any(f["rule_id"].endswith(("PAY-01", "PAY-02")) and f["status"] == "FAIL" for f in findings)
            pay_min = pay_max = None
            if pay_failed:
                p1, p2, _ = st.columns([1, 1, 2])
                lo = p1.number_input("Minimum annual pay (CAD)", min_value=0.0, step=1000.0, value=0.0)
                hi = p2.number_input("Maximum annual pay (CAD)", min_value=0.0, step=1000.0, value=0.0)
                if lo > 0 and hi >= lo:
                    pay_min, pay_max = lo, hi
                elif lo > 0 or hi > 0:
                    st.warning("Maximum pay must be at least the minimum.")

            fixed_text = generate_compliant_posting(
                posting_text=last["posting"],
                report=report,
                is_existing_vacancy=last["existing_vacancy"],
                uses_ai_screening=(last["params"]["uses_ai_screening"] is not False),
                pay_min=pay_min,
                pay_max=pay_max,
            )

            d_left, d_right = st.columns(2, gap="large")
            with d_left:
                st.markdown(sheet(diff_html(last["posting"], fixed_text), "What changed"), unsafe_allow_html=True)
            with d_right:
                st.text_area("Rewritten posting (edit before you publish)", value=fixed_text, height=380)

            recheck = audit_posting(posting_text=fixed_text, application_form_text="", **last["params"])
            still = [f for f in recheck.findings if f.status == "FAIL"]
            if still:
                names = "; ".join(f.title for f in still)
                st.markdown(
                    f'<div class="note fail"><b>Still open after the rewrite:</b> {esc(names)}. '
                    "These need a decision from you.</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    '<div class="note pass"><b>Re-checked:</b> the rewritten posting has no required fixes.</div>',
                    unsafe_allow_html=True,
                )

            form_hits = extract_spans(last["form"]) if last["form"].strip() else None
            if form_hits and (form_hits.canadian_exp_violations or form_hits.pay_history_violations):
                items = "".join(
                    f"<li>{esc(t)}</li>" for t in form_hits.canadian_exp_violations + form_hits.pay_history_violations
                )
                st.markdown(
                    f'<div class="note fail"><b>Delete these from your application form.</b> The rewrite only '
                    f"changes the posting.<ul>{items}</ul></div>",
                    unsafe_allow_html=True,
                )

    else:
        st.markdown(
            '<ol class="steps"><li><b>Paste</b> your job ad and any screening questions.</li>'
            "<li><b>Audit</b> it against your province's rules.</li>"
            "<li><b>Fix</b> what is flagged, then keep the record for three years.</li></ol>",
            unsafe_allow_html=True,
        )

# =====================================================================
# TAB: BULK AUDIT
# =====================================================================
with tab_bulk:
    st.subheader("Bulk audit")
    st.markdown(
        '<div class="hint">Check many postings at once. Upload a CSV with one posting per row. '
        "The sidebar settings (province, employees, AI use) apply to every row.</div>",
        unsafe_allow_html=True,
    )
    t1, t2, _ = st.columns([1.3, 2.4, 2])
    t1.download_button("Download CSV template", data=template_csv(), file_name="postings_template.csv", mime="text/csv")
    up = st.file_uploader("Postings CSV", type=["csv"], help="Needs a posting_text column. requisition_id, role_title and application_form_text are optional.")
    save_bulk = st.checkbox("Also save every result to the records vault", value=False)

    if up is not None and st.button("Audit all postings", type="primary"):
        rows, messages = parse_csv(up.getvalue())
        results = audit_rows(
            rows,
            jurisdiction=jurisdiction,
            employer_employee_count=int(emp_count),
            is_publicly_advertised=is_public,
            uses_ai_screening=uses_ai,
        )
        saved = 0
        if save_bulk:
            for r in results:
                _, _, created = save_posting_version(
                    jurisdiction=jurisdiction,
                    requisition_code=r["requisition_id"],
                    role_title=r["role_title"],
                    posting_text=r["posting"],
                    application_form_text=r["form"],
                    overall_status=r["status"],
                    compliance_score=r["score"],
                    findings=r["findings"],
                )
                saved += int(created)
        st.session_state["bulk"] = {"results": results, "messages": messages, "saved": saved if save_bulk else None}

    bulk = st.session_state.get("bulk")
    if bulk:
        results = bulk["results"]
        for m in bulk["messages"]:
            st.markdown(f'<div class="note warn">{esc(m)}</div>', unsafe_allow_html=True)
        if not results:
            st.markdown('<div class="note fail">No postings could be read from that file.</div>', unsafe_allow_html=True)
        else:
            n_fix = sum(1 for r in results if r["status"] == "NON_COMPLIANT")
            n_note = sum(1 for r in results if r["status"] == "COMPLIANT" and r["notes"])
            n_ok = len(results) - n_fix - n_note
            cls = "fail" if n_fix else ("warn" if n_note else "pass")
            main = f"{n_fix} of {len(results)} posting{'s' if len(results) != 1 else ''} need fixes."
            sub = f"{n_ok} clean, {n_note} with notes to check."
            if bulk["saved"] is not None:
                sub += f" {bulk['saved']} saved to the vault."
            st.markdown(
                f'<div class="verdict {cls}"><div class="vmain">{esc(main)}</div><div class="vsub">{esc(sub)}</div></div>',
                unsafe_allow_html=True,
            )

            rows_html = []
            for r in results:
                cls_r = {"NON_COMPLIANT": "fail", "COMPLIANT": "warn" if r["notes"] else "pass", "EXEMPT": "pass"}[r["status"]]
                label = RESULT_LABEL[r["status"]] + (", check notes" if cls_r == "warn" else "")
                issues = "; ".join(r["problems"] + r["notes"]) or "None"
                rows_html.append(
                    [
                        esc(r["requisition_id"]),
                        esc(r["role_title"]),
                        f'<span class="st-{cls_r}">{esc(label)}</span>',
                        f'{r["score"]}%',
                        f'<div class="wrapcell">{esc(issues)}</div>',
                    ]
                )
            st.markdown(table(["Requisition", "Role", "Result", "Checks passed", "Issues"], rows_html), unsafe_allow_html=True)
            st.download_button("Download results (CSV)", data=results_csv(results), file_name="hireguard_bulk_results.csv", mime="text/csv")

            st.markdown("**Open a posting**")
            pick_i = st.selectbox(
                "Posting",
                options=list(range(len(results))),
                format_func=lambda i: f'{results[i]["requisition_id"]}: {results[i]["role_title"]}',
                label_visibility="collapsed",
            )
            r = results[pick_i]
            r_todo = numbered(r["findings"])
            bl, br = st.columns([3, 2], gap="large")
            with bl:
                st.markdown(sheet(mark_up(r["posting"], r_todo), "Job posting, problems highlighted"), unsafe_allow_html=True)
                if r["form"].strip():
                    st.markdown(sheet(mark_up(r["form"], r_todo), "Application form"), unsafe_allow_html=True)
            with br:
                st.markdown(ledger(r["findings"], show_passed=True), unsafe_allow_html=True)

# =====================================================================
# TAB 2: 45-DAY FOLLOW-UPS
# =====================================================================
with tab_sla:
    st.subheader("Interview follow-ups")
    st.markdown(
        '<div class="hint">In Ontario, interviewed applicants must hear back within 45 days of their last interview. '
        "Log each interview here, send the notice, and the proof is kept for three years.</div>",
        unsafe_allow_html=True,
    )

    with st.form("log_interview_form", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        iv_req = c1.text_input("Requisition ID", value=req_code)
        iv_name = c2.text_input("Applicant name")
        iv_email = c3.text_input("Applicant email")
        iv_date = c4.date_input("Last interview date", value=date.today())
        if st.form_submit_button("Add applicant") and iv_name.strip():
            add_interview(iv_req.strip(), iv_name.strip(), iv_email.strip(), iv_date)
            st.success(f"Added {iv_name.strip()}. Their 45 days started on {iv_date.isoformat()}.")

    interviews = list_interviews()  # re-read: the form above may have just added one
    pending = [i for i in interviews if not i["notified_date"]]
    done = [i for i in interviews if i["notified_date"]]

    if not pending:
        st.markdown(
            '<div class="note">No one is waiting on a reply. Add an interviewed applicant above to start their 45-day clock.</div>',
            unsafe_allow_html=True,
        )
    else:
        rows = []
        for iv in pending:
            text, cls = sla_label(iv["sla"])
            rows.append(
                [
                    f'{esc(iv["candidate_name"])}<div class="sub">{esc(iv["candidate_email"])}</div>',
                    esc(iv["requisition_code"]),
                    esc(iv["last_interview_date"]),
                    esc(iv["sla"]["deadline"]),
                    f'<span class="st-{cls}">{esc(text)}</span>',
                ]
            )
        st.markdown(table(["Applicant", "Requisition", "Interviewed", "Reply by", "Status"], rows), unsafe_allow_html=True)

        st.markdown("**Send a notice**")
        by_id = {i["id"]: i for i in pending}
        pick = st.selectbox(
            "Applicant",
            options=list(by_id.keys()),
            format_func=lambda k: f'{by_id[k]["candidate_name"]} ({by_id[k]["requisition_code"] or "no requisition"})',
        )
        iv = by_id[pick]
        decision_done = st.checkbox("A hiring decision has been made", key=f"dec_{pick}")
        role_by_req: dict[str, str] = {}
        for v in list_posting_versions():
            role_by_req.setdefault(v["requisition_code"], v["role_title"])
        draft = draft_45_day_candidate_notice(
            candidate_name=iv["candidate_name"],
            role_title=role_by_req.get(iv["requisition_code"], role_title),
            employer_name=employer_name,
            interview_date=iv["last_interview_date"],
            decision_made=decision_done,
        )
        # The key includes the checkbox state so the draft refreshes when it changes.
        final_notice = st.text_area("Notice", value=draft, height=230, key=f"txt_{pick}_{decision_done}")
        st.caption("Send this from your own email, then record it here.")
        if st.button("I sent this today", type="primary", key=f"btn_{pick}"):
            ret_date = record_candidate_notification(pick, date.today(), final_notice)
            st.toast(f"Recorded. Keep this until {ret_date}.")
            st.rerun()

    if done:
        with st.expander(f"Notified ({len(done)})"):
            rows = []
            for iv in done:
                text, cls = sla_label(iv["sla"])
                rows.append(
                    [
                        esc(iv["candidate_name"]),
                        esc(iv["requisition_code"]),
                        esc(iv["notified_date"]),
                        f'<span class="st-{cls}">{esc(text)}</span>',
                        esc(iv["retain_until_date"]),
                    ]
                )
            st.markdown(table(["Applicant", "Requisition", "Notified", "Result", "Keep until"], rows), unsafe_allow_html=True)

# =====================================================================
# TAB 3: RECORDS VAULT
# =====================================================================
with tab_vault:
    st.subheader("Records vault")
    st.markdown(
        '<div class="hint">Every audit is saved as a numbered version, locked against edits and linked to the record before it. '
        "When a posting comes down, mark it removed and the three-year retention period starts from that date.</div>",
        unsafe_allow_html=True,
    )

    versions = list_posting_versions()
    if not versions:
        st.markdown(
            '<div class="note">Nothing saved yet. Audit a posting and its first version will appear here.</div>',
            unsafe_allow_html=True,
        )
    else:
        vs = vault_status()
        if vs["broken_ids"]:
            ids = ", ".join(str(i) for i in vs["broken_ids"])
            st.markdown(
                f'<div class="note fail"><b>Some records were altered or are out of sequence</b> (record ids {esc(ids)}). '
                "Compare with an earlier export before relying on them.</div>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f'<div class="note pass"><b>All {vs["count"]} record{"s" if vs["count"] != 1 else ""} verified.</b> '
                f'Each one is linked to the one before it. Latest fingerprint: <code>{esc(vs["head"][:16])}</code></div>',
                unsafe_allow_html=True,
            )
        with st.expander("Full fingerprint"):
            st.code(vs["head"], language=None)
            st.caption(
                "Copy this somewhere outside this computer. If the vault is ever missing its newest records, "
                "this is how you'd prove it."
            )

        req_codes = sorted({v["requisition_code"] for v in versions})
        c_sel, c_dt, c_btn = st.columns([2, 1, 1.2])
        target_req = c_sel.selectbox("Requisition taken down", req_codes)
        rem_dt = c_dt.date_input("Date removed", value=date.today())
        c_btn.markdown("<div style='height:1.85rem'></div>", unsafe_allow_html=True)
        if c_btn.button("Mark removed", use_container_width=True):
            until = mark_requisition_removed(target_req, rem_dt)
            st.toast(f"{target_req} must be kept until {until}.")
            st.rerun()

        st.download_button(
            "Download everything (JSON)",
            data=json.dumps(versions, indent=2),
            file_name=f"hireguard_vault_{date.today().isoformat()}.json",
            mime="application/json",
        )

        rows = []
        for v in versions:
            cls = "pass" if v["verified"] else "fail"
            integrity = ("Altered" if not v["verified"] else ("Verified, not chained" if v["chain_status"] == "legacy" else "Verified"))
            rows.append(
                [
                    esc(v["requisition_code"]),
                    f'v{v["version_num"]}',
                    esc(v["role_title"]),
                    esc(v["jurisdiction"]),
                    esc(v["overall_status"].replace("_", " ").capitalize()),
                    esc(v["created_at"].replace("T", " ")),
                    esc(v["retain_until_date"] or "Still public"),
                    f'<span class="st-{cls}">{integrity}</span>',
                ]
            )
        st.markdown(
            table(["Requisition", "Version", "Role", "Province", "Result", "Saved", "Keep until", "Integrity"], rows),
            unsafe_allow_html=True,
        )

        st.markdown("**Open a version**")
        labels = {v["id"]: f'{v["requisition_code"]}, version {v["version_num"]}: {v["role_title"]}' for v in versions}
        vid = st.selectbox("Version", options=list(labels.keys()), format_func=lambda k: labels[k], label_visibility="collapsed")
        v = next(x for x in versions if x["id"] == vid)
        v_findings = json.loads(v["findings_json"])
        v_todo = numbered(v_findings)
        vl, vr = st.columns([3, 2], gap="large")
        with vl:
            st.markdown(sheet(mark_up(v["posting_text"], v_todo), "Job posting as saved"), unsafe_allow_html=True)
            if (v["application_form_text"] or "").strip():
                st.markdown(sheet(mark_up(v["application_form_text"], v_todo), "Application form as saved"), unsafe_allow_html=True)
        with vr:
            st.markdown(ledger(v_findings, show_passed=True), unsafe_allow_html=True)
            st.caption(f'SHA-256: {v["sha256_digest"]}')

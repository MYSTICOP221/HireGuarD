"""Run from the project root:  python tests/test_smoke.py   (or: pytest tests)"""
import pathlib, sqlite3, sys, tempfile
from dataclasses import asdict
from datetime import date, timedelta

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import vault_db

vault_db.DB_PATH = pathlib.Path(tempfile.mkdtemp()) / "test.db"  # never touch the real DB

import bulk
from rewriter import generate_compliant_posting
from rules_engine import audit_posting, extract_spans
from ui_helpers import BROKEN_FORM, BROKEN_POSTING, CLEAN_POSTING, diff_html, ledger, mark_up, numbered, table

ON = dict(jurisdiction="ON", employer_employee_count=45, is_publicly_advertised=True, uses_ai_screening=True)


def fresh_db():
    vault_db.DB_PATH = pathlib.Path(tempfile.mkdtemp()) / "t.db"
    vault_db.init_db()


def save(req="R1", posting=BROKEN_POSTING, form=BROKEN_FORM):
    r = audit_posting(posting, form, **ON)
    return vault_db.save_posting_version("ON", req, "Analyst", posting, form, r.overall_status,
                                         r.compliance_score, [asdict(f) for f in r.findings])


def drop_triggers():  # what a determined attacker with file access would do first
    with vault_db.get_conn() as c:
        for (n,) in c.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():
            c.execute(f"DROP TRIGGER {n}")


# ---------------- rules engine ----------------
def test_broken_posting_fails_all_four_ontario_rules():
    r = audit_posting(BROKEN_POSTING, BROKEN_FORM, **ON)
    assert r.overall_status == "NON_COMPLIANT"
    assert {f.rule_id for f in r.findings if f.status == "FAIL"} == {"ON-PAY-02", "ON-CANEXP-03", "ON-AI-04", "ON-VAC-05"}
    assert any(f.rule_id == "ON-HIST-06" and f.status == "WARNING" for f in r.findings)


def test_clean_posting_passes():
    r = audit_posting(CLEAN_POSTING, "", **ON)
    assert r.overall_status == "COMPLIANT" and r.compliance_score == 100


def test_exemptions():
    assert audit_posting(BROKEN_POSTING, **{**ON, "employer_employee_count": 10}).overall_status == "EXEMPT"
    assert audit_posting(BROKEN_POSTING, **{**ON, "is_publicly_advertised": False}).overall_status == "EXEMPT"


def test_negated_phrases_are_not_violations():
    for ok in ["No Canadian experience required.", "Canadian experience is not necessary.", "We do not require Canadian credentials."]:
        assert not extract_spans(ok).canadian_exp_violations, ok
    assert not extract_spans("We will not ask about salary history.").pay_history_violations
    assert extract_spans("Must have Canadian experience; no exceptions.").canadian_exp_violations


def test_ai_denial_is_not_a_disclosure():
    assert not extract_spans("We do not use AI to screen applicants.").ai_disclosure_present
    assert extract_spans("We use AI tools to screen applicants.").ai_disclosure_present
    assert extract_spans("We don't use AI to rank people. We use AI to screen CVs.").ai_disclosure_present


# ---------------- rewriter ----------------
def test_rewrite_never_invents_pay_and_recheck_catches_it():
    r = audit_posting(BROKEN_POSTING, "", **ON)
    fixed = generate_compliant_posting(BROKEN_POSTING, r)
    assert "[NARROW PAY RANGE" in fixed and "Canadian" not in fixed
    assert any(f.rule_id == "ON-PAY-01" and f.status == "FAIL" for f in audit_posting(fixed, "", **ON).findings)


def test_rewrite_with_pay_override_is_compliant():
    r = audit_posting(BROKEN_POSTING, "", **ON)
    fixed = generate_compliant_posting(BROKEN_POSTING, r, pay_min=65000, pay_max=100000)
    assert audit_posting(fixed, "", **ON).overall_status == "COMPLIANT"


def test_rewrite_keeps_pay_on_same_line_as_violation():
    text = "Role. Pay: $180,000 - $260,000 per year. Needs Canadian experience."
    fixed = generate_compliant_posting(text, audit_posting(text, "", **ON))
    assert "$180,000" in fixed and "Canadian" not in fixed


# ---------------- rendering ----------------
def test_markup_is_single_line_and_dollar_safe():
    fs = [asdict(f) for f in audit_posting(BROKEN_POSTING, BROKEN_FORM, **ON).findings]
    html = mark_up(BROKEN_POSTING, numbered(fs))
    assert 'class="hit"' in html and "\n" not in html and "$" not in html
    for out in (ledger(fs, True), diff_html(BROKEN_POSTING, "x\ny"), table(["a"], [["<b>x</b>"]])):
        assert "\n" not in out


# ---------------- vault ----------------
def test_dedupe_and_versions():
    fresh_db()
    a = save(); b = save()
    assert a[2] is True and b[2] is False and a[:2] == b[:2]
    c = save(posting=BROKEN_POSTING + "\nExtra line.")
    assert c[1] == 2 and c[2] is True


def test_chain_is_intact_then_detects_edit_delete_and_rehash():
    fresh_db()
    for i in (1, 2, 3):
        save(req=f"R{i}")
    assert vault_db.vault_status()["broken_ids"] == [] and all(v["verified"] for v in vault_db.list_posting_versions())

    # The database itself refuses edits and deletes.
    for sql in ("UPDATE posting_versions SET posting_text='x' WHERE id=1", "DELETE FROM posting_versions WHERE id=2"):
        try:
            with vault_db.get_conn() as c:
                c.execute(sql)
            assert False, "should have been blocked: " + sql
        except sqlite3.DatabaseError:
            pass

    drop_triggers()
    with vault_db.get_conn() as c:  # 1) naive edit
        c.execute("UPDATE posting_versions SET posting_text='edited' WHERE id=1")
    assert 1 in vault_db.vault_status()["broken_ids"]

    fresh_db()
    for i in (1, 2, 3):
        save(req=f"R{i}")
    drop_triggers()
    with vault_db.get_conn() as c:  # 2) delete a middle record: the next one no longer links
        c.execute("DELETE FROM posting_versions WHERE id=2")
    assert vault_db.vault_status()["broken_ids"] == [3]

    fresh_db()
    for i in (1, 2, 3):
        save(req=f"R{i}")
    r1 = next(v for v in vault_db.list_posting_versions() if v["id"] == 1)  # read first: init_db() restores the locks
    drop_triggers()
    new_digest = vault_db.compute_sha256("edited", r1["application_form_text"], r1["findings_json"])
    with vault_db.get_conn() as c:  # 3) edit AND recompute the content hash: chain still breaks
        c.execute("UPDATE posting_versions SET posting_text='edited', sha256_digest=? WHERE id=1", (new_digest,))
    assert 1 in vault_db.vault_status()["broken_ids"]


def test_retention_lock_and_calendar_years():
    fresh_db()
    save()
    until = vault_db.mark_requisition_removed("R1", date(2026, 11, 27))
    assert until == "2029-11-27"
    assert vault_db.add_years(date(2024, 2, 29), 3).isoformat() == "2027-03-01"
    try:  # still under retention: cannot delete
        with vault_db.get_conn() as c:
            c.execute("DELETE FROM posting_versions")
        assert False
    except sqlite3.DatabaseError:
        pass
    vault_db.mark_requisition_removed("R1", date(2020, 1, 1))  # retention ended in 2023
    with vault_db.get_conn() as c:
        c.execute("DELETE FROM posting_versions")
    assert vault_db.list_posting_versions() == []


def test_old_database_is_migrated():
    vault_db.DB_PATH = pathlib.Path(tempfile.mkdtemp()) / "old.db"
    vault_db.DB_PATH.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(vault_db.DB_PATH)
    con.execute("""CREATE TABLE posting_versions (id INTEGER PRIMARY KEY AUTOINCREMENT, jurisdiction TEXT NOT NULL,
        requisition_code TEXT NOT NULL, version_num INTEGER NOT NULL, role_title TEXT NOT NULL, posting_text TEXT NOT NULL,
        application_form_text TEXT DEFAULT '', overall_status TEXT NOT NULL, compliance_score INTEGER NOT NULL,
        findings_json TEXT NOT NULL, sha256_digest TEXT NOT NULL, created_at TEXT NOT NULL,
        removed_from_public_date TEXT, retain_until_date TEXT)""")
    d = vault_db.compute_sha256("old posting", "", "[]")
    con.execute("INSERT INTO posting_versions (jurisdiction,requisition_code,version_num,role_title,posting_text,overall_status,compliance_score,findings_json,sha256_digest,created_at) VALUES ('ON','OLD',1,'x','old posting','COMPLIANT',100,'[]',?,'2025-01-01T00:00:00')", (d,))
    con.commit(); con.close()
    v = vault_db.list_posting_versions()[0]
    assert v["chain_status"] == "legacy" and v["verified"]
    save(req="NEW")  # new records chain from GENESIS and the vault stays healthy
    assert vault_db.vault_status()["broken_ids"] == []


def test_45_day_tracker_and_locked_notice():
    fresh_db()
    vault_db.add_interview("R1", "A", "a@x.ca", date.today() - timedelta(days=50))
    iv = vault_db.list_interviews()[-1]
    assert iv["sla"]["status"] == "OVERDUE_VIOLATION"
    vault_db.record_candidate_notification(iv["id"], date.today(), "notice")
    assert vault_db.list_interviews()[-1]["sla"]["status"] == "NOTIFIED_LATE"
    vault_db.record_candidate_notification(iv["id"], date.today() + timedelta(days=9), "changed")  # second click: ignored
    assert vault_db.list_interviews()[-1]["notice_text"] == "notice"
    try:
        with vault_db.get_conn() as c:
            c.execute("UPDATE interviews SET notice_text='forged'")
        assert False
    except sqlite3.DatabaseError:
        pass


# ---------------- bulk ----------------
def test_bulk_audit_roundtrip():
    rows, msgs = bulk.parse_csv(bulk.template_csv().encode())
    assert len(rows) == 2 and not msgs
    res = bulk.audit_rows(rows, **ON)
    assert [r["status"] for r in res] == ["NON_COMPLIANT", "COMPLIANT"]
    assert "Needs fixes" in bulk.results_csv(res)


def test_bulk_parse_edge_cases():
    rows, msgs = bulk.parse_csv(b"Title,Description\nAnalyst,We hire.\nEmpty,\n")
    assert len(rows) == 1 and rows[0]["role_title"] == "Analyst" and any("Row 3" in m for m in msgs)
    assert bulk.parse_csv(b"foo,bar\n1,2\n")[0] == []
    assert bulk.parse_csv(b"")[1]
    res = bulk.audit_rows([{"row": 2, "requisition_id": "=HYPERLINK(1)", "role_title": "x", "posting": "p", "form": ""}], **ON)
    assert "'=HYPERLINK" in bulk.results_csv(res)  # spreadsheet formulas are neutralised


# ---------------- the app itself (needs streamlit installed) ----------------
def test_app_loads_without_exceptions():
    try:
        from streamlit.testing.v1 import AppTest
    except ImportError:
        print("  SKIPPED: streamlit not installed, so the app itself was not loaded")
        return
    fresh_db()
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert not at.exception, at.exception


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]
    failed = 0
    for name, fn in tests:
        try:
            fn(); print("PASS", name)
        except Exception as e:
            failed += 1; print("FAIL", name, "->", repr(e))
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)

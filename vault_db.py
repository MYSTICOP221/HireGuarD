from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

from rules_engine import evaluate_interview_sla

DB_PATH = Path(__file__).parent / "data" / "hireguard.db"


def add_years(d: date, years: int) -> date:
    """Calendar-year addition (Feb 29 rolls to Mar 1 in non-leap years)."""
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, month=3, day=1)


GENESIS = "GENESIS"


def link_hash(prev: str, digest: str, requisition_code: str, version_num: int, jurisdiction: str,
              role_title: str, overall_status: str, score: int, created_at: str) -> str:
    """Hash that ties a record to the one before it, so deleting or reordering rows is detectable."""
    payload = json.dumps(
        [prev, digest, requisition_code, version_num, jurisdiction, role_title, overall_status, score, created_at]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS posting_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                jurisdiction TEXT NOT NULL,
                requisition_code TEXT NOT NULL,
                version_num INTEGER NOT NULL,
                role_title TEXT NOT NULL,
                posting_text TEXT NOT NULL,
                application_form_text TEXT DEFAULT '',
                overall_status TEXT NOT NULL,
                compliance_score INTEGER NOT NULL,
                findings_json TEXT NOT NULL,
                sha256_digest TEXT NOT NULL,
                created_at TEXT NOT NULL,
                removed_from_public_date TEXT,
                retain_until_date TEXT,
                prev_hash TEXT,
                chain_hash TEXT
            );

            CREATE TABLE IF NOT EXISTS interviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                requisition_code TEXT DEFAULT '',
                candidate_name TEXT NOT NULL,
                candidate_email TEXT DEFAULT '',
                last_interview_date TEXT NOT NULL,
                notified_date TEXT,
                notice_text TEXT DEFAULT '',
                retain_until_date TEXT
            );
            """
        )
        # Databases made by an older version lack the chain columns.
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(posting_versions)")}
        for col in ("prev_hash", "chain_hash"):
            if col not in cols:
                conn.execute(f"ALTER TABLE posting_versions ADD COLUMN {col} TEXT")

        # Database-level locks: saved content cannot be edited, and nothing under retention can be deleted.
        conn.executescript(
            """
            CREATE TRIGGER IF NOT EXISTS posting_versions_no_edit
            BEFORE UPDATE OF jurisdiction, requisition_code, version_num, role_title, posting_text,
                application_form_text, overall_status, compliance_score, findings_json,
                sha256_digest, created_at, prev_hash, chain_hash ON posting_versions
            BEGIN SELECT RAISE(ABORT, 'Saved versions cannot be edited'); END;

            CREATE TRIGGER IF NOT EXISTS posting_versions_no_delete
            BEFORE DELETE ON posting_versions
            WHEN OLD.retain_until_date IS NULL OR OLD.retain_until_date > date('now')
            BEGIN SELECT RAISE(ABORT, 'Record is under retention and cannot be deleted'); END;

            CREATE TRIGGER IF NOT EXISTS interviews_no_delete
            BEFORE DELETE ON interviews
            WHEN OLD.notified_date IS NOT NULL AND OLD.retain_until_date > date('now')
            BEGIN SELECT RAISE(ABORT, 'Notice record is under retention and cannot be deleted'); END;

            CREATE TRIGGER IF NOT EXISTS interviews_notice_locked
            BEFORE UPDATE OF notice_text, notified_date, retain_until_date ON interviews
            WHEN OLD.notified_date IS NOT NULL
            BEGIN SELECT RAISE(ABORT, 'A recorded notice cannot be edited'); END;
            """
        )


def compute_sha256(posting_text: str, app_form_text: str, findings_json: str) -> str:
    raw = f"{posting_text}||{app_form_text}||{findings_json}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def save_posting_version(
    jurisdiction: str,
    requisition_code: str,
    role_title: str,
    posting_text: str,
    application_form_text: str,
    overall_status: str,
    compliance_score: int,
    findings: list[dict],
) -> tuple[int, int, bool]:
    """Save a new version. Returns (row id, version number, created).

    If the latest version of this requisition is identical, nothing is written and created is False.
    """
    init_db()
    findings_json = json.dumps(findings, indent=2)
    digest = compute_sha256(posting_text, application_form_text, findings_json)
    now = datetime.now().isoformat(timespec="seconds")

    with get_conn() as conn:
        last = conn.execute(
            """SELECT id, version_num, sha256_digest, jurisdiction FROM posting_versions
               WHERE requisition_code = ? ORDER BY version_num DESC LIMIT 1""",
            (requisition_code,),
        ).fetchone()
        if last and last["sha256_digest"] == digest and last["jurisdiction"] == jurisdiction:
            return int(last["id"]), int(last["version_num"]), False

        next_version = (int(last["version_num"]) if last else 0) + 1
        prev_row = conn.execute(
            "SELECT chain_hash FROM posting_versions WHERE chain_hash IS NOT NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        prev = prev_row["chain_hash"] if prev_row else GENESIS
        chain = link_hash(prev, digest, requisition_code, next_version, jurisdiction,
                          role_title, overall_status, compliance_score, now)
        cur = conn.execute(
            """
            INSERT INTO posting_versions (
                jurisdiction, requisition_code, version_num, role_title, posting_text,
                application_form_text, overall_status, compliance_score, findings_json,
                sha256_digest, created_at, prev_hash, chain_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (jurisdiction, requisition_code, next_version, role_title, posting_text,
             application_form_text, overall_status, compliance_score, findings_json,
             digest, now, prev, chain),
        )
        return int(cur.lastrowid), next_version, True


def mark_requisition_removed(requisition_code: str, removal_date: date) -> str:
    retain_until = add_years(removal_date, 3).isoformat()
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE posting_versions
            SET removed_from_public_date = ?, retain_until_date = ?
            WHERE requisition_code = ?
            """,
            (removal_date.isoformat(), retain_until, requisition_code),
        )
    return retain_until


def _verify(rows: list[dict]) -> tuple[dict[int, dict], str, list[int]]:
    """Check every row's content hash and its link to the previous row (rows in id order).

    Returns (per-row result by id, current head hash, ids of broken rows).
    """
    prev = GENESIS
    out: dict[int, dict] = {}
    broken: list[int] = []
    for r in rows:
        content_ok = compute_sha256(r["posting_text"], r["application_form_text"], r["findings_json"]) == r["sha256_digest"]
        if r["chain_hash"] is None:
            chain = "legacy"  # saved before chaining existed
        else:
            expected = link_hash(prev, r["sha256_digest"], r["requisition_code"], r["version_num"],
                                 r["jurisdiction"], r["role_title"], r["overall_status"],
                                 r["compliance_score"], r["created_at"])
            chain = "ok" if (r["prev_hash"] == prev and r["chain_hash"] == expected) else "broken"
            prev = r["chain_hash"]
        if not content_ok or chain == "broken":
            broken.append(r["id"])
        out[r["id"]] = {"integrity_valid": content_ok, "chain_status": chain}
    return out, prev, broken


def _all_rows(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM posting_versions ORDER BY id ASC")]


def list_posting_versions() -> list[dict]:
    init_db()
    with get_conn() as conn:
        rows = _all_rows(conn)
    checks, _, _ = _verify(rows)
    for r in rows:
        r.update(checks[r["id"]])
        r["verified"] = r["integrity_valid"] and r["chain_status"] != "broken"
    rows.sort(key=lambda r: (r["requisition_code"], -r["version_num"]))
    return rows


def vault_status() -> dict:
    """Whole-vault integrity: record count, head hash, and ids of altered or out-of-sequence records."""
    init_db()
    with get_conn() as conn:
        rows = _all_rows(conn)
    _, head, broken = _verify(rows)
    return {"count": len(rows), "head": head if rows else None, "broken_ids": broken}


def add_interview(
    requisition_code: str,
    candidate_name: str,
    candidate_email: str,
    last_interview_date: date,
) -> int:
    init_db()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO interviews (
                requisition_code, candidate_name, candidate_email, last_interview_date
            ) VALUES (?, ?, ?, ?)
            """,
            (
                requisition_code,
                candidate_name,
                candidate_email,
                last_interview_date.isoformat(),
            ),
        )
        return int(cur.lastrowid)


def record_candidate_notification(interview_id: int, notified_date: date, notice_text: str) -> str:
    retain_until = add_years(notified_date, 3).isoformat()
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE interviews
            SET notified_date = ?, notice_text = ?, retain_until_date = ?
            WHERE id = ? AND notified_date IS NULL
            """,
            (notified_date.isoformat(), notice_text, retain_until, interview_id),
        )
    return retain_until


def list_interviews() -> list[dict]:
    init_db()
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM interviews ORDER BY last_interview_date ASC").fetchall()
        out = []
        for r in rows:
            item = dict(r)
            last_dt = date.fromisoformat(item["last_interview_date"])
            notif_dt = date.fromisoformat(item["notified_date"]) if item["notified_date"] else None
            item["sla"] = evaluate_interview_sla(last_dt, notif_dt)
            out.append(item)
        return out
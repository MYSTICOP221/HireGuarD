# HireGuarD
 
Audit Canadian job postings, track 45-day interview follow-ups, keep records for three years.
 
**Live demo:** https://hireguardop.streamlit.app/
 
The demo shares one temporary database between all visitors and has no login. Use sample or made-up data only, never real applicant details.
 
## Run
    pip install -r requirements.txt
    streamlit run app.py
 
## Test
    python tests/test_smoke.py      # 17 checks, uses a temporary database
 
## Files
- `app.py` the interface. `ui_helpers.py` rendering helpers. `bulk.py` CSV audit.
- `rules_engine.py` the rules. `rewriter.py` the fixes. `vault_db.py` storage, locks and hash chain.
- `sample_postings.csv` a ready-made file for the Bulk audit tab.
- `tamper_demo.py` shows the vault catching a forged edit.
## Not legal advice
HireGuarD is a screening aid, not legal advice. Employment rules change and differ by province, so
check results against the official government guidance before you publish or rely on them.
Detection is pattern-based, so unusual wording can be missed or wrongly flagged.
 
## Data
Records are stored in `data/hireguard.db` on the machine running the app. Applicant names and emails
are stored unencrypted, and the app has no login, so run it somewhere only trusted people can reach.
The vault detects edits and removals inside it; keep a copy of the "Full fingerprint" outside the
machine to prove nothing was cut from the end.
 
## License
[MIT](LICENSE)
 
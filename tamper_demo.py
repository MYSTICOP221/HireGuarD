"""Demo: try to cheat the vault, then see it get caught.

1. Run this with the app stopped.   2. Start the app and open the Records vault tab.
It tries a plain edit first (the database refuses), then does what a determined person would:
removes the database's locks and edits record 1 directly. The vault should flag record 1 as Altered.
Delete data/hireguard.db afterwards to start clean.
"""
import sqlite3
from pathlib import Path

db = Path(__file__).parent / "data" / "hireguard.db"
if not db.exists():
    raise SystemExit("No database yet. Run an audit in the app first.")

con = sqlite3.connect(db)
try:
    con.execute("UPDATE posting_versions SET posting_text = 'edited' WHERE id = 1")
except sqlite3.DatabaseError as e:
    print("Step 1: the database refused the edit ->", e)

for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
    con.execute(f"DROP TRIGGER {name}")
con.execute("UPDATE posting_versions SET posting_text = 'edited' WHERE id = 1")
con.commit()
print("Step 2: locks removed and record 1 edited. Start the app and open the Records vault tab.")

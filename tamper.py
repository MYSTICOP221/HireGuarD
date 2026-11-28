import sqlite3

c = sqlite3.connect("data/hireguard.db")
c.execute("UPDATE posting_versions SET posting_text = 'edited' WHERE version_num = 1")
c.commit()
print("v1 has been edited")
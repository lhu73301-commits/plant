import sqlite3

conn = sqlite3.connect("ubox.db", timeout=2)
try:
    conn.execute(
        "UPDATE ubox_genes SET description = description WHERE id = (SELECT id FROM ubox_genes LIMIT 1)"
    )
    conn.commit()
    print("write-ok")
finally:
    conn.close()

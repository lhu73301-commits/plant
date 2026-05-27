import sqlite3


conn = sqlite3.connect("ubox.db")
cur = conn.cursor()
try:
    total = cur.execute("SELECT COUNT(*) FROM ubox_genes").fetchone()[0]
    species = cur.execute(
        "SELECT species, COUNT(*) FROM ubox_genes GROUP BY species ORDER BY COUNT(*) DESC LIMIT 6"
    ).fetchall()
    with_protein = cur.execute(
        "SELECT COUNT(*) FROM ubox_genes WHERE protein_sequence IS NOT NULL AND protein_sequence != ''"
    ).fetchone()[0]
    print("total", total)
    print("top_species", species)
    print("with_protein_seq", with_protein)
finally:
    conn.close()

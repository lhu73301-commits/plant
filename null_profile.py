import sqlite3


FIELDS = [
    "gene_name",
    "chromosome",
    "start_pos",
    "end_pos",
    "strand",
    "protein_length",
    "subcellular_location",
    "description",
    "pubmed_id",
    "dna_sequence",
    "protein_sequence",
]


conn = sqlite3.connect("ubox.db")
cur = conn.cursor()
try:
    total = cur.execute("SELECT COUNT(*) FROM ubox_genes").fetchone()[0]
    print("total_rows", total)
    for field in FIELDS:
        q = f"SELECT COUNT(*) FROM ubox_genes WHERE {field} IS NULL OR {field} = ''"
        n = cur.execute(q).fetchone()[0]
        pct = (n * 100.0 / total) if total else 0.0
        print(f"{field}: missing={n} ({pct:.1f}%)")
finally:
    conn.close()

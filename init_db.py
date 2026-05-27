import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "ubox.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"
SEED_PATH = BASE_DIR / "seed_data.csv"


def init_schema(conn: sqlite3.Connection) -> None:
    with SCHEMA_PATH.open("r", encoding="utf-8") as f:
        conn.executescript(f.read())


def seed_data(conn: sqlite3.Connection) -> int:
    with SEED_PATH.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    normalized_rows = []
    for r in rows:
        normalized_rows.append(
            {
                "gene_id": r.get("gene_id"),
                "gene_name": r.get("gene_name"),
                "species": r.get("species"),
                "chromosome": r.get("chromosome"),
                "start_pos": r.get("start_pos"),
                "end_pos": r.get("end_pos"),
                "strand": r.get("strand"),
                "protein_length": r.get("protein_length"),
                "subcellular_location": r.get("subcellular_location"),
                "description": r.get("description"),
                "pubmed_id": r.get("pubmed_id"),
                "dna_sequence": r.get("dna_sequence"),
                "protein_sequence": r.get("protein_sequence"),
            }
        )

    sql = """
    INSERT INTO ubox_genes (
        gene_id, gene_name, species, chromosome, start_pos, end_pos, strand,
        protein_length, subcellular_location, description, pubmed_id, dna_sequence, protein_sequence
    ) VALUES (
        :gene_id, :gene_name, :species, :chromosome, :start_pos, :end_pos, :strand,
        :protein_length, :subcellular_location, :description, :pubmed_id, :dna_sequence, :protein_sequence
    )
    ON CONFLICT(gene_id) DO UPDATE SET
        gene_name = excluded.gene_name,
        species = excluded.species,
        chromosome = excluded.chromosome,
        start_pos = excluded.start_pos,
        end_pos = excluded.end_pos,
        strand = excluded.strand,
        protein_length = excluded.protein_length,
        subcellular_location = excluded.subcellular_location,
        description = excluded.description,
        pubmed_id = excluded.pubmed_id,
        dna_sequence = excluded.dna_sequence,
        protein_sequence = excluded.protein_sequence
    """
    conn.executemany(sql, normalized_rows)
    conn.commit()
    return len(normalized_rows)


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        init_schema(conn)
        count = seed_data(conn)
    finally:
        conn.close()
    print(f"Database initialized: {DB_PATH}")
    print(f"Rows upserted: {count}")


if __name__ == "__main__":
    main()

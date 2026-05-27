import argparse
import csv
import sqlite3
import tempfile
import urllib.request
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "ubox.db"


FIELD_ALIASES = {
    "gene_id": ["gene_id", "gene", "gene model", "transcript_name", "transcript id", "name"],
    "gene_name": ["gene_name", "symbol", "locus_name", "locus"],
    "species": ["species", "organism", "taxon"],
    "chromosome": ["chromosome", "chr", "seqid", "scaffold"],
    "start_pos": ["start_pos", "start", "gene_start"],
    "end_pos": ["end_pos", "end", "gene_end"],
    "strand": ["strand"],
    "protein_length": ["protein_length", "aa_length", "length", "protein_len"],
    "subcellular_location": ["subcellular_location", "subcellular", "location"],
    "description": ["description", "annotation", "function", "defline"],
    "pubmed_id": ["pubmed_id", "pubmed", "pmid"],
    "dna_sequence": ["dna_sequence", "cds", "dna", "nucleotide_sequence"],
    "protein_sequence": ["protein_sequence", "protein", "peptide_sequence", "aa_sequence"],
}


UPSERT_SQL = """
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
    dna_sequence = COALESCE(excluded.dna_sequence, ubox_genes.dna_sequence),
    protein_sequence = COALESCE(excluded.protein_sequence, ubox_genes.protein_sequence)
"""


def normalize_key(key: str) -> str:
    return "".join(ch for ch in key.strip().lower() if ch.isalnum() or ch == "_")


def detect_delimiter(path: Path) -> str:
    preview = path.read_text(encoding="utf-8-sig", errors="ignore")[:4096]
    try:
        return csv.Sniffer().sniff(preview, delimiters=",\t;|").delimiter
    except csv.Error:
        return ","


def parse_int(value: str | None) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def pick_value(row: dict, aliases: list[str]) -> str | None:
    for alias in aliases:
        key = normalize_key(alias)
        if key in row:
            raw = row[key]
            if raw is None:
                continue
            text = str(raw).strip()
            if text:
                return text
    return None


def row_to_payload(row: dict, default_species: str | None) -> dict | None:
    gene_id = pick_value(row, FIELD_ALIASES["gene_id"])
    species = pick_value(row, FIELD_ALIASES["species"]) or default_species
    if not gene_id or not species:
        return None
    return {
        "gene_id": gene_id,
        "gene_name": pick_value(row, FIELD_ALIASES["gene_name"]),
        "species": species,
        "chromosome": pick_value(row, FIELD_ALIASES["chromosome"]),
        "start_pos": parse_int(pick_value(row, FIELD_ALIASES["start_pos"])),
        "end_pos": parse_int(pick_value(row, FIELD_ALIASES["end_pos"])),
        "strand": pick_value(row, FIELD_ALIASES["strand"]),
        "protein_length": parse_int(pick_value(row, FIELD_ALIASES["protein_length"])),
        "subcellular_location": pick_value(row, FIELD_ALIASES["subcellular_location"]),
        "description": pick_value(row, FIELD_ALIASES["description"]),
        "pubmed_id": pick_value(row, FIELD_ALIASES["pubmed_id"]),
        "dna_sequence": pick_value(row, FIELD_ALIASES["dna_sequence"]),
        "protein_sequence": pick_value(row, FIELD_ALIASES["protein_sequence"]),
    }


def read_rows(path: Path) -> list[dict]:
    delimiter = detect_delimiter(path)
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        rows = []
        for raw in reader:
            rows.append({normalize_key(k): v for k, v in (raw or {}).items() if k is not None})
        return rows


def download_to_temp(url: str) -> Path:
    target = Path(tempfile.gettempdir()) / "phytozome_export.csv"
    urllib.request.urlretrieve(url, target)
    return target


def import_data(source: Path, default_species: str | None, db_path: Path) -> tuple[int, int]:
    parsed_rows = read_rows(source)
    payloads: list[dict] = []
    skipped = 0
    for row in parsed_rows:
        payload = row_to_payload(row, default_species=default_species)
        if payload is None:
            skipped += 1
            continue
        payloads.append(payload)

    if not payloads:
        return 0, skipped

    conn = sqlite3.connect(db_path)
    try:
        conn.executemany(UPSERT_SQL, payloads)
        conn.commit()
    finally:
        conn.close()
    return len(payloads), skipped


def main() -> None:
    parser = argparse.ArgumentParser(description="Download/Import Phytozome data into ubox.db")
    parser.add_argument("--file", help="Local CSV/TSV file exported from Phytozome")
    parser.add_argument("--url", help="Direct downloadable URL from Phytozome export")
    parser.add_argument("--species", help="Fallback species name for rows missing species")
    parser.add_argument("--db", default=str(DB_PATH), help="SQLite db path (default: ./ubox.db)")
    args = parser.parse_args()

    if not args.file and not args.url:
        raise SystemExit("Please provide --file or --url.")

    source = Path(args.file).resolve() if args.file else download_to_temp(args.url)
    inserted, skipped = import_data(source, default_species=args.species, db_path=Path(args.db))
    print(f"Done. Imported/updated: {inserted}, skipped: {skipped}, source: {source}")


if __name__ == "__main__":
    main()

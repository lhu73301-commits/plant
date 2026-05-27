import csv
import urllib.parse
import urllib.request
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
OUT_PATH = BASE_DIR / "official_ubox_uniprot.csv"


def fetch_tsv(query: str) -> str:
    params = {
        "query": query,
        "format": "tsv",
        "fields": ",".join(
            [
                "accession",
                "id",
                "gene_primary",
                "organism_name",
                "protein_name",
                "cc_function",
                "length",
                "xref_geneid",
                "sequence",
            ]
        ),
        "size": "500",
    }
    url = "https://rest.uniprot.org/uniprotkb/search?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=60) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def parse_tsv(tsv_text: str, species_name: str) -> list[dict]:
    lines = tsv_text.splitlines()
    if not lines:
        return []
    reader = csv.DictReader(lines, delimiter="\t")
    rows: list[dict] = []
    for r in reader:
        protein_name = (r.get("Protein names") or "").lower()
        if "u-box" not in protein_name and "ubox" not in protein_name:
            continue
        gene_id = (r.get("Gene Names (primary)") or "").strip() or (r.get("Entry") or "").strip()
        if not gene_id:
            continue
        description = (r.get("Function [CC]") or "").strip() or "U-box related protein from UniProt"
        protein_seq = (r.get("Sequence") or "").strip() or None
        length_text = (r.get("Length") or "").strip()
        try:
            protein_length = int(length_text) if length_text else None
        except ValueError:
            protein_length = None
        rows.append(
            {
                "gene_id": gene_id,
                "gene_name": (r.get("Entry Name") or "").strip() or None,
                "species": species_name,
                "chromosome": None,
                "start_pos": None,
                "end_pos": None,
                "strand": None,
                "protein_length": protein_length,
                "subcellular_location": None,
                "description": description[:2000],
                "pubmed_id": (r.get("GeneID") or "").strip() or None,
                "dna_sequence": None,
                "protein_sequence": protein_seq,
            }
        )
    return rows


def main() -> None:
    species_queries = [
        ("Arabidopsis thaliana", "(organism_id:3702) AND ubox"),
        ("Oryza sativa", "(organism_id:4530) AND ubox"),
        ("Zea mays", "(organism_id:4577) AND ubox"),
        ("Triticum aestivum", "(organism_id:4565) AND ubox"),
        ("Solanum lycopersicum", "(organism_id:4081) AND ubox"),
        ("Glycine max", '(organism_name:"Glycine max") AND ubox'),
        ("Hordeum vulgare", '(organism_name:"Hordeum vulgare") AND ubox'),
        ("Brassica napus", '(organism_name:"Brassica napus") AND ubox'),
        ("Medicago truncatula", '(organism_name:"Medicago truncatula") AND ubox'),
        ("Sorghum bicolor", '(organism_name:"Sorghum bicolor") AND ubox'),
        ("Setaria italica", '(organism_name:"Setaria italica") AND ubox'),
        ("Vitis vinifera", '(organism_name:"Vitis vinifera") AND ubox'),
        ("Populus trichocarpa", '(organism_name:"Populus trichocarpa") AND ubox'),
        ("Nicotiana tabacum", '(organism_name:"Nicotiana tabacum") AND ubox'),
        ("Capsicum annuum", '(organism_name:"Capsicum annuum") AND ubox'),
    ]
    all_rows: list[dict] = []
    for species_name, query in species_queries:
        all_rows.extend(parse_tsv(fetch_tsv(query), species_name))

    merged: dict[str, dict] = {}
    for row in all_rows:
        key = row["gene_id"]
        if key not in merged:
            merged[key] = row

    headers = [
        "gene_id",
        "gene_name",
        "species",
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
    with OUT_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        for row in merged.values():
            writer.writerow(row)
    print(f"Wrote {len(merged)} rows to {OUT_PATH}")


if __name__ == "__main__":
    main()

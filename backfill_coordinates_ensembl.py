import json
import sqlite3
import time
import urllib.parse
import urllib.request


DB_PATH = "ubox.db"
ENSEMBL_REST = "https://rest.ensembl.org"

SPECIES_MAP = {
    "Arabidopsis thaliana": "arabidopsis_thaliana",
    "Oryza sativa": "oryza_sativa",
}


def rest_get_json(url: str) -> dict | None:
    req = urllib.request.Request(
        url,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "ubox-db-backfill/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None


def lookup_symbol(species_api: str, symbol: str) -> dict | None:
    encoded = urllib.parse.quote(symbol)
    url = f"{ENSEMBL_REST}/lookup/symbol/{species_api}/{encoded}?expand=0"
    data = rest_get_json(url)
    if not data or "error" in data:
        return None
    return data


def normalize_strand(v: int | None) -> str | None:
    if v == 1:
        return "+"
    if v == -1:
        return "-"
    return None


def main() -> None:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    try:
        rows = cur.execute(
            """
            SELECT id, gene_id, gene_name, species
            FROM ubox_genes
            WHERE species IN ('Arabidopsis thaliana', 'Oryza sativa')
              AND (chromosome IS NULL OR chromosome = '')
            ORDER BY species, id
            """
        ).fetchall()
        updated = 0
        failed = 0
        for r in rows:
            species_api = SPECIES_MAP.get(r["species"])
            if not species_api:
                failed += 1
                continue

            candidates = []
            gene_id = (r["gene_id"] or "").strip()
            gene_name = (r["gene_name"] or "").strip()
            if gene_id:
                candidates.append(gene_id)
            if gene_name and gene_name not in candidates:
                candidates.append(gene_name)

            hit = None
            for symbol in candidates:
                hit = lookup_symbol(species_api, symbol)
                if hit:
                    break
                time.sleep(0.06)

            if not hit:
                failed += 1
                continue

            chromosome = str(hit.get("seq_region_name") or "").strip() or None
            start_pos = hit.get("start")
            end_pos = hit.get("end")
            strand = normalize_strand(hit.get("strand"))
            if not chromosome or not start_pos or not end_pos:
                failed += 1
                continue

            cur.execute(
                """
                UPDATE ubox_genes
                SET chromosome = ?, start_pos = ?, end_pos = ?, strand = ?
                WHERE id = ?
                """,
                (chromosome, int(start_pos), int(end_pos), strand, r["id"]),
            )
            updated += 1
            if updated % 20 == 0:
                print(f"progress updated={updated}")
            time.sleep(0.06)

        conn.commit()
        print(f"candidate_rows={len(rows)}")
        print(f"updated={updated}")
        print(f"failed={failed}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()

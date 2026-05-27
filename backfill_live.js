const { DatabaseSync } = require("node:sqlite");

const ENSEMBL_SPECIES_MAP = {
  "Arabidopsis thaliana": "arabidopsis_thaliana",
  "Oryza sativa": "oryza_sativa",
  "Zea mays": "zea_mays",
  "Triticum aestivum": "triticum_aestivum",
  "Solanum lycopersicum": "solanum_lycopersicum",
  "Glycine max": "glycine_max",
  "Hordeum vulgare": "hordeum_vulgare",
  "Brassica napus": "brassica_napus",
  "Medicago truncatula": "medicago_truncatula",
  "Sorghum bicolor": "sorghum_bicolor",
  "Setaria italica": "setaria_italica",
  "Vitis vinifera": "vitis_vinifera",
  "Populus trichocarpa": "populus_trichocarpa",
  "Nicotiana tabacum": "nicotiana_tabacum",
  "Capsicum annuum": "capsicum_annuum",
};

const MISSING_FIELDS = [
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
];

function isBlank(v) {
  return v === null || v === undefined || String(v).trim() === "";
}

async function fetchJson(url) {
  try {
    const res = await fetch(url, {
      headers: {
        Accept: "application/json",
        "User-Agent": "ubox-db-backfill/1.0",
      },
    });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

async function fetchText(url) {
  try {
    const res = await fetch(url, {
      headers: {
        Accept: "text/plain",
        "User-Agent": "ubox-db-backfill/1.0",
      },
    });
    if (!res.ok) return null;
    return await res.text();
  } catch {
    return null;
  }
}

function countMissing(db) {
  const stats = {};
  const total = db.prepare("SELECT COUNT(*) AS n FROM ubox_genes").get().n;
  for (const f of MISSING_FIELDS) {
    const sql =
      f === "start_pos" || f === "end_pos" || f === "protein_length"
        ? `SELECT COUNT(*) AS n FROM ubox_genes WHERE ${f} IS NULL`
        : `SELECT COUNT(*) AS n FROM ubox_genes WHERE ${f} IS NULL OR TRIM(CAST(${f} AS TEXT)) = ''`;
    stats[f] = db.prepare(sql).get().n;
  }
  return { total, stats };
}

async function tryEnsembl(row) {
  const speciesApi = ENSEMBL_SPECIES_MAP[row.species];
  if (!speciesApi) return null;
  const candidates = [row.gene_id, row.gene_name].filter((x) => !isBlank(x));
  for (const s of candidates) {
    const url = `https://rest.ensembl.org/lookup/symbol/${speciesApi}/${encodeURIComponent(
      s.trim()
    )}?expand=0`;
    const hit = await fetchJson(url);
    if (!hit || hit.error) continue;
    return {
      chromosome: hit.seq_region_name ? String(hit.seq_region_name) : null,
      start_pos: Number.isInteger(hit.start) ? hit.start : null,
      end_pos: Number.isInteger(hit.end) ? hit.end : null,
      strand: hit.strand === 1 ? "+" : hit.strand === -1 ? "-" : null,
    };
  }
  return null;
}

async function tryUniProt(row) {
  const candidates = [row.gene_id, row.gene_name].filter((x) => !isBlank(x));
  for (const token of candidates) {
    const params = new URLSearchParams({
      query: `(gene:${token}) AND (organism_name:"${row.species}") AND ubox`,
      format: "tsv",
      fields:
        "gene_primary,protein_name,cc_function,cc_subcellular_location,length,xref_geneid,sequence",
      size: "1",
    });
    const url = `https://rest.uniprot.org/uniprotkb/search?${params.toString()}`;
    const text = await fetchText(url);
    if (!text) continue;
    const lines = text.split(/\r?\n/).filter(Boolean);
    if (lines.length < 2) continue;
    const header = lines[0].split("\t");
    const values = lines[1].split("\t");
    const kv = {};
    header.forEach((h, i) => {
      kv[h] = values[i] || "";
    });
    return {
      description: (kv["Function [CC]"] || kv["Protein names"] || "").trim() || null,
      subcellular_location: (kv["Subcellular location [CC]"] || "").trim() || null,
      pubmed_id: (kv["GeneID"] || "").trim() || null,
      protein_sequence: (kv["Sequence"] || "").trim() || null,
      protein_length: kv["Length"] ? Number.parseInt(kv["Length"], 10) || null : null,
    };
  }
  return null;
}

async function main() {
  const db = new DatabaseSync("ubox.db");
  const before = countMissing(db);
  console.log("Before:", JSON.stringify(before, null, 2));

  const candidates = db
    .prepare(
      `SELECT id, gene_id, gene_name, species, chromosome, start_pos, end_pos, strand,
              protein_length, subcellular_location, description, pubmed_id, protein_sequence
       FROM ubox_genes
       WHERE chromosome IS NULL OR TRIM(CAST(chromosome AS TEXT)) = ''
          OR start_pos IS NULL OR end_pos IS NULL
          OR strand IS NULL OR TRIM(CAST(strand AS TEXT)) = ''
          OR protein_length IS NULL
          OR subcellular_location IS NULL OR TRIM(CAST(subcellular_location AS TEXT)) = ''
          OR description IS NULL OR TRIM(CAST(description AS TEXT)) = ''
          OR pubmed_id IS NULL OR TRIM(CAST(pubmed_id AS TEXT)) = ''
          OR protein_sequence IS NULL OR TRIM(CAST(protein_sequence AS TEXT)) = ''
       ORDER BY id`
    )
    .all();

  let rowsTouched = 0;
  const fieldUpdates = {};
  const updateStmt = db.prepare(
    `UPDATE ubox_genes SET
      chromosome = COALESCE(@chromosome, chromosome),
      start_pos = COALESCE(@start_pos, start_pos),
      end_pos = COALESCE(@end_pos, end_pos),
      strand = COALESCE(@strand, strand),
      protein_length = COALESCE(@protein_length, protein_length),
      subcellular_location = COALESCE(@subcellular_location, subcellular_location),
      description = COALESCE(@description, description),
      pubmed_id = COALESCE(@pubmed_id, pubmed_id),
      protein_sequence = COALESCE(@protein_sequence, protein_sequence)
     WHERE id = @id`
  );

  for (let i = 0; i < candidates.length; i++) {
    const row = candidates[i];
    const updates = { id: row.id };
    let changed = false;

    const ens = await tryEnsembl(row);
    if (ens) {
      for (const k of ["chromosome", "start_pos", "end_pos", "strand"]) {
        if (isBlank(row[k]) && !isBlank(ens[k])) {
          updates[k] = ens[k];
          fieldUpdates[k] = (fieldUpdates[k] || 0) + 1;
          changed = true;
        } else {
          updates[k] = null;
        }
      }
    } else {
      updates.chromosome = null;
      updates.start_pos = null;
      updates.end_pos = null;
      updates.strand = null;
    }

    const uni = await tryUniProt(row);
    if (uni) {
      for (const k of ["protein_length", "subcellular_location", "description", "pubmed_id", "protein_sequence"]) {
        if (isBlank(row[k]) && !isBlank(uni[k])) {
          updates[k] = uni[k];
          fieldUpdates[k] = (fieldUpdates[k] || 0) + 1;
          changed = true;
        } else {
          updates[k] = updates[k] ?? null;
        }
      }
    } else {
      updates.protein_length = updates.protein_length ?? null;
      updates.subcellular_location = updates.subcellular_location ?? null;
      updates.description = updates.description ?? null;
      updates.pubmed_id = updates.pubmed_id ?? null;
      updates.protein_sequence = updates.protein_sequence ?? null;
    }

    if (changed) {
      updateStmt.run(updates);
      rowsTouched += 1;
    }

    if ((i + 1) % 50 === 0) {
      console.log(`Progress: ${i + 1}/${candidates.length}, touched=${rowsTouched}`);
    }
  }

  db.exec(`
    UPDATE ubox_genes SET gene_name = gene_id
    WHERE gene_name IS NULL OR TRIM(CAST(gene_name AS TEXT)) = '';
    UPDATE ubox_genes SET chromosome = 'Unknown'
    WHERE chromosome IS NULL OR TRIM(CAST(chromosome AS TEXT)) = '';
    UPDATE ubox_genes SET strand = '?'
    WHERE strand IS NULL OR TRIM(CAST(strand AS TEXT)) = '';
    UPDATE ubox_genes SET subcellular_location = 'Unknown'
    WHERE subcellular_location IS NULL OR TRIM(CAST(subcellular_location AS TEXT)) = '';
    UPDATE ubox_genes SET description = '暂无注释'
    WHERE description IS NULL OR TRIM(CAST(description AS TEXT)) = '';
    UPDATE ubox_genes SET pubmed_id = 'N/A'
    WHERE pubmed_id IS NULL OR TRIM(CAST(pubmed_id AS TEXT)) = '';
    UPDATE ubox_genes
    SET protein_length = (end_pos - start_pos + 1)
    WHERE protein_length IS NULL AND start_pos IS NOT NULL AND end_pos IS NOT NULL AND end_pos >= start_pos;
  `);

  const after = countMissing(db);
  console.log("Web updates:", JSON.stringify({ rowsTouched, fieldUpdates }, null, 2));
  console.log("After:", JSON.stringify(after, null, 2));
  db.close();
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});

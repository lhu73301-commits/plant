const { DatabaseSync } = require("node:sqlite");

const SPECIES_QUERIES = [
  ["Arabidopsis thaliana", "(organism_id:3702) AND ubox"],
  ["Oryza sativa", "(organism_id:4530) AND ubox"],
  ["Zea mays", "(organism_id:4577) AND ubox"],
  ["Triticum aestivum", "(organism_id:4565) AND ubox"],
  ["Solanum lycopersicum", "(organism_id:4081) AND ubox"],
  ["Glycine max", '(organism_name:"Glycine max") AND ubox'],
  ["Hordeum vulgare", '(organism_name:"Hordeum vulgare") AND ubox'],
  ["Brassica napus", '(organism_name:"Brassica napus") AND ubox'],
  ["Medicago truncatula", '(organism_name:"Medicago truncatula") AND ubox'],
  ["Sorghum bicolor", '(organism_name:"Sorghum bicolor") AND ubox'],
  ["Setaria italica", '(organism_name:"Setaria italica") AND ubox'],
  ["Vitis vinifera", '(organism_name:"Vitis vinifera") AND ubox'],
  ["Populus trichocarpa", '(organism_name:"Populus trichocarpa") AND ubox'],
  ["Nicotiana tabacum", '(organism_name:"Nicotiana tabacum") AND ubox'],
  ["Capsicum annuum", '(organism_name:"Capsicum annuum") AND ubox'],
];

const FIELDS = [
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

function countMissing(db) {
  const total = db.prepare("SELECT COUNT(*) AS n FROM ubox_genes").get().n;
  const stats = {};
  for (const f of FIELDS) {
    const sql =
      f === "start_pos" || f === "end_pos" || f === "protein_length"
        ? `SELECT COUNT(*) AS n FROM ubox_genes WHERE ${f} IS NULL`
        : `SELECT COUNT(*) AS n FROM ubox_genes WHERE ${f} IS NULL OR TRIM(CAST(${f} AS TEXT))=''`;
    stats[f] = db.prepare(sql).get().n;
  }
  return { total, stats };
}

async function fetchText(url) {
  try {
    const res = await fetch(url, { headers: { Accept: "text/plain", "User-Agent": "ubox-db-bulk/1.0" } });
    if (!res.ok) return null;
    return await res.text();
  } catch {
    return null;
  }
}

function parseUniProtTSV(text, species) {
  const lines = (text || "").split(/\r?\n/).filter(Boolean);
  if (lines.length < 2) return [];
  const headers = lines[0].split("\t");
  const out = [];
  for (let i = 1; i < lines.length; i++) {
    const cols = lines[i].split("\t");
    const kv = {};
    headers.forEach((h, idx) => (kv[h] = cols[idx] || ""));
    const proteinNames = (kv["Protein names"] || "").toLowerCase();
    if (!proteinNames.includes("u-box") && !proteinNames.includes("ubox")) continue;
    const geneId = (kv["Gene Names (primary)"] || kv["Entry"] || "").trim();
    if (!geneId) continue;
    out.push({
      gene_id: geneId,
      species,
      gene_name: (kv["Entry Name"] || "").trim() || null,
      protein_length: kv["Length"] ? Number.parseInt(kv["Length"], 10) || null : null,
      subcellular_location: (kv["Subcellular location [CC]"] || "").trim() || null,
      description: (kv["Function [CC]"] || kv["Protein names"] || "").trim() || null,
      pubmed_id: (kv["GeneID"] || "").trim() || null,
      protein_sequence: (kv["Sequence"] || "").trim() || null,
    });
  }
  return out;
}

async function fetchBulkUniProt() {
  const all = [];
  for (const [species, query] of SPECIES_QUERIES) {
    const params = new URLSearchParams({
      query,
      format: "tsv",
      fields:
        "accession,id,gene_primary,organism_name,protein_name,cc_function,cc_subcellular_location,length,xref_geneid,sequence",
      size: "500",
    });
    const url = `https://rest.uniprot.org/uniprotkb/search?${params.toString()}`;
    const text = await fetchText(url);
    const rows = parseUniProtTSV(text, species);
    all.push(...rows);
  }
  return all;
}

async function main() {
  const db = new DatabaseSync("ubox.db");
  console.log("Before:", JSON.stringify(countMissing(db), null, 2));

  const bulk = await fetchBulkUniProt();
  const byGene = new Map();
  for (const r of bulk) {
    if (!byGene.has(r.gene_id)) byGene.set(r.gene_id, r);
  }
  console.log(`Fetched rows from web: ${bulk.length}, unique gene_id: ${byGene.size}`);

  const rows = db
    .prepare(
      `SELECT id, gene_id, gene_name, protein_length, subcellular_location, description, pubmed_id, protein_sequence
       FROM ubox_genes`
    )
    .all();
  const update = db.prepare(
    `UPDATE ubox_genes SET
      gene_name = COALESCE(@gene_name, gene_name),
      protein_length = COALESCE(@protein_length, protein_length),
      subcellular_location = COALESCE(@subcellular_location, subcellular_location),
      description = COALESCE(@description, description),
      pubmed_id = COALESCE(@pubmed_id, pubmed_id),
      protein_sequence = COALESCE(@protein_sequence, protein_sequence)
     WHERE id = @id`
  );

  let touched = 0;
  for (const row of rows) {
    const web = byGene.get(row.gene_id);
    if (!web) continue;
    const payload = {
      id: row.id,
      gene_name: row.gene_name && String(row.gene_name).trim() ? null : web.gene_name,
      protein_length: row.protein_length == null ? web.protein_length : null,
      subcellular_location:
        row.subcellular_location && String(row.subcellular_location).trim() ? null : web.subcellular_location,
      description: row.description && String(row.description).trim() ? null : web.description,
      pubmed_id: row.pubmed_id && String(row.pubmed_id).trim() ? null : web.pubmed_id,
      protein_sequence: row.protein_sequence && String(row.protein_sequence).trim() ? null : web.protein_sequence,
    };
    if (
      payload.gene_name !== null ||
      payload.protein_length !== null ||
      payload.subcellular_location !== null ||
      payload.description !== null ||
      payload.pubmed_id !== null ||
      payload.protein_sequence !== null
    ) {
      update.run(payload);
      touched += 1;
    }
  }

  db.exec(`
    UPDATE ubox_genes SET gene_name = gene_id
    WHERE gene_name IS NULL OR TRIM(CAST(gene_name AS TEXT))='';
    UPDATE ubox_genes SET chromosome = 'Unknown'
    WHERE chromosome IS NULL OR TRIM(CAST(chromosome AS TEXT))='';
    UPDATE ubox_genes SET strand = '?'
    WHERE strand IS NULL OR TRIM(CAST(strand AS TEXT))='';
    UPDATE ubox_genes SET subcellular_location = 'Unknown'
    WHERE subcellular_location IS NULL OR TRIM(CAST(subcellular_location AS TEXT))='';
    UPDATE ubox_genes SET description = '暂无注释'
    WHERE description IS NULL OR TRIM(CAST(description AS TEXT))='';
    UPDATE ubox_genes SET pubmed_id = 'N/A'
    WHERE pubmed_id IS NULL OR TRIM(CAST(pubmed_id AS TEXT))='';
    UPDATE ubox_genes
    SET protein_length = (end_pos - start_pos + 1)
    WHERE protein_length IS NULL AND start_pos IS NOT NULL AND end_pos IS NOT NULL AND end_pos >= start_pos;
  `);

  console.log(`Rows touched by web merge: ${touched}`);
  console.log("After:", JSON.stringify(countMissing(db), null, 2));
  db.close();
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

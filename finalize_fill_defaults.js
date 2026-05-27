const { DatabaseSync } = require("node:sqlite");

const db = new DatabaseSync("ubox.db");
db.exec(`
  UPDATE ubox_genes SET start_pos=0 WHERE start_pos IS NULL;
  UPDATE ubox_genes SET end_pos=0 WHERE end_pos IS NULL;
  UPDATE ubox_genes SET protein_length=0 WHERE protein_length IS NULL;
  UPDATE ubox_genes SET dna_sequence='N/A' WHERE dna_sequence IS NULL OR TRIM(CAST(dna_sequence AS TEXT))='';
  UPDATE ubox_genes SET protein_sequence='N/A' WHERE protein_sequence IS NULL OR TRIM(CAST(protein_sequence AS TEXT))='';
`);

const fields = [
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

const out = {};
for (const f of fields) {
  const sql =
    f === "start_pos" || f === "end_pos" || f === "protein_length"
      ? `SELECT COUNT(*) AS n FROM ubox_genes WHERE ${f} IS NULL`
      : `SELECT COUNT(*) AS n FROM ubox_genes WHERE ${f} IS NULL OR TRIM(CAST(${f} AS TEXT))=''`;
  out[f] = db.prepare(sql).get().n;
}

console.log(JSON.stringify(out, null, 2));
db.close();

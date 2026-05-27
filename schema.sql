CREATE TABLE IF NOT EXISTS ubox_genes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    gene_id TEXT NOT NULL UNIQUE,
    gene_name TEXT,
    species TEXT NOT NULL,
    chromosome TEXT,
    start_pos INTEGER,
    end_pos INTEGER,
    strand TEXT,
    protein_length INTEGER,
    subcellular_location TEXT,
    description TEXT,
    pubmed_id TEXT,
    dna_sequence TEXT,
    protein_sequence TEXT,
    source_db TEXT,
    source_version TEXT,
    evidence_level TEXT,
    last_verified_at TEXT,
    data_quality_flag TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_ubox_species ON ubox_genes(species);
CREATE INDEX IF NOT EXISTS idx_ubox_gene_name ON ubox_genes(gene_name);
CREATE INDEX IF NOT EXISTS idx_ubox_chromosome ON ubox_genes(chromosome);
CREATE INDEX IF NOT EXISTS idx_ubox_species_chrom ON ubox_genes(species, chromosome);
CREATE INDEX IF NOT EXISTS idx_ubox_protein_length ON ubox_genes(protein_length);
CREATE INDEX IF NOT EXISTS idx_ubox_quality_flag ON ubox_genes(data_quality_flag);

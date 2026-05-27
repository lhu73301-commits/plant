# 植物 U-box 基因数据库 E-R 图

下图与当前仓库中 **`app.py`（`ensure_optional_columns`）** 及 **`literature_sync.ensure_literature_schema`** 所建表结构一致。

**与纯概念模型的差异（便于写论文时对照）：**

- `user_gene_favorites` 使用 **`username` + `gene_pk`** 关联用户与基因，未使用 `user_id` 外键。
- `audit_logs`、`analysis_jobs` 使用 **`actor` / `created_by` 文本** 记录操作者用户名，与 `users.username` 为逻辑关联（SQLite 未声明外键约束）。
- 文献主表在库中名为 **`literature_articles`**；基因与文献的「多对多」**未落地为独立关联表**，由 `knowledge_graph` 等模块根据文献标题/摘要与基因符号的匹配在查询时推断（图中用虚线语义说明，Mermaid 中仍以关系线表示）。

```mermaid
erDiagram
    users {
        int id PK
        string username UK
        string password_hash
        string role
        string created_at
    }

    ubox_genes {
        int id PK
        string gene_id UK
        string gene_name
        string species
        string chromosome
        int start_pos
        int end_pos
        string strand
        int protein_length
        string subcellular_location
        text description
        string pubmed_id
        text dna_sequence
        text protein_sequence
        string source_db
        string source_version
        string evidence_level
        string last_verified_at
        string data_quality_flag
        string created_at
    }

    user_gene_favorites {
        int id PK
        string username
        int gene_pk
        string created_at
    }

    audit_logs {
        int id PK
        string action
        string entity_type
        string entity_id
        text details
        string actor
        string created_at
    }

    analysis_jobs {
        int id PK
        string tool
        string input_type
        string input_value
        text params_json
        string status
        text result_text
        text error_text
        string created_by
        string created_at
        string started_at
        string finished_at
    }

    literature_articles {
        int id PK
        string external_id UK
        string source
        string pmid
        string doi
        string title
        text abstract_text
        string journal
        string pub_year
        string pub_date
        string url
        string fetched_at
        text pdf_extracted_text
    }

    users ||--o{ user_gene_favorites : "username"
    ubox_genes ||--o{ user_gene_favorites : "gene_pk"

    users ||--o{ audit_logs : "actor=username"

    users ||--o{ analysis_jobs : "created_by=username"

    ubox_genes }o--o{ literature_articles : "提及关系(查询时推断,无物理中间表)"
```

在支持 Mermaid 的编辑器（如 VS Code + 插件、GitHub/GitLab）中打开本文件即可预览；也可将 ```mermaid … ``` 段落复制到 [Mermaid Live Editor](https://mermaid.live) 导出 PNG/SVG。

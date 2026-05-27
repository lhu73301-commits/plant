"""
本地知识图谱：仅从 SQLite 中的 ubox_genes、literature_articles 构建，无需实时联网。

实体：物种、染色体（可选）、基因、文献
关系：基因→物种；基因→染色体→物种；基因→文献（标题/摘要中出现基因符号则连边）

可通过环境变量调整默认上限：
  UBOX_KG_MAX_GENES / UBOX_KG_MAX_LITERATURE
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Any


def _int_env(name: str, default: int) -> int:
    try:
        return max(10, min(50000, int(os.environ.get(name, str(default)))))
    except ValueError:
        return default


def _tid(kind: str, key: str) -> str:
    return f"{kind}:{key}"


def _strip_missing(val: object) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in {"", "unknown", "n/a", "?", "暂无", "none"}:
        return None
    return s


def _gene_symbols(gene_id: str, gene_name: str | None) -> list[str]:
    out: list[str] = []
    gid = (gene_id or "").strip()
    if len(gid) >= 3:
        out.append(gid)
    if gene_name:
        for part in re.split(r"[/;,|]", gene_name):
            p = part.strip()
            if len(p) >= 3:
                out.append(p)
    seen: set[str] = set()
    uniq: list[str] = []
    for s in out:
        low = s.lower()
        if low in seen:
            continue
        seen.add(low)
        uniq.append(s)
    return uniq


def _compile_symbol_patterns(symbols: list[str]) -> list[re.Pattern[str]]:
    pats: list[re.Pattern[str]] = []
    for sym in symbols:
        if len(sym) < 3:
            continue
        esc = re.escape(sym)
        pats.append(re.compile(r"(?<![A-Za-z0-9])" + esc + r"(?![A-Za-z0-9])", re.I))
    return pats


def build_knowledge_graph(
    conn: sqlite3.Connection,
    *,
    species_filter: str | None = None,
    max_genes: int | None = None,
    max_literature: int | None = None,
    include_literature: bool = True,
) -> dict[str, Any]:
    max_genes = max_genes if max_genes is not None else _int_env("UBOX_KG_MAX_GENES", 1200)
    max_literature = max_literature if max_literature is not None else _int_env("UBOX_KG_MAX_LITERATURE", 400)

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    def add_node(nid: str, label: str, group: str, title: str = "") -> None:
        if nid in nodes:
            return
        nodes[nid] = {
            "id": nid,
            "label": (label or nid)[:80],
            "group": group,
            "title": (title or label)[:500],
        }

    def add_edge(frm: str, to: str, label: str, arrows: str = "to") -> None:
        edges.append({"from": frm, "to": to, "label": label, "arrows": arrows})

    sql = """
        SELECT id, gene_id, gene_name, species, chromosome, description
        FROM ubox_genes
        WHERE 1=1
    """
    params: list[object] = []
    if species_filter:
        sql += " AND species = ?"
        params.append(species_filter)
    sql += f" ORDER BY id ASC LIMIT {max_genes}"

    gene_rows = conn.execute(sql, params).fetchall()
    species_nodes: set[str] = set()

    for r in gene_rows:
        species = (r["species"] or "").strip()
        if not species:
            continue
        sid = _tid("species", species)
        add_node(sid, species, "species", species)
        species_nodes.add(sid)

        gid = _tid("gene", r["gene_id"])
        desc = _strip_missing(r["description"])
        glabel = (r["gene_name"] or "").strip() or r["gene_id"]
        add_node(gid, glabel[:60], "gene", desc or glabel)

        chrom = _strip_missing(r["chromosome"])
        if chrom:
            cid = _tid("chr", f"{species}|{chrom}")
            add_node(cid, chrom, "chromosome", species)
            add_edge(gid, cid, "定位于")
            add_edge(cid, sid, "属于")
        else:
            add_edge(gid, sid, "属于")

    lit_rows: list[sqlite3.Row] = []
    if include_literature and gene_rows:
        try:
            lit_rows = conn.execute(
                """
                SELECT external_id, title, abstract_text, pmid, source
                FROM literature_articles
                ORDER BY fetched_at DESC
                LIMIT ?
                """,
                (max_literature,),
            ).fetchall()
        except sqlite3.OperationalError:
            lit_rows = []

        gene_patterns: list[tuple[str, list[re.Pattern[str]]]] = []
        for r in gene_rows:
            syms = _gene_symbols(r["gene_id"], r["gene_name"])
            pats = _compile_symbol_patterns(syms)
            if pats:
                gene_patterns.append((_tid("gene", r["gene_id"]), pats))

        seen_pairs: set[tuple[str, str]] = set()
        for lit in lit_rows:
            lid = _tid("lit", lit["external_id"])
            title = (lit["title"] or "")[:300]
            add_node(lid, title[:72] + ("…" if len(title) > 72 else ""), "literature", title)
            blob = " ".join(filter(None, [lit["title"], lit["abstract_text"]]))
            if not blob.strip():
                continue
            for gid, pats in gene_patterns:
                if any(p.search(blob) for p in pats):
                    key = (gid, lid)
                    if key in seen_pairs:
                        continue
                    seen_pairs.add(key)
                    add_edge(gid, lid, "文献提及")

    lit_nodes = sum(1 for n in nodes.values() if n.get("group") == "literature")
    return {
        "nodes": list(nodes.values()),
        "edges": edges,
        "stats": {
            "genes": len(gene_rows),
            "species": len(species_nodes),
            "literature_scanned": len(lit_rows),
            "literature_nodes": lit_nodes,
            "total_nodes": len(nodes),
            "total_edges": len(edges),
            "species_filter": species_filter or "",
        },
    }


def graph_to_json_payload(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False)

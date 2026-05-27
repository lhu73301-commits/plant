"""
科研 Agent：支持（1）固定编排流水线；（2）Dynamic Agent（Planner + Executor + 证据门控 ReAct 补充检索）。
工具注册见 research_agent_tools.py；动态编排见 research_dynamic_agent.py。
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from typing import Any

from cross_species_compare import subfamily_key
from research_agent_charts import go_enrichment_bubble_svg, literature_year_bar_svg


_SPECIES_ALIASES: tuple[tuple[str, str], ...] = (
    ("oryza sativa", "Oryza sativa"),
    ("rice", "Oryza sativa"),
    ("水稻", "Oryza sativa"),
    ("arabidopsis thaliana", "Arabidopsis thaliana"),
    ("arabidopsis", "Arabidopsis thaliana"),
    ("拟南芥", "Arabidopsis thaliana"),
    ("zea mays", "Zea mays"),
    ("maize", "Zea mays"),
    ("玉米", "Zea mays"),
    ("triticum aestivum", "Triticum aestivum"),
    ("wheat", "Triticum aestivum"),
    ("小麦", "Triticum aestivum"),
    ("glycine max", "Glycine max"),
    ("soybean", "Glycine max"),
    ("大豆", "Glycine max"),
    ("solanum lycopersicum", "Solanum lycopersicum"),
    ("tomato", "Solanum lycopersicum"),
    ("番茄", "Solanum lycopersicum"),
)


def infer_research_intent(user_query: str) -> dict[str, Any]:
    q = (user_query or "").strip()
    low = q.lower()
    species: str | None = None
    for needle, sp in _SPECIES_ALIASES:
        if needle in low or needle in q:
            species = sp
            break
    stress_tokens: list[str] = []
    for w in ("drought", "salt", "salinity", "aba", "immune", "immunity", "stress", "osmotic", "脱水", "干旱", "盐碱", "胁迫"):
        if w.lower() in low or w in q:
            if w not in stress_tokens:
                stress_tokens.append(w)
    wants_pub = bool(re.search(r"\bPUB\d*\b", q, re.I) or "pub gene" in low or "pub 基因" in q or "U-box" in q or "ubox" in low)
    return {
        "raw_query": q,
        "species_db": species,
        "stress_tokens": stress_tokens,
        "wants_pub_family": wants_pub,
    }


def _year_histogram(cite_list: list[dict]) -> list[tuple[str, int]]:
    ys: list[str] = []
    for c in cite_list or []:
        y = str(c.get("year") or "").strip()
        if re.match(r"^\d{4}$", y):
            ys.append(y)
    cnt = Counter(ys)
    return sorted(cnt.items(), key=lambda x: x[0])


def search_ubox_genes(conn: sqlite3.Connection, intent: dict[str, Any], *, limit: int = 48) -> list[dict[str, Any]]:
    """自然语言 → SQL：物种 + PUB/胁迫关键词组合检索。"""
    species = intent.get("species_db")
    tokens: list[str] = []
    if intent.get("wants_pub_family"):
        tokens.extend(["PUB", "U-box", "ubiquitin"])
    for s in intent.get("stress_tokens") or []:
        if len(s) >= 3:
            tokens.append(s)
    if not tokens:
        tokens = ["U-box", "ubiquitin"]

    where_parts: list[str] = ["1=1"]
    params: list[object] = []
    if species:
        where_parts.append("species = ?")
        params.append(species)

    ors: list[str] = []
    for t in tokens[:8]:
        tok = f"%{t}%"
        ors.append("(gene_id LIKE ? OR gene_name LIKE ? OR IFNULL(description,'') LIKE ?)")
        params.extend([tok, tok, tok])
    if ors:
        where_parts.append("(" + " OR ".join(ors) + ")")

    sql = f"""
        SELECT id, gene_id, gene_name, species, chromosome, start_pos, protein_length,
               IFNULL(description,'') AS description
        FROM ubox_genes
        WHERE {' AND '.join(where_parts)}
        ORDER BY protein_length DESC, gene_id ASC
        LIMIT ?
    """
    params.append(limit)
    try:
        rows = conn.execute(sql, tuple(params)).fetchall()
    except sqlite3.Error:
        return []
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "id": int(r["id"]),
                "gene_id": r["gene_id"],
                "gene_name": r["gene_name"] or "",
                "species": r["species"] or "",
                "chromosome": r["chromosome"] or "",
                "start_pos": r["start_pos"],
                "protein_length": r["protein_length"],
                "description": (r["description"] or "")[:400],
                "subfamily": subfamily_key(r["gene_name"], r["gene_id"]),
            }
        )
    return out


def build_ortholog_groups(gene_rows: list[dict[str, Any]], *, max_groups: int = 10) -> list[dict[str, Any]]:
    """同亚家族跨物种分组（启发式，非 OrthoMCL）。"""
    by_sf: dict[str, list[dict[str, Any]]] = {}
    for g in gene_rows:
        sf = g.get("subfamily") or "UNKN"
        by_sf.setdefault(sf, []).append(
            {
                "gene_id": g["gene_id"],
                "gene_name": g.get("gene_name") or "",
                "species": g.get("species") or "",
            }
        )
    out: list[dict[str, Any]] = []
    for sf, members in by_sf.items():
        sp_set = {m["species"] for m in members if m.get("species")}
        if len(sp_set) >= 2:
            out.append({"subfamily": sf, "members": members[:10], "species_count": len(sp_set)})
    out.sort(key=lambda x: (-x["species_count"], -len(x["members"])))
    return out[:max_groups]


def _nl_db_trace(intent: dict[str, Any], gene_rows: list[dict], sql_note: str) -> str:
    lines = [
        "【自然语言 → 数据库操作（可追溯）】",
        f"- 解析物种偏好：{intent.get('species_db') or '未限定（全库）'}",
        f"- 胁迫/主题词：{', '.join(intent.get('stress_tokens') or ['（无）'])}",
        f"- PUB/U-box 相关意图：{'是' if intent.get('wants_pub_family') else '否'}",
        f"- ubox_genes 命中：{len(gene_rows)} 条（上限 48）",
        f"- SQL 策略：{sql_note}",
    ]
    return "\n".join(lines)


def _experimental_suggestions(intent: dict[str, Any], gene_ids: list[str]) -> str:
    g0 = gene_ids[0] if gene_ids else "目标基因"
    stress = ", ".join(intent.get("stress_tokens") or ["非生物胁迫"])
    return (
        f"以下仅为**通用实验设计提示**（非文献结论），便于后续验证「{g0}」在「{stress}」背景下的功能：\n"
        "- qRT-PCR：比较处理/对照根、叶中转录本（设计跨内含子引物，设内参 Actin/eIF）。\n"
        "- CRISPR/Cas9 或 T-DNA：获得功能缺失系，注意水稻/拟南芥转化体系差异。\n"
        "- 过表达 / 启动子::GUS：解析时空表达；可结合干旱/ABA 处理时间序列。\n"
        "- 互作验证：Co-IP / LCI / BiFC 针对摘录中提及的候选底物或 E2（若有）。\n"
        "- 表型：发芽期渗透胁迫、盆栽断水复水、离子含量等需与对照遗传背景一致。"
    )


def assemble_research_agent_bundle_from_state(
    conn: sqlite3.Connection,
    user_query: str,
    *,
    intent: dict[str, Any],
    gene_rows: list[dict[str, Any]],
    terms: list[dict[str, Any]],
    enrichment_note: str,
    orth: list[dict[str, Any]],
    lit: dict[str, Any],
    workflow_steps: list[dict[str, Any]],
    lit_hints: str,
    dynamic_trace: dict[str, Any] | None = None,
    knowledge_graph_summary: dict[str, Any] | None = None,
    workspace_brief: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    由固定流水线或 Dynamic Agent 在工具执行完毕后调用，组装与旧版兼容的 bundle。
    """
    from literature_sync import _format_evidence_line

    gene_ids = [str(g["gene_id"]) for g in gene_rows[:40]]
    go_terms = [t for t in terms if "GO" in str(t.get("source", "")).upper() or "GO:" in str(t.get("source", ""))]
    kegg_terms = [t for t in terms if "KEGG" in str(t.get("source", "")).upper()]
    trend_pairs = _year_histogram(lit.get("cite_list") or [])
    svg_go = go_enrichment_bubble_svg(terms)
    svg_yr = literature_year_bar_svg(trend_pairs)
    charts = {"go_bubble_svg": svg_go, "year_bar_svg": svg_yr}

    kg_gene = gene_ids[0] if gene_ids else (lit.get("gene") or "")
    kg_species = intent.get("species_db") or lit.get("kg_species_hint")

    nl_trace = _nl_db_trace(
        intent,
        gene_rows,
        "物种过滤 + (gene_id/gene_name/description) OR 组合，关键词来自意图解析。",
    )
    exp_txt = _experimental_suggestions(intent, gene_ids)

    agent_context: dict[str, Any] = {
        "user_query": user_query.strip(),
        "intent": intent,
        "gene_hits": gene_rows[:24],
        "go_enrichment_demo": go_terms[:12] or terms[:12],
        "kegg_enrichment_demo": kegg_terms[:12],
        "enrichment_note": enrichment_note,
        "ortholog_groups": orth,
        "literature_query_used": lit_hints,
        "pathway_hints": lit.get("pathway_hints") or [],
        "related_genes_from_literature": lit.get("related_genes_derived") or [],
        "sentence_evidence": lit.get("sentence_evidence") or [],
        "year_histogram": trend_pairs,
        "kg_entry": {"species": kg_species, "gene": kg_gene},
        "nl_db_trace": nl_trace,
        "experimental_suggestions_template": exp_txt,
        "confidence_hint": {
            "evidence_level": lit.get("evidence_level"),
            "confidence": lit.get("confidence"),
            "vector_rag_used": lit.get("vector_rag_used"),
        },
    }
    if knowledge_graph_summary:
        agent_context["knowledge_graph_tool_summary"] = knowledge_graph_summary
    if workspace_brief is not None:
        agent_context["workspace_brief"] = workspace_brief
    if dynamic_trace:
        agent_context["dynamic_trace_excerpt"] = {
            "planner_summary": dynamic_trace.get("planner_summary"),
            "evidence_insufficient": dynamic_trace.get("evidence_insufficient"),
            "evidence_notes": dynamic_trace.get("evidence_notes"),
            "react_rounds_used": dynamic_trace.get("react_rounds_used"),
        }

    agent_context_text = json.dumps(agent_context, ensure_ascii=False, indent=2)[:28000]

    parts_ex: list[str] = ["【Agent 摘录整合（非模型生成）】"]
    parts_ex.append(f"- 基因库命中：{len(gene_rows)}；示例：{', '.join(gene_ids[:8]) or '（无）'}")
    parts_ex.append(f"- 演示 GO 条目：{len(go_terms or terms)}；演示 KEGG 条目：{len(kegg_terms)}")
    if orth:
        parts_ex.append(f"- 跨物种亚家族簇：{len(orth)}（启发式）")
    for se in (lit.get("sentence_evidence") or [])[:5]:
        parts_ex.append(f"- [{se.get('cite_idx')}] {se.get('sentence', '')[:220]}")
    extractive = "\n".join(parts_ex)

    synthesis_hints = lit.get("synthesis_hints")
    if synthesis_hints:
        synthesis_hints = (synthesis_hints + "\n") + "Agent 已并联基因库与演示富集；GO/KEGG 数值为演示缩放，须在报告中标注「演示」。"
    else:
        synthesis_hints = "Agent 已并联基因库与演示富集；GO/KEGG 数值为演示缩放，须在报告中标注「演示」。"
    if dynamic_trace and dynamic_trace.get("evidence_insufficient"):
        notes = dynamic_trace.get("evidence_notes") or []
        synthesis_hints += (
            "\n【证据门控】当前检索证据仍偏弱："
            + ("；".join(str(x) for x in notes[:3]) if notes else "见 dynamic_trace。")
            + " 报告须明确不确定性并建议用户补充物种/基因名/文献关键词或扩大检索年份。"
        )

    agent_block: dict[str, Any] = {
        "workflow_steps": workflow_steps,
        "gene_hits": gene_rows,
        "go_terms": go_terms or terms,
        "kegg_terms": kegg_terms,
        "enrichment_note": enrichment_note,
        "ortholog_groups": orth,
        "charts": charts,
        "trend_by_year": trend_pairs,
        "kg_entry": {"species": kg_species, "gene": kg_gene},
        "nl_db_trace": nl_trace,
        "experimental_suggestions": exp_txt,
    }
    if dynamic_trace is not None:
        agent_block["dynamic_trace"] = dynamic_trace

    bundle: dict[str, Any] = {
        "ok": True,
        "qraw": lit["qraw"],
        "gene": lit.get("gene") or (gene_ids[0] if gene_ids else None),
        "genes": lit.get("genes") or gene_ids[:12],
        "keywords": lit.get("keywords") or [],
        "taxa_terms": lit.get("taxa_terms"),
        "cite_list": lit["cite_list"],
        "context_corpus": lit["context_corpus"],
        "extractive": extractive,
        "query_analysis": lit.get("query_analysis"),
        "answer_mode": "agent",
        "confidence": lit.get("confidence"),
        "evidence_level": lit.get("evidence_level"),
        "related_literature": lit.get("related_literature") or [],
        "vector_rag_used": lit.get("vector_rag_used"),
        "kg_species_hint": kg_species,
        "pathway_hints": lit.get("pathway_hints") or [],
        "related_genes_derived": lit.get("related_genes_derived") or [],
        "sentence_evidence": lit.get("sentence_evidence") or [],
        "synthesis_hints": synthesis_hints,
        "agent": agent_block,
        "agent_context_text": agent_context_text,
    }
    bundle["_evidence_line"] = _format_evidence_line(lit)
    return bundle


def prepare_research_agent_bundle(
    conn: sqlite3.Connection,
    user_query: str,
    *,
    year_min: int | None = None,
    year_max: int | None = None,
    topic_filter: str = "",
    memory_retrieval_blob: str | None = None,
) -> dict[str, Any]:
    from literature_sync import prepare_literature_qa_bundle

    steps: list[dict[str, Any]] = []
    intent = infer_research_intent(user_query)
    steps.append(
        {
            "id": "intent",
            "label": "研究目标解析",
            "status": "ok",
            "detail": json.dumps(intent, ensure_ascii=False)[:420],
        }
    )

    gene_rows = search_ubox_genes(conn, intent)
    steps.append(
        {
            "id": "genes",
            "label": "基因库检索（ubox_genes）",
            "status": "ok" if gene_rows else "warn",
            "detail": f"命中 {len(gene_rows)} 条",
        }
    )

    gene_ids = [str(g["gene_id"]) for g in gene_rows[:40]]
    from workbench_backend import enrichment_demo

    if gene_ids:
        terms, en_note = enrichment_demo(gene_ids)
    else:
        terms, en_note = [], "无基因命中，跳过演示富集。"
    steps.append(
        {
            "id": "go_kegg",
            "label": "GO / KEGG 富集（演示引擎）",
            "status": "ok" if terms else "skip",
            "detail": (en_note or "")[:300],
        }
    )

    orth = build_ortholog_groups(gene_rows)
    steps.append(
        {
            "id": "ortholog",
            "label": "同源 / 亚家族提示（启发式）",
            "status": "ok" if orth else "skip",
            "detail": f"{len(orth)} 个跨物种亚家族簇",
        }
    )

    lit_parts = [user_query.strip()]
    lit_parts.extend(gene_ids[:10])
    lit_parts.extend(intent.get("stress_tokens") or [])
    lit_hints = " ".join(x for x in lit_parts if x).strip()
    lit_blob_parts = [(memory_retrieval_blob or "").strip(), f"Agent retrieval expansion: {lit_hints}"]
    lit_blob = "\n\n".join(p for p in lit_blob_parts if p).strip()

    lit = prepare_literature_qa_bundle(
        conn,
        user_query.strip(),
        year_min=year_min,
        year_max=year_max,
        topic_filter=topic_filter,
        answer_mode="qa",
        memory_retrieval_blob=lit_blob or None,
    )
    if not lit.get("ok"):
        steps.append({"id": "literature", "label": "文献 RAG", "status": "error", "detail": lit.get("reason") or "失败"})
        return {**lit, "agent": {"workflow_steps": steps}}

    steps.append(
        {
            "id": "literature",
            "label": "文献检索与向量重排",
            "status": "ok",
            "detail": f"上下文 {len(lit.get('cite_list') or [])} 篇核心摘录",
        }
    )

    trend_pairs = _year_histogram(lit.get("cite_list") or [])
    steps.append(
        {
            "id": "trends",
            "label": "研究趋势（年份分布）",
            "status": "ok" if trend_pairs else "skip",
            "detail": ", ".join(f"{y}:{c}" for y, c in trend_pairs[-8:]),
        }
    )

    bundle = assemble_research_agent_bundle_from_state(
        conn,
        user_query,
        intent=intent,
        gene_rows=gene_rows,
        terms=terms,
        enrichment_note=en_note,
        orth=orth,
        lit=lit,
        workflow_steps=steps,
        lit_hints=lit_hints,
        dynamic_trace=None,
        knowledge_graph_summary=None,
        workspace_brief=None,
    )
    return bundle

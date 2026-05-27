"""
科研 Agent 工具注册表（Tool Registry）与统一执行入口，供 Plan-and-Execute / ReAct 动态编排调用。
各工具返回可 JSON 序列化的 dict，便于写入 Scratchpad 与 Reasoning Trace。
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Callable


ToolFn = Callable[["ToolContext", dict[str, Any], dict[str, Any]], dict[str, Any]]


@dataclass
class ToolContext:
    """单次 Agent 运行期共享上下文（conn + 检索参数 + 可选会话记忆）。"""

    conn: sqlite3.Connection
    user_query: str
    year_min: int | None = None
    year_max: int | None = None
    topic_filter: str = ""
    memory_retrieval_blob: str | None = None
    owner_key: str | None = None
    research_session_id: str | None = None


@dataclass
class AgentToolState:
    """工具间共享的可变状态（由 Router 写入，供后续工具读取）。"""

    intent: dict[str, Any] | None = None
    gene_rows: list[dict[str, Any]] = field(default_factory=list)
    gene_ids: list[str] = field(default_factory=list)
    enrichment_terms: list[dict[str, Any]] = field(default_factory=list)
    enrichment_note: str = ""
    ortholog_groups: list[dict[str, Any]] = field(default_factory=list)
    literature_bundle: dict[str, Any] | None = None
    knowledge_graph_summary: dict[str, Any] | None = None
    workspace_brief: dict[str, Any] | None = None
    expression_atlas_bundle: dict[str, Any] | None = None


def tool_definitions_for_planner() -> str:
    """供 Planner LLM 阅读的紧凑工具说明（非 OpenAI tools 原生 schema，便于 Ollama 解析）。"""
    return """可用工具名称与语义（name 必须与下列完全一致）：
- infer_intent：解析用户问题中的物种、胁迫词、PUB/U-box 意图。参数 {}
- search_genes：在 ubox_genes 中检索候选基因。参数 {}
- go_kegg_demo：对当前 gene_ids 运行演示 GO/KEGG 富集（非真实统计检验）。参数 {}
- ortholog_clusters：基于当前基因命中做跨物种亚家族分组（启发式）。参数 {}
- literature_rag：本地文献 FTS/向量检索。参数 {"query": "可选检索句（默认用户问题+基因）", "topic": "可选，与页面 topic 叠加"}
- knowledge_graph：构建本地基因-文献子图摘要。参数 {"species": "可选物种过滤", "max_genes": 40, "max_literature": 80}
- workspace_memory：读取当前科研会话记忆（收藏基因、滚动摘要等）。参数 {}
- expression_atlas：胁迫条件下 PUB 相关基因表达热图/曲线（演示矩阵，非真实实验）。参数 {"gene_ids": ["可选"], "limit": 16}

规划约束：
1) 通常顺序：infer_intent → search_genes →（可选）go_kegg_demo / ortholog_clusters → literature_rag；若用户关注网络可追加 knowledge_graph；若问表达/heatmap 可追加 expression_atlas。
2) literature_rag 在绝大多数科研问题中应至少出现一次。
3) 计划长度建议 4–8 步。"""


def _tool_infer_intent(ctx: ToolContext, args: dict[str, Any], state: AgentToolState) -> dict[str, Any]:
    from research_agent import infer_research_intent

    intent = infer_research_intent(ctx.user_query)
    state.intent = intent
    return {"intent": intent}


def _tool_search_genes(ctx: ToolContext, args: dict[str, Any], state: AgentToolState) -> dict[str, Any]:
    from research_agent import infer_research_intent, search_ubox_genes

    intent = state.intent or infer_research_intent(ctx.user_query)
    state.intent = intent
    rows = search_ubox_genes(ctx.conn, intent)
    state.gene_rows = rows
    state.gene_ids = [str(g["gene_id"]) for g in rows[:40]]
    return {"n_hits": len(rows), "sample_ids": state.gene_ids[:12]}


def _tool_go_kegg(ctx: ToolContext, args: dict[str, Any], state: AgentToolState) -> dict[str, Any]:
    from workbench_backend import enrichment_demo

    gids = state.gene_ids or [str(x) for x in (args.get("gene_ids") or []) if x]
    if not gids:
        state.enrichment_terms = []
        state.enrichment_note = "无基因列表，跳过富集。"
        return {"skipped": True, "note": state.enrichment_note}
    terms, note = enrichment_demo(gids)
    state.enrichment_terms = terms
    state.enrichment_note = note or ""
    go_n = sum(1 for t in terms if "GO" in str(t.get("source", "")).upper() or "GO:" in str(t.get("source", "")))
    kegg_n = sum(1 for t in terms if "KEGG" in str(t.get("source", "")).upper())
    return {"n_terms": len(terms), "go_like": go_n, "kegg_like": kegg_n, "note": (note or "")[:400]}


def _tool_ortholog(ctx: ToolContext, args: dict[str, Any], state: AgentToolState) -> dict[str, Any]:
    from research_agent import build_ortholog_groups

    orth = build_ortholog_groups(state.gene_rows or [])
    state.ortholog_groups = orth
    return {"n_clusters": len(orth), "preview": orth[:3]}


def _tool_literature_rag(ctx: ToolContext, args: dict[str, Any], state: AgentToolState) -> dict[str, Any]:
    from literature_sync import prepare_literature_qa_bundle

    q_override = (args.get("query") or "").strip()
    intent = state.intent or infer_research_intent(ctx.user_query)
    base_q = ctx.user_query.strip()
    gene_ids = state.gene_ids or []
    lit_parts = [q_override or base_q]
    lit_parts.extend(gene_ids[:10])
    lit_parts.extend(intent.get("stress_tokens") or [])
    lit_hints = " ".join(x for x in lit_parts if x).strip()
    lit_blob_parts = [(ctx.memory_retrieval_blob or "").strip(), f"Agent retrieval expansion: {lit_hints}"]
    lit_blob = "\n\n".join(p for p in lit_blob_parts if p).strip()
    topic = (args.get("topic") or ctx.topic_filter or "").strip() or ctx.topic_filter
    lit = prepare_literature_qa_bundle(
        ctx.conn,
        base_q,
        year_min=ctx.year_min,
        year_max=ctx.year_max,
        topic_filter=topic,
        answer_mode="qa",
        memory_retrieval_blob=lit_blob or None,
    )
    state.literature_bundle = lit
    if not lit.get("ok"):
        return {"ok": False, "reason": lit.get("reason"), "blocks": lit.get("blocks")}
    return {
        "ok": True,
        "n_cites": len(lit.get("cite_list") or []),
        "evidence_level": lit.get("evidence_level"),
        "confidence": lit.get("confidence"),
        "genes": lit.get("genes") or [],
    }


def _tool_knowledge_graph(ctx: ToolContext, args: dict[str, Any], state: AgentToolState) -> dict[str, Any]:
    from knowledge_graph import build_knowledge_graph

    species = (args.get("species") or "").strip() or None
    try:
        max_genes = int(args.get("max_genes") or 40)
    except (TypeError, ValueError):
        max_genes = 40
    try:
        max_lit = int(args.get("max_literature") or 80)
    except (TypeError, ValueError):
        max_lit = 80
    data = build_knowledge_graph(
        ctx.conn,
        species_filter=species,
        max_genes=max(10, min(max_genes, 200)),
        max_literature=max(20, min(max_lit, 300)),
        include_literature=True,
    )
    summary = {
        "n_nodes": len(data.get("nodes") or []),
        "n_edges": len(data.get("edges") or []),
        "species_filter": species,
    }
    state.knowledge_graph_summary = summary
    return summary


def _tool_workspace_memory(ctx: ToolContext, args: dict[str, Any], state: AgentToolState) -> dict[str, Any]:
    if not ctx.owner_key or not ctx.research_session_id:
        return {"skipped": True, "note": "未绑定会话，跳过 workspace_memory。"}
    try:
        import research_memory as rm

        brief = rm.get_session_brief(ctx.conn, ctx.owner_key, ctx.research_session_id)
        mem = rm.format_memory_for_llm(ctx.conn, ctx.research_session_id)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    state.workspace_brief = brief
    return {"brief": brief, "memory_prompt_excerpt": (mem or "")[:2000]}


def _tool_expression_atlas(ctx: ToolContext, args: dict[str, Any], state: AgentToolState) -> dict[str, Any]:
    import expression_atlas as ea

    gids = args.get("gene_ids")
    if not isinstance(gids, list):
        gids = None
    else:
        gids = [str(x).strip() for x in gids if str(x).strip()]
    try:
        lim = int(args.get("limit") or 16)
    except (TypeError, ValueError):
        lim = 16
    if not gids and state.gene_ids:
        gids = state.gene_ids[: lim]
    bundle = ea.build_atlas_bundle(ctx.conn, gene_ids=gids, limit=lim)
    state.expression_atlas_bundle = bundle
    if not bundle.get("ok"):
        return {"ok": False, "reason": bundle.get("reason")}
    return {
        "ok": True,
        "n_genes": len(bundle.get("gene_ids") or []),
        "conditions": bundle.get("conditions"),
        "disclaimer": bundle.get("disclaimer"),
        "heatmap_svg_chars": len(bundle.get("heatmap_svg") or ""),
    }


_TOOL_REGISTRY: dict[str, ToolFn] = {
    "infer_intent": _tool_infer_intent,
    "search_genes": _tool_search_genes,
    "go_kegg_demo": _tool_go_kegg,
    "ortholog_clusters": _tool_ortholog,
    "literature_rag": _tool_literature_rag,
    "knowledge_graph": _tool_knowledge_graph,
    "workspace_memory": _tool_workspace_memory,
    "expression_atlas": _tool_expression_atlas,
}


def list_tool_names() -> list[str]:
    return sorted(_TOOL_REGISTRY.keys())


def run_tool(name: str, ctx: ToolContext, args: dict[str, Any], state: AgentToolState) -> dict[str, Any]:
    fn = _TOOL_REGISTRY.get((name or "").strip())
    if not fn:
        return {"ok": False, "error": f"unknown_tool:{name}"}
    try:
        out = fn(ctx, args or {}, state)
        return {"ok": True, "tool": name, "result": out}
    except Exception as exc:
        return {"ok": False, "tool": name, "error": str(exc)}


def default_static_plan() -> list[dict[str, Any]]:
    """LLM 不可用时的保守默认编排（与旧版流水线语义对齐）。"""
    return [
        {"tool": "infer_intent", "args": {}, "why": "fallback: 解析意图"},
        {"tool": "search_genes", "args": {}, "why": "fallback: 基因检索"},
        {"tool": "go_kegg_demo", "args": {}, "why": "fallback: 演示富集"},
        {"tool": "ortholog_clusters", "args": {}, "why": "fallback: 同源提示"},
        {"tool": "literature_rag", "args": {}, "why": "fallback: 文献 RAG"},
    ]


def evidence_insufficient(state: AgentToolState) -> tuple[bool, str]:
    """规则层「证据不足」检测，用于触发补充检索或提示模型勿过度断言。"""
    lit = state.literature_bundle or {}
    if not lit.get("ok"):
        return True, "文献检索未成功或无命中。"
    cites = lit.get("cite_list") or []
    if len(cites) < 3:
        return True, f"核心文献上下文少于 3 篇（当前 {len(cites)}）。"
    ev = (lit.get("evidence_level") or "").strip()
    conf = lit.get("confidence")
    try:
        cf = float(conf) if conf is not None else 0.0
    except (TypeError, ValueError):
        cf = 0.0
    if ev == "Low" or cf < 0.48:
        return True, f"系统评估证据偏弱（evidence_level={ev or '?'}, confidence≈{conf}）。"
    if not state.gene_rows:
        return True, "基因库零命中，胁迫/物种关键词可能过窄或与本地库不匹配。"
    return False, ""


def merge_planner_json(raw: str) -> dict[str, Any] | None:
    """从模型输出中提取 JSON 对象。"""
    if not raw or not raw.strip():
        return None
    s = raw.strip()
    try:
        if "```" in s:
            inner = s.split("```", 2)
            for chunk in inner:
                c = chunk.strip()
                if c.startswith("json"):
                    c = c[4:].strip()
                if c.startswith("{") and "plan" in c:
                    return json.loads(c)
        i = s.find("{")
        j = s.rfind("}")
        if i >= 0 and j > i:
            return json.loads(s[i : j + 1])
    except json.JSONDecodeError:
        return None
    return None

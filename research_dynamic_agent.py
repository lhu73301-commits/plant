"""
Dynamic Research Agent：Planner（拆解任务）+ Executor（工具调用）+ 可选 ReAct 补充检索。
依赖 literature_llm._run_chat_non_stream；Ollama/OpenAI 均走纯文本 JSON 协议（无原生 tool_calls 强依赖）。
"""
from __future__ import annotations

import json
import os
import sqlite3
from typing import Any

from research_agent_tools import (
    AgentToolState,
    ToolContext,
    default_static_plan,
    evidence_insufficient,
    list_tool_names,
    merge_planner_json,
    run_tool,
    tool_definitions_for_planner,
)


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, str(default))))
    except ValueError:
        return default


def _run_planner_llm(user_query: str, memory_excerpt: str) -> dict[str, Any] | None:
    from literature_llm import _run_chat_non_stream, _int_env as llm_int, llm_enabled

    if not llm_enabled():
        return None
    timeout = float(llm_int("UBOX_LLM_TIMEOUT", 180))
    spec = tool_definitions_for_planner()
    sys = (
        "你是生物信息科研 Planner。根据用户问题，产出**仅包含一个 JSON 对象**的计划，禁止 Markdown 围栏外输出其它文字。\n"
        "JSON Schema 示例：\n"
        '{"planner_summary":"中文一句话","plan":[{"tool":"infer_intent","args":{},"why":"..."}],'
        '"risk_notes":"可选：对用户需补充的信息提醒"}\n'
        "要求：plan 为数组，每项含 tool、args、why；tool 必须从下列名称中选择："
        + ", ".join(list_tool_names())
        + "。\n"
        + spec
    )
    user = "用户问题：\n" + (user_query or "").strip()[:4000]
    if memory_excerpt.strip():
        user += "\n\n【会话记忆摘录】\n" + memory_excerpt.strip()[:2500]
    raw = _run_chat_non_stream([{"role": "system", "content": sys}, {"role": "user", "content": user}], timeout=timeout)
    return merge_planner_json(raw)


def _run_react_fix_llm(user_query: str, scratchpad_json: str) -> dict[str, Any] | None:
    """证据不足时，让模型再给出一次仅含 literature_rag 或 finish 的 JSON。"""
    from literature_llm import _run_chat_non_stream, _int_env as llm_int, llm_enabled

    if not llm_enabled():
        return None
    timeout = min(120.0, float(llm_int("UBOX_LLM_TIMEOUT", 180)))
    sys = (
        "当前科研 Agent 证据不足。请阅读 scratchpad，只输出 JSON（无其它文字）：\n"
        "要么 {\"finish\": true, \"user_message\": \"向用户说明缺什么证据\"}\n"
        "要么 {\"tool\":\"literature_rag\",\"args\":{\"query\":\"更宽的英文检索句\",\"topic\":\"可选\"},\"why\":\"...\"}\n"
        "检索句应包含物种、PUB/U-box、胁迫英文词等，避免过窄。"
    )
    raw = _run_chat_non_stream(
        [
            {"role": "system", "content": sys},
            {"role": "user", "content": "用户原问：\n" + (user_query or "").strip()[:2000] + "\n\nscratchpad:\n" + scratchpad_json[:8000]},
        ],
        timeout=timeout,
    )
    return merge_planner_json(raw)


def _normalize_plan(plan_obj: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not plan_obj or not isinstance(plan_obj, dict):
        return default_static_plan()
    raw_plan = plan_obj.get("plan")
    if not isinstance(raw_plan, list) or not raw_plan:
        return default_static_plan()
    out: list[dict[str, Any]] = []
    allowed = set(list_tool_names())
    for step in raw_plan[:12]:
        if not isinstance(step, dict):
            continue
        name = (step.get("tool") or "").strip()
        if name not in allowed:
            continue
        out.append(
            {
                "tool": name,
                "args": step.get("args") if isinstance(step.get("args"), dict) else {},
                "why": (step.get("why") or "")[:240],
            }
        )
    if not out:
        return default_static_plan()
    names = {s["tool"] for s in out}
    if "literature_rag" not in names:
        out.append({"tool": "literature_rag", "args": {}, "why": "auto: 强制文献检索"})
    return out


def _execute_plan(
    ctx: ToolContext,
    plan: list[dict[str, Any]],
    state: AgentToolState,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """返回 (workflow_steps UI, scratchpad 详细)。"""
    workflow: list[dict[str, Any]] = []
    scratchpad: list[dict[str, Any]] = []
    for i, step in enumerate(plan):
        name = step["tool"]
        args = step.get("args") or {}
        wf = {
            "id": f"tool_{i}_{name}",
            "label": f"工具 · {name}",
            "status": "running",
            "detail": (step.get("why") or "")[:300],
        }
        res = run_tool(name, ctx, args, state)
        ok = res.get("ok")
        wf["status"] = "ok" if ok else "error"
        wf["detail"] = (wf["detail"] + " | " + json.dumps(res, ensure_ascii=False)[:380])[:420]
        workflow.append(wf)
        scratchpad.append(
            {
                "phase": "execute",
                "step_index": i,
                "tool": name,
                "args": args,
                "why": step.get("why"),
                "observation": res,
            }
        )
    return workflow, scratchpad


def run_dynamic_research_pipeline(
    conn: sqlite3.Connection,
    user_query: str,
    *,
    year_min: int | None = None,
    year_max: int | None = None,
    topic_filter: str = "",
    memory_retrieval_blob: str | None = None,
    conversation_memory: str | None = None,
    owner_key: str | None = None,
    research_session_id: str | None = None,
) -> dict[str, Any]:
    """
    返回 dict：与 prepare_research_agent_bundle 结构兼容；answer_mode=agent_react；含 agent.dynamic_trace。
    """
    from literature_llm import llm_enabled
    from research_agent import assemble_research_agent_bundle_from_state

    ctx = ToolContext(
        conn=conn,
        user_query=user_query,
        year_min=year_min,
        year_max=year_max,
        topic_filter=topic_filter,
        memory_retrieval_blob=memory_retrieval_blob,
        owner_key=owner_key,
        research_session_id=research_session_id,
    )
    state = AgentToolState()
    trace: dict[str, Any] = {
        "architecture": "planner_executor_react",
        "tools_registered": list_tool_names(),
        "react_rounds_used": 0,
        "evidence_insufficient": False,
        "evidence_notes": [],
    }

    planner_out: dict[str, Any] | None = None
    if llm_enabled():
        planner_out = _run_planner_llm(user_query, conversation_memory or "")
    plan = _normalize_plan(planner_out)
    trace["planner_raw"] = planner_out
    trace["plan_normalized"] = plan
    if isinstance(planner_out, dict):
        trace["planner_summary"] = planner_out.get("planner_summary")
        trace["risk_notes"] = planner_out.get("risk_notes")

    workflow, scratchpad = _execute_plan(ctx, plan, state)
    trace["scratchpad"] = scratchpad

    bad, why = evidence_insufficient(state)
    max_react = _int_env("UBOX_AGENT_REACT_EXTRA_ROUNDS", 2)
    react_used = 0
    while bad and react_used < max_react and llm_enabled():
        fix = _run_react_fix_llm(user_query, json.dumps(scratchpad, ensure_ascii=False))
        trace["react_rounds_used"] = react_used + 1
        if not fix or fix.get("finish"):
            trace["evidence_notes"].append(why + " | ReAct 结束：" + str(fix.get("user_message") if fix else "无输出"))
            break
        if fix.get("tool") == "literature_rag":
            step = {"tool": "literature_rag", "args": fix.get("args") or {}, "why": fix.get("why") or "react_refetch"}
            w2, s2 = _execute_plan(ctx, [step], state)
            workflow.extend(w2)
            scratchpad.extend(s2)
            trace["scratchpad"] = scratchpad
        bad, why = evidence_insufficient(state)
        react_used += 1

    trace["evidence_insufficient"] = bad
    if bad:
        trace["evidence_notes"].append(why)

    lit = state.literature_bundle or {}
    if not lit.get("ok"):
        err_steps = workflow + [
            {
                "id": "evidence_gate",
                "label": "证据门控",
                "status": "warn" if bad else "ok",
                "detail": "; ".join(trace["evidence_notes"])[:400],
            }
        ]
        return {
            **lit,
            "agent": {
                "workflow_steps": err_steps,
                "dynamic_trace": trace,
                "gene_hits": state.gene_rows,
            },
        }

    intent = state.intent or {}
    gene_rows = state.gene_rows
    gene_ids = state.gene_ids
    lit_parts = [user_query.strip()]
    lit_parts.extend(gene_ids[:10])
    lit_parts.extend((intent.get("stress_tokens") or []) if isinstance(intent, dict) else [])
    lit_hints = " ".join(x for x in lit_parts if x).strip()

    bundle = assemble_research_agent_bundle_from_state(
        conn,
        user_query,
        intent=intent if isinstance(intent, dict) else {},
        gene_rows=gene_rows,
        terms=state.enrichment_terms,
        enrichment_note=state.enrichment_note,
        orth=state.ortholog_groups,
        lit=lit,
        workflow_steps=workflow
        + [
            {
                "id": "dynamic_agent",
                "label": "Dynamic Agent（Planner/Executor）",
                "status": "ok",
                "detail": json.dumps(
                    {
                        "planner_summary": trace.get("planner_summary"),
                        "evidence_insufficient": bad,
                        "react_rounds": trace.get("react_rounds_used"),
                    },
                    ensure_ascii=False,
                )[:400],
            }
        ],
        lit_hints=lit_hints,
        dynamic_trace=trace,
        knowledge_graph_summary=state.knowledge_graph_summary,
        workspace_brief=state.workspace_brief,
    )
    bundle["answer_mode"] = "agent_react"
    return bundle

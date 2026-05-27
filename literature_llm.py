"""
在本地检索摘录之上，用大模型改写成连贯回答（须保留与文献列表一致的 [1]、[2] 引用）。
支持：Ollama、OpenAI 兼容接口、Azure OpenAI；支持流式（SSE）与非流式。

环境变量（启用：UBOX_LLM_ENABLED=1）：
  UBOX_LLM_BACKEND   — ollama（默认）| openai | azure
  UBOX_OLLAMA_URL    — 默认 http://127.0.0.1:11434
  UBOX_OLLAMA_MODEL  — 默认 qwen2.5:latest（更强中文与综述能力；未安装请 ollama pull 或改 env）
  UBOX_OPENAI_API_KEY / OPENAI_API_KEY
  UBOX_OPENAI_BASE_URL — 默认 https://api.openai.com/v1
  UBOX_OPENAI_MODEL  — 默认 gpt-4o（比 mini 更强；可改为 gpt-4.1、gpt-5 等你账号可用的型号）
  Azure（UBOX_LLM_BACKEND=azure 时必填，也可用 AZURE_OPENAI_* 别名）：
  UBOX_AZURE_ENDPOINT / AZURE_OPENAI_ENDPOINT — 如 https://xxx.openai.azure.com
  UBOX_AZURE_DEPLOYMENT / AZURE_OPENAI_DEPLOYMENT — 部署名（请指向更强部署，如 gpt-4o）
  UBOX_AZURE_API_KEY / AZURE_OPENAI_API_KEY
  UBOX_AZURE_API_VERSION — 默认 2024-06-01
  UBOX_LLM_TIMEOUT   — 秒，默认 180（强模型较慢时可再加大）
  UBOX_LLM_TEMPERATURE — 默认 0.25
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator


def _env_bool(key: str, default: bool = False) -> bool:
    v = (os.environ.get(key) or "").strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    return default


def llm_enabled() -> bool:
    return _env_bool("UBOX_LLM_ENABLED", False)


def llm_structured_output() -> bool:
    """是否要求模型输出结构化科研模块（### Answer 等）。默认开启。"""
    return _env_bool("UBOX_LLM_STRUCTURED", True)


def llm_backend() -> str:
    b = (os.environ.get("UBOX_LLM_BACKEND") or "").strip().lower()
    if b in ("openai", "ollama", "azure"):
        return b
    return "ollama"


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _int_env(name: str, default: int) -> int:
    try:
        return max(10, int(os.environ.get(name, str(default))))
    except ValueError:
        return default


def _post_json(url: str, payload: dict, timeout: float) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "UboxPlantDB/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _azure_endpoint() -> str:
    return (os.environ.get("UBOX_AZURE_ENDPOINT") or os.environ.get("AZURE_OPENAI_ENDPOINT") or "").strip().rstrip("/")


def _azure_key() -> str:
    return (os.environ.get("UBOX_AZURE_API_KEY") or os.environ.get("AZURE_OPENAI_API_KEY") or "").strip()


def _azure_deployment() -> str:
    return (os.environ.get("UBOX_AZURE_DEPLOYMENT") or os.environ.get("AZURE_OPENAI_DEPLOYMENT") or "").strip()


def _azure_api_version() -> str:
    return (os.environ.get("UBOX_AZURE_API_VERSION") or "2024-06-01").strip()


def _azure_chat_url() -> str:
    ep = _azure_endpoint()
    dep = _azure_deployment()
    if not ep or not dep:
        raise RuntimeError("Azure 需设置 UBOX_AZURE_ENDPOINT 与 UBOX_AZURE_DEPLOYMENT（或 AZURE_OPENAI_* 别名）")
    ver = urllib.parse.quote(_azure_api_version(), safe="")
    return f"{ep}/openai/deployments/{urllib.parse.quote(dep)}/chat/completions?api-version={ver}"


def _azure_headers() -> dict[str, str]:
    k = _azure_key()
    if not k:
        raise RuntimeError("Azure 需设置 UBOX_AZURE_API_KEY（或 AZURE_OPENAI_API_KEY）")
    return {
        "Content-Type": "application/json; charset=utf-8",
        "api-key": k,
        "User-Agent": "UboxPlantDB/1.0",
    }


def _openai_url() -> str:
    base = (os.environ.get("UBOX_OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    return f"{base}/chat/completions"


def _openai_headers() -> dict[str, str]:
    key = (os.environ.get("UBOX_OPENAI_API_KEY") or os.environ.get("OPENAI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("未设置 UBOX_OPENAI_API_KEY 或 OPENAI_API_KEY")
    return {
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {key}",
        "User-Agent": "UboxPlantDB/1.0",
    }


def _openai_model() -> str:
    return (os.environ.get("UBOX_OPENAI_MODEL") or "gpt-4o").strip()


def _ollama_chat_url() -> str:
    base = (os.environ.get("UBOX_OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")
    return f"{base}/api/chat"


def _ollama_model() -> str:
    return (os.environ.get("UBOX_OLLAMA_MODEL") or "qwen2.5:latest").strip()


def _ollama_chat(messages: list[dict], timeout: float) -> str:
    url = _ollama_chat_url()
    payload = {
        "model": _ollama_model(),
        "messages": messages,
        "stream": False,
        "options": {"temperature": _float_env("UBOX_LLM_TEMPERATURE", 0.25)},
    }
    data = _post_json(url, payload, timeout=timeout)
    msg = data.get("message") or {}
    content = (msg.get("content") or "").strip()
    if not content:
        raise RuntimeError("Ollama 返回空内容")
    return content


def _openai_chat(messages: list[dict], timeout: float) -> str:
    return _openai_chat_with_url(_openai_url(), _openai_headers(), messages, timeout, _openai_model())


def _post_json_with_headers(url: str, payload: dict, headers: dict[str, str], timeout: float) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={**headers},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _openai_chat_with_url(url: str, headers: dict[str, str], messages: list[dict], timeout: float, model: str | None) -> str:
    payload: dict = {
        "messages": messages,
        "temperature": _float_env("UBOX_LLM_TEMPERATURE", 0.25),
    }
    if model:
        payload["model"] = model
    data = _post_json_with_headers(url, payload, headers, timeout=timeout)
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("接口未返回 choices")
    content = (((choices[0] or {}).get("message")) or {}).get("content") or ""
    content = str(content).strip()
    if not content:
        raise RuntimeError("接口返回空内容")
    return content


def _azure_chat(messages: list[dict], timeout: float) -> str:
    return _openai_chat_with_url(_azure_chat_url(), _azure_headers(), messages, timeout, model=None)


def _build_messages(
    user_query: str,
    cite_list: list[dict],
    context_corpus: str,
    query_hints: str | None = None,
    *,
    answer_mode: str = "qa",
    evidence_line: str | None = None,
    synthesis_hints: str | None = None,
    structured_sections: bool = True,
    conversation_memory: str | None = None,
) -> list[dict]:
    refs = "\n".join(
        f"[{c['idx']}] {c.get('label', '')} | {c.get('title', '')[:200]} | {c.get('journal', '') or ''} {c.get('year', '') or ''} | PMID:{c.get('pmid') or '-'} | DOI:{c.get('doi') or '-'} | {c.get('url', '')}"
        for c in cite_list
    )
    system = (
        "你是「植物 U-box 基因研究」方向的 AI 科研助手。用户问题已完成本地文献检索与证据排序；"
        "你收到的【摘录】与【参考文献列表】是唯一允许引用的事实来源。\n\n"
        "硬性规则：\n"
        "1) 必须综合多篇摘录进行归纳，回答科研问题，而不是只罗列文献标题；禁止引用摘录与列表之外的知识。\n"
        "2) 若信息不足以回答，必须明确写「当前摘录未涵盖」或「尚不明确」。\n"
        "3) 在 ### Answer 正文中，关键论断后须附 [1][2] 等编号，编号与文献列表一致且不得超出 [n]。\n"
        "4) 用科研中文表述，保留英文基因名/通路缩写。\n"
        "5) 不要使用 Markdown 代码围栏（```）；允许使用 ### 三级标题组织输出。\n"
        "6) 若与系统给出的 Confidence 数值不一致，须在 ### Confidence 中解释原因并保持保守。\n"
        "7) 若提供【对话与科研记忆】，仅用于解析指代（如「它」指哪个基因）与延续研究主题；"
        "不得用记忆中的事实替代当前摘录；与摘录冲突时以摘录为准。"
    )
    if structured_sections:
        system += (
            "\n\n【输出格式】除上述规则外，你必须严格使用以下英文标题的三级 Markdown 章节（按顺序，不得删节）：\n"
            "### Answer\n（对问题的综合回答，可跨多篇文献归纳共识与分歧，每段尽量带 [n]）\n"
            "### Evidence\n（3–8 条「句子级」要点，每条单独一行，行末附对应 [n]）\n"
            "### Related Genes\n（逗号分隔；若摘录未出现则写「摘录未涵盖」）\n"
            "### Related Pathways\n（主题级短语，非正式 KEGG ID；无则写「摘录未涵盖」）\n"
            "### Supporting Literature\n（用 [n] 简要对应每条文献一句，便于核对）\n"
            "### Confidence\n（1–3 句，说明证据强弱与局限；勿编造数值）"
        )
    else:
        system += (
            "\n\n最后用一行「参考文献：」列出文中用到的编号及对应短文题名（可缩写）。"
        )
    if answer_mode == "summarize":
        system += (
            "\n\n【当前为文献总结模式】在 ### Answer 内按「背景—方法要点—主要发现—意义/局限」组织；"
            "每段尽量附带 [编号]。"
        )
    if evidence_line and evidence_line.strip():
        system += f"\n\n【系统检索元信息（非文献事实）】\n{evidence_line.strip()}"
    user_parts = [
        f"用户问题：\n{user_query}",
    ]
    if conversation_memory and conversation_memory.strip():
        user_parts.append("【对话与科研记忆（非文献事实；用于指代与主题延续）】\n" + conversation_memory.strip()[:9000])
    if query_hints and query_hints.strip():
        user_parts.append(f"【系统意图摘要（辅助对齐，非事实来源）】\n{query_hints.strip()}")
    if synthesis_hints and synthesis_hints.strip():
        user_parts.append(f"【系统预提取（来自检索摘录字面，非模型推断）】\n{synthesis_hints.strip()}")
    user_parts.extend(
        [
            f"参考文献列表（编号必须一致）：\n{refs}",
            f"仅供引用的摘录（按编号分段）：\n{context_corpus}",
        ]
    )
    user = "\n\n".join(user_parts)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _normalize_citation_brackets(text: str) -> str:
    return text.replace("【", "[").replace("】", "]").replace("［", "[").replace("］", "]")


def _validate_citations(text: str, n_cites: int) -> bool:
    if n_cites <= 0:
        return False
    t = _normalize_citation_brackets(text)
    nums = [int(x) for x in re.findall(r"\[(\d+)\]", t)]
    if not nums:
        return False
    return all(1 <= x <= n_cites for x in nums)


def parse_research_sections(full_text: str) -> dict[str, str]:
    """解析模型输出的 ### 结构化模块（大小写不敏感）。"""
    text = (full_text or "").strip()
    out: dict[str, str] = {}

    def header_to_key(raw: str) -> str | None:
        lk = raw.strip().lower()
        if "supporting" in lk and "literature" in lk:
            return "supporting_literature"
        if "confidence" in lk:
            return "confidence"
        if "pathway" in lk:
            return "related_pathways"
        if "gene" in lk and "related" in lk:
            return "related_genes"
        if lk.startswith("evidence") or "证据" in lk:
            return "evidence"
        if "answer" in lk or "回答" in lk or "结论" in lk:
            return "answer"
        return None

    headers = list(re.finditer(r"(?m)^###\s+(.+?)\s*$", text))
    for i, m in enumerate(headers):
        key = header_to_key(m.group(1))
        if not key:
            continue
        start = m.end()
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        body = text[start:end].strip()
        if body:
            out[key] = body
    return out


def _answer_text_for_citation_validation(full_text: str, parsed: dict[str, str] | None) -> str:
    if parsed and parsed.get("answer"):
        return parsed["answer"]
    m = re.search(r"(?ms)^###\s*Answer\s*$\n(.*?)(?=^###|\Z)", full_text)
    if m:
        return m.group(1).strip()
    return full_text.strip()


def _run_chat_non_stream(messages: list[dict], timeout: float) -> str:
    back = llm_backend()
    if back == "openai":
        return _openai_chat(messages, timeout=timeout)
    if back == "azure":
        return _azure_chat(messages, timeout=timeout)
    return _ollama_chat(messages, timeout=timeout)


def summarize_conversation_block(blob: str) -> str:
    """将多轮对话压缩为短摘要（用于 rolling_summary）。"""
    if not llm_enabled() or len((blob or "").strip()) < 120:
        return ""
    timeout = min(120.0, float(_int_env("UBOX_LLM_TIMEOUT", 180)))
    messages = [
        {
            "role": "system",
            "content": "你是科研秘书。请用中文将下列对话压缩为 6–12 条要点：保留基因名、物种、胁迫/通路主题、已确认结论与未解决问题。"
            "不得编造对话中未出现的实体。不要 Markdown 代码围栏。",
        },
        {"role": "user", "content": (blob or "").strip()[:14000]},
    ]
    try:
        return _run_chat_non_stream(messages, timeout=timeout).strip()
    except Exception:
        return ""


def _stream_openai_sse(url: str, headers: dict[str, str], messages: list[dict], model: str | None, timeout: float) -> Iterator[str]:
    payload: dict = {
        "messages": messages,
        "temperature": _float_env("UBOX_LLM_TEMPERATURE", 0.25),
        "stream": True,
    }
    if model:
        payload["model"] = model
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        while True:
            raw = resp.readline()
            if not raw:
                break
            s = raw.decode("utf-8", errors="replace").strip()
            if not s or s.startswith(":"):
                continue
            if not s.startswith("data:"):
                continue
            data = s[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            for choice in obj.get("choices") or []:
                delta = (choice or {}).get("delta") or {}
                c = delta.get("content") or ""
                if c:
                    yield c


def _stream_ollama_ndjson(url: str, payload: dict, timeout: float) -> Iterator[str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "UboxPlantDB/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        while True:
            raw = resp.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if obj.get("done"):
                break
            c = (obj.get("message") or {}).get("content") or ""
            if c:
                yield c


def iter_llm_answer_tokens(messages: list[dict]) -> Iterator[str]:
    """按当前 UBOX_LLM_BACKEND 流式产出正文增量文本。"""
    timeout = float(_int_env("UBOX_LLM_TIMEOUT", 180))
    back = llm_backend()
    if back == "openai":
        yield from _stream_openai_sse(_openai_url(), _openai_headers(), messages, _openai_model(), timeout)
        return
    if back == "azure":
        yield from _stream_openai_sse(_azure_chat_url(), _azure_headers(), messages, None, timeout)
        return
    url = _ollama_chat_url()
    payload = {
        "model": _ollama_model(),
        "messages": messages,
        "stream": True,
        "options": {"temperature": _float_env("UBOX_LLM_TEMPERATURE", 0.25)},
    }
    yield from _stream_ollama_ndjson(url, payload, timeout)


def iter_literature_stream_events(
    user_query: str,
    cite_list: list[dict],
    context_corpus: str,
    extractive_fallback: str,
    gene_label: str | None,
    query_hints: str | None = None,
    *,
    meta_extras: dict | None = None,
    answer_mode: str = "qa",
    evidence_line: str | None = None,
    synthesis_hints: str | None = None,
    conversation_memory: str | None = None,
) -> Iterator[dict]:
    """
    供 SSE 使用：依次产出 dict 事件。
    type: meta | token | fallback | error | structured | done
    """
    meta: dict = {"type": "meta", "gene": gene_label, "citations": cite_list}
    if meta_extras:
        for k, v in meta_extras.items():
            if v is not None:
                meta[k] = v
    yield meta
    if not llm_enabled() or not cite_list:
        yield {"type": "fallback", "text": extractive_fallback}
        yield {
            "type": "done",
            "llm": False,
            "validate_ok": True,
            "note": None,
            "structured": None,
            "answer_text": extractive_fallback,
        }
        return

    n = len(cite_list)
    struct_on = llm_structured_output()
    messages = _build_messages(
        user_query,
        cite_list,
        context_corpus,
        query_hints,
        answer_mode=answer_mode or "qa",
        evidence_line=evidence_line,
        synthesis_hints=synthesis_hints,
        structured_sections=struct_on,
        conversation_memory=conversation_memory,
    )
    parts: list[str] = []
    try:
        for chunk in iter_llm_answer_tokens(messages):
            parts.append(chunk)
            yield {"type": "token", "t": chunk}
    except Exception as e:
        yield {"type": "error", "message": str(e)}
        yield {"type": "fallback", "text": extractive_fallback}
        yield {
            "type": "done",
            "llm": False,
            "validate_ok": False,
            "note": str(e),
            "structured": None,
            "answer_text": extractive_fallback,
        }
        return

    full = _normalize_citation_brackets("".join(parts))
    parsed = parse_research_sections(full) if struct_on else {}
    ans_body = _answer_text_for_citation_validation(full, parsed if parsed else None)
    if not _validate_citations(ans_body if struct_on else full, n):
        yield {
            "type": "fallback",
            "text": extractive_fallback,
        }
        yield {
            "type": "done",
            "llm": True,
            "validate_ok": False,
            "note": "流式输出未通过引用格式校验（已检查 Answer 节），已换用摘录整合。",
            "structured": None,
            "answer_text": extractive_fallback,
        }
        return

    if struct_on and parsed:
        yield {"type": "structured", "sections": parsed, "raw": full}
    yield {
        "type": "done",
        "llm": True,
        "validate_ok": True,
        "note": None,
        "structured": parsed if struct_on else None,
        "answer_text": full,
    }


def rewrite_literature_answer(
    user_query: str,
    cite_list: list[dict],
    context_corpus: str,
    extractive_fallback: str,
    *,
    query_hints: str | None = None,
    answer_mode: str = "qa",
    evidence_line: str | None = None,
    synthesis_hints: str | None = None,
    conversation_memory: str | None = None,
) -> tuple[str, str | None, bool, dict[str, str] | None]:
    """
    Returns (answer_text, error_message_or_none, used_llm, structured_sections_or_none).
    On failure or validation error, returns (extractive_fallback, err, False, None).
    """
    if not llm_enabled() or not cite_list:
        return extractive_fallback, None, False, None

    timeout = float(_int_env("UBOX_LLM_TIMEOUT", 180))
    n = len(cite_list)
    struct_on = llm_structured_output()
    messages = _build_messages(
        user_query,
        cite_list,
        context_corpus,
        query_hints,
        answer_mode=answer_mode or "qa",
        evidence_line=evidence_line,
        synthesis_hints=synthesis_hints,
        structured_sections=struct_on,
        conversation_memory=conversation_memory,
    )

    def run_once(extra_user_suffix: str = "") -> str:
        msgs = messages[:]
        if extra_user_suffix:
            msgs = [*messages[:-1], {"role": "user", "content": messages[-1]["content"] + extra_user_suffix}]
        return _run_chat_non_stream(msgs, timeout=timeout)

    err: str | None = None
    try:
        text = _normalize_citation_brackets(run_once())
        parsed = parse_research_sections(text) if struct_on else {}
        ans_body = _answer_text_for_citation_validation(text, parsed if parsed else None)
        check_text = ans_body if struct_on else text
        if not _validate_citations(check_text, n):
            text = _normalize_citation_brackets(
                run_once(
                    "\n\n【重要】上一回答在 ### Answer 中未正确使用且在范围内的 [1]…[n] 引用。"
                    f" 请重写：每个主要论断后附带至少一个 [编号]，且编号不得超过 [{n}]。"
                )
            )
            parsed = parse_research_sections(text) if struct_on else {}
            ans_body = _answer_text_for_citation_validation(text, parsed if parsed else None)
            check_text = ans_body if struct_on else text
        if not _validate_citations(check_text, n):
            return extractive_fallback, "模型回答未通过引用校验，已回退为摘录整合。", False, None
        return text, None, True, (parsed if struct_on and parsed else None)
    except urllib.error.HTTPError as e:
        err = f"LLM HTTP 错误 {e.code}: {e.reason}"
    except urllib.error.URLError as e:
        err = f"LLM 网络错误: {e.reason}"
    except TimeoutError:
        err = "LLM 请求超时"
    except Exception as e:
        err = f"LLM 错误: {e}"
    return extractive_fallback, err, False, None


def _build_agent_report_messages(
    user_query: str,
    cite_list: list[dict],
    context_corpus: str,
    agent_context_text: str,
    query_hints: str | None = None,
    evidence_line: str | None = None,
    synthesis_hints: str | None = None,
    conversation_memory: str | None = None,
) -> list[dict]:
    refs = "\n".join(
        f"[{c['idx']}] {c.get('label', '')} | {c.get('title', '')[:200]} | {c.get('journal', '') or ''} {c.get('year', '') or ''} | PMID:{c.get('pmid') or '-'} | DOI:{c.get('doi') or '-'} | {c.get('url', '')}"
        for c in cite_list
    )
    system = (
        "你是「植物 U-box 与胁迫生物学」方向的 AI 科研助手（Agent 模式）。系统已自动执行："
        "本地基因库检索、演示级 GO/KEGG 富集、同源/亚家族启发式分组、文献 FTS+向量检索与证据排序。\n\n"
        "【事实来源优先级】\n"
        "1) 文献摘录与参考文献列表是**关于文献结论**的唯一依据；正文中须用 [1]…[n] 引用。\n"
        "2) 【Agent 工具输出 JSON】中的基因列表、亚家族分组、年份分布等为数据库/统计事实，可描述但勿编造未出现的基因名。\n"
        "3) GO/KEGG 小节中若使用 JSON 内的 p 值、条目名，必须标注「演示富集（非真实统计检验）」；不得伪装为真实超几何检验结果。\n"
        "4) 若摘录不足以支持推断，须写「摘录未涵盖」或「尚不明确」。禁止引用上述来源之外的知识。\n"
        "5) 不要使用 Markdown 代码围栏（```）；允许 ### 三级标题。\n"
        "6) ### Experimental Suggestions 可结合工具给出的模板与文献摘录；若摘录无实验线索，以保守通用建议为主并避免虚构具体引物序列。\n"
        "7) ### Confidence 须与系统给出的检索置信提示一致或更保守。\n\n"
        "【输出结构】必须严格按顺序包含以下三级标题（英文标题，勿删节）：\n"
        "### Background\n"
        "### Related Genes\n"
        "### GO Analysis\n"
        "### KEGG Pathways\n"
        "### Literature Summary\n"
        "### Research Trends\n"
        "### Potential Functions\n"
        "### Future Directions\n"
        "### Experimental Suggestions\n"
        "### Supporting Literature\n"
        "### Confidence\n\n"
        "在 ### Literature Summary、### Potential Functions、### Future Directions 中，关键论断须附 [1]…[n] 引用且不得越界。\n"
        "8) 若提供【对话与科研记忆】，仅用于指代解析与主题延续；不得用记忆替代当前工具 JSON 与文献摘录。"
    )
    if evidence_line and evidence_line.strip():
        system += f"\n\n【系统检索元信息】\n{evidence_line.strip()}"
    user_parts = [
        f"用户原始问题：\n{user_query}",
    ]
    if conversation_memory and conversation_memory.strip():
        user_parts.append("【对话与科研记忆】\n" + conversation_memory.strip()[:9000])
    user_parts.append("【Agent 工具输出（JSON，已截断）】\n" + (agent_context_text or "").strip())
    if query_hints and query_hints.strip():
        user_parts.append(f"【意图摘要（辅助）】\n{query_hints.strip()}")
    if synthesis_hints and synthesis_hints.strip():
        user_parts.append(f"【系统预提取】\n{synthesis_hints.strip()}")
    user_parts.extend(
        [
            f"参考文献列表：\n{refs}",
            f"仅供引用的文献摘录：\n{context_corpus}",
        ]
    )
    user = "\n\n".join(user_parts)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def parse_agent_report_sections(full_text: str) -> dict[str, str]:
    text = (full_text or "").strip()
    out: dict[str, str] = {}

    def header_to_key(raw: str) -> str | None:
        lk = raw.strip().lower()
        if "confidence" in lk or "可信度" in lk:
            return "confidence"
        if "supporting" in lk and "literature" in lk:
            return "supporting_literature"
        if "experimental" in lk or "实验" in lk:
            return "experimental_suggestions"
        if "future" in lk and "direction" in lk:
            return "future_directions"
        if "potential" in lk and "function" in lk:
            return "potential_functions"
        if "research trend" in lk or ("trend" in lk and "research" in lk) or "趋势" in lk:
            return "research_trends"
        if "literature summary" in lk or ("literature" in lk and "summary" in lk):
            return "literature_summary"
        if "kegg" in lk:
            return "kegg_pathways"
        if lk.startswith("go ") or lk == "go analysis" or "go分析" in lk:
            return "go_analysis"
        if "related gene" in lk or ("gene" in lk and "related" in lk):
            return "related_genes"
        if "background" in lk or "背景" in lk:
            return "background"
        return None

    headers = list(re.finditer(r"(?m)^###\s+(.+?)\s*$", text))
    for i, m in enumerate(headers):
        key = header_to_key(m.group(1))
        if not key:
            continue
        start = m.end()
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        body = text[start:end].strip()
        if body:
            out[key] = body
    return out


def _agent_text_for_citation_validation(full_text: str, parsed: dict[str, str] | None) -> str:
    if not parsed:
        return full_text.strip()
    chunks: list[str] = []
    for k in ("literature_summary", "potential_functions", "future_directions", "supporting_literature"):
        if parsed.get(k):
            chunks.append(parsed[k])
    return "\n".join(chunks) if chunks else full_text.strip()


def rewrite_agent_research_report(
    user_query: str,
    cite_list: list[dict],
    context_corpus: str,
    extractive_fallback: str,
    agent_context_text: str,
    *,
    query_hints: str | None = None,
    evidence_line: str | None = None,
    synthesis_hints: str | None = None,
    conversation_memory: str | None = None,
) -> tuple[str, str | None, bool, dict[str, str] | None]:
    if not llm_enabled() or not cite_list:
        return extractive_fallback, None, False, None
    timeout = float(_int_env("UBOX_LLM_TIMEOUT", 180))
    n = len(cite_list)
    messages = _build_agent_report_messages(
        user_query,
        cite_list,
        context_corpus,
        agent_context_text,
        query_hints=query_hints,
        evidence_line=evidence_line,
        synthesis_hints=synthesis_hints,
        conversation_memory=conversation_memory,
    )

    def run_once(extra_user_suffix: str = "") -> str:
        msgs = messages[:]
        if extra_user_suffix:
            msgs = [*messages[:-1], {"role": "user", "content": messages[-1]["content"] + extra_user_suffix}]
        return _run_chat_non_stream(msgs, timeout=timeout)

    err: str | None = None
    try:
        text = _normalize_citation_brackets(run_once())
        parsed = parse_agent_report_sections(text)
        check_text = _agent_text_for_citation_validation(text, parsed if parsed else None)
        if not _validate_citations(check_text, n):
            text = _normalize_citation_brackets(
                run_once(
                    "\n\n【重要】上一稿在 Literature Summary / Potential Functions / Future Directions 中"
                    f" 未正确使用 [1]…[{n}] 引用。请重写：关键论断后附编号，不得越界。"
                )
            )
            parsed = parse_agent_report_sections(text)
            check_text = _agent_text_for_citation_validation(text, parsed if parsed else None)
        if not _validate_citations(check_text, n):
            return extractive_fallback, "模型科研报告未通过引用校验，已回退为 Agent 摘录整合。", False, None
        return text, None, True, (parsed if parsed else None)
    except urllib.error.HTTPError as e:
        err = f"LLM HTTP 错误 {e.code}: {e.reason}"
    except urllib.error.URLError as e:
        err = f"LLM 网络错误: {e.reason}"
    except TimeoutError:
        err = "LLM 请求超时"
    except Exception as e:
        err = f"LLM 错误: {e}"
    return extractive_fallback, err, False, None


def iter_agent_report_stream_events(
    user_query: str,
    cite_list: list[dict],
    context_corpus: str,
    extractive_fallback: str,
    gene_label: str | None,
    agent_context_text: str,
    query_hints: str | None = None,
    *,
    meta_extras: dict | None = None,
    evidence_line: str | None = None,
    synthesis_hints: str | None = None,
    conversation_memory: str | None = None,
) -> Iterator[dict]:
    meta: dict = {"type": "meta", "gene": gene_label, "citations": cite_list, "agent_mode": True}
    if meta_extras:
        for k, v in meta_extras.items():
            if v is not None:
                meta[k] = v
    yield meta
    if not llm_enabled() or not cite_list:
        yield {"type": "fallback", "text": extractive_fallback}
        yield {
            "type": "done",
            "llm": False,
            "validate_ok": True,
            "note": None,
            "structured": None,
            "agent_mode": True,
            "answer_text": extractive_fallback,
        }
        return

    messages = _build_agent_report_messages(
        user_query,
        cite_list,
        context_corpus,
        agent_context_text,
        query_hints=query_hints,
        evidence_line=evidence_line,
        synthesis_hints=synthesis_hints,
        conversation_memory=conversation_memory,
    )
    n = len(cite_list)
    parts: list[str] = []
    try:
        for chunk in iter_llm_answer_tokens(messages):
            parts.append(chunk)
            yield {"type": "token", "t": chunk}
    except Exception as e:
        yield {"type": "error", "message": str(e)}
        yield {"type": "fallback", "text": extractive_fallback}
        yield {
            "type": "done",
            "llm": False,
            "validate_ok": False,
            "note": str(e),
            "structured": None,
            "agent_mode": True,
            "answer_text": extractive_fallback,
        }
        return

    full = _normalize_citation_brackets("".join(parts))
    parsed = parse_agent_report_sections(full)
    check_text = _agent_text_for_citation_validation(full, parsed if parsed else None)
    if not _validate_citations(check_text, n):
        yield {"type": "fallback", "text": extractive_fallback}
        yield {
            "type": "done",
            "llm": True,
            "validate_ok": False,
            "note": "流式输出未通过引用校验，已换用摘录整合。",
            "structured": None,
            "agent_mode": True,
            "answer_text": extractive_fallback,
        }
        return

    if parsed:
        yield {"type": "structured", "sections": parsed, "raw": full, "report_kind": "agent"}
    yield {
        "type": "done",
        "llm": True,
        "validate_ok": True,
        "note": None,
        "structured": parsed if parsed else None,
        "agent_mode": True,
        "answer_text": full,
    }


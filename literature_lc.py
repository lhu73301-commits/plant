"""
可选 LangChain 衔接层（占位）。

主流程为：SQLite FTS + `literature_rag`（FAISS 向量）+ `literature_llm` 流式/非流式回答，
不强制依赖 LangChain。若需 LCEL / RunnableWithMessageHistory 等，可在此导入 LangChain
并将 `vector_scores_for_query` 与 `prepare_literature_qa_bundle` 封装为 Retriever。
"""

from __future__ import annotations

__all__: list[str] = []

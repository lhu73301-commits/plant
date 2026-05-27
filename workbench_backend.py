"""
工作台分析：表达热图子集、MSA（可选 MUSCLE）、启动子基序扫描、富集（演示 / 可选外部）。
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
EXPRESSION_JSON = BASE_DIR / "static" / "data" / "workbench_expression.json"

def _load_expression_config() -> dict[str, Any]:
    if not EXPRESSION_JSON.is_file():
        return {"samples": ["S1", "S2", "S3"], "overrides": {}}
    try:
        return json.loads(EXPRESSION_JSON.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"samples": ["S1", "S2", "S3"], "overrides": {}}


def gene_expression_vector(gene_id: str, cfg: dict[str, Any] | None = None) -> tuple[list[str], list[float]]:
    cfg = cfg or _load_expression_config()
    samples: list[str] = list(cfg.get("samples") or ["S1", "S2", "S3"])
    overrides = cfg.get("overrides") or {}
    if gene_id in overrides and isinstance(overrides[gene_id], list):
        vals = [float(x) for x in overrides[gene_id][: len(samples)]]
        while len(vals) < len(samples):
            vals.append(0.0)
        return samples, vals[: len(samples)]

    h = hashlib.sha256(gene_id.encode("utf-8")).digest()
    vals = []
    for i in range(len(samples)):
        # 确定性伪表达：log2 量级噪声
        v = 2.0 + (h[i % len(h)] / 255.0) * 4.0 + math.sin((i + 1) * 1.7 + h[0]) * 0.35
        vals.append(round(max(0.05, v), 3))
    return samples, vals


def build_heatmap_matrix(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """rows: DB rows dict with gene_id."""
    cfg = _load_expression_config()
    samples = list(cfg.get("samples") or [])
    matrix: list[list[float]] = []
    labels: list[str] = []
    for r in rows:
        gid = str(r.get("gene_id") or "")
        if not gid:
            continue
        _, vec = gene_expression_vector(gid, cfg)
        matrix.append(vec)
        labels.append(gid)
    return {
        "samples": samples,
        "gene_ids": labels,
        "matrix": matrix,
        "note": cfg.get("note", ""),
    }


def _clean_seq(seq: str | None, max_len: int = 8000) -> str:
    if not seq:
        return ""
    s = "".join(c for c in str(seq).upper().strip() if c.isalpha())
    return s[:max_len]


def run_muscle_alignment(labels_seqs: list[tuple[str, str]]) -> tuple[str, list[float], str]:
    """
    返回 (clustal 文本, 每列保守性 0–1, status)。
    """
    labels_seqs = [(a, _clean_seq(b, 12000)) for a, b in labels_seqs if _clean_seq(b, 10)]
    labels_seqs = [(a, b) for a, b in labels_seqs if len(b) >= 10]
    if len(labels_seqs) < 2:
        return "", [], "至少需要 2 条有效蛋白序列"

    fasta_lines = "\n".join(f">{a}\n{b}" for a, b in labels_seqs)

    try:
        with tempfile.TemporaryDirectory() as td:
            p_in = Path(td) / "in.fa"
            p_out = Path(td) / "out.aln"
            p_in.write_text(fasta_lines, encoding="utf-8")
            for args in (
                ["muscle", "-align", str(p_in), "-output", str(p_out)],
                ["muscle", "-in", str(p_in), "-out", str(p_out)],
            ):
                try:
                    subprocess.run(args, check=True, capture_output=True, timeout=120)
                    aln = p_out.read_text(encoding="utf-8", errors="ignore")
                    if aln.strip():
                        cons = _conservation_from_fasta_aln(aln)
                        return _fasta_to_clustal(aln), cons, "MUSCLE"
                except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
                    continue
    except OSError:
        pass

    # Biopython Kalign 不可用；简化：取最短公共长度列比对（无 gap）
    seqs = [b for _, b in labels_seqs]
    labels = [a for a, _ in labels_seqs]
    L = min(len(s) for s in seqs)
    block_width = 60
    lines_out: list[str] = []
    lines_out.append("CLUSTAL W (工作台简化比对 — 未检测到 MUSCLE，已按固定长度截断并列对齐)\n")
    for start in range(0, L, block_width):
        end = min(start + block_width, L)
        for lab, s in zip(labels, seqs):
            chunk = s[start:end]
            lines_out.append(f"{lab[:28]:<28} {chunk}")
        cons_line = []
        for i in range(start, end):
            col = [s[i] for s in seqs if i < len(s)]
            if not col:
                continue
            best = max(set(col), key=col.count)
            frac = col.count(best) / len(col)
            cons_line.append(best if frac >= 0.6 else "*")
        lines_out.append(f"{' '*28} {''.join(cons_line)}")
        lines_out.append("")
    clustal = "\n".join(lines_out)
    cons = []
    for i in range(L):
        col = [s[i] for s in seqs]
        best = max(set(col), key=col.count)
        cons.append(col.count(best) / len(col))
    return clustal, cons, "truncated_column (安装 MUSCLE 可获得完整比对)"


def _fasta_to_clustal(fasta_aln: str) -> str:
    try:
        from Bio import SeqIO
    except ImportError:
        return fasta_aln

    records = list(SeqIO.parse(io.StringIO(fasta_aln), "fasta"))
    if not records:
        return fasta_aln
    L = max(len(r.seq) for r in records)
    width = 60
    out: list[str] = ["CLUSTAL W (由 MUSCLE 输出转换)\n"]
    for start in range(0, L, width):
        end = min(start + width, L)
        for r in records:
            sid = (r.id or "")[:28]
            chunk = str(r.seq)[start:end]
            out.append(f"{sid:<28} {chunk}")
        cons = []
        for i in range(start, end):
            col = []
            for r in records:
                sq = str(r.seq)
                if i < len(sq):
                    col.append(sq[i])
            col = [c for c in col if c and c != "-"]
            if not col:
                cons.append("-")
                continue
            best = max(set(col), key=col.count)
            cons.append(best if col.count(best) / len(col) >= 0.6 else "*")
        out.append(f"{' '*28} {''.join(cons)}")
        out.append("")
    return "\n".join(out)


def _conservation_from_fasta_aln(fasta_aln: str) -> list[float]:
    try:
        from Bio import SeqIO
    except ImportError:
        return []

    records = list(SeqIO.parse(io.StringIO(fasta_aln), "fasta"))
    if not records:
        return []
    L = max(len(r.seq) for r in records)
    scores = []
    for i in range(L):
        col = []
        for r in records:
            sq = str(r.seq)
            if i < len(sq):
                c = sq[i]
                if c != "-":
                    col.append(c)
        if not col:
            scores.append(0.0)
            continue
        best = max(set(col), key=col.count)
        scores.append(col.count(best) / len(col))
    return scores


def motif_to_regex(motif: str) -> str:
    """简化 IUPAC → 正则（大写 DNA）。"""
    iupac = {
        "A": "A",
        "C": "C",
        "G": "G",
        "T": "T",
        "U": "T",
        "R": "[AG]",
        "Y": "[CT]",
        "S": "[GC]",
        "W": "[AT]",
        "K": "[GT]",
        "M": "[AC]",
        "B": "[CGT]",
        "D": "[AGT]",
        "H": "[ACT]",
        "V": "[ACG]",
        "N": "[ACGT]",
    }
    m = motif.upper().strip()
    parts = []
    for ch in m:
        if ch in iupac:
            parts.append(iupac[ch])
        elif ch.isspace():
            continue
        else:
            parts.append(re.escape(ch))
    return "".join(parts)


def scan_promoter_dna(
    gene_id: str,
    dna: str | None,
    strand: str | None,
    motif_regex: str,
    upstream: int = 2000,
) -> list[dict[str, Any]]:
    """在近似启动子窗口内搜索基序；无 DNA 时用演示序列。"""
    raw = (dna or "").upper().strip()
    window = ""
    if raw and len(raw) >= 20:
        st = str(strand or "+").strip()
        if st.startswith("-"):
            window = raw[-upstream:] if len(raw) > upstream else raw
        else:
            window = raw[:upstream]
    else:
        # 演示：AT 富集占位序列（库内无基因组 DNA 时）
        window = ("ATGC" * (upstream // 4 + 1))[:upstream]

    try:
        rx = re.compile(motif_regex, re.I)
    except re.error:
        return []

    hits = []
    for m in rx.finditer(window):
        hits.append({"start": m.start(), "end": m.end(), "match": m.group()})
    return hits


def enrichment_demo(gene_ids: list[str]) -> tuple[list[dict[str, Any]], str]:
    """演示气泡数据；真实环境可接入 WebGestalt / topGO 服务。"""
    base_terms = [
        ("泛素依赖蛋白分解过程", "GO:BP", 2e-12, 0.35),
        ("应激响应", "GO:BP", 4e-8, 0.28),
        ("蛋白质折叠", "GO:BP", 1e-5, 0.22),
        ("植物激素信号", "KEGG", 6e-4, 0.18),
        ("转录调控", "GO:MF", 2e-3, 0.15),
    ]
    out = []
    n = max(1, len(gene_ids))
    for i, (term, src, p, ratio) in enumerate(base_terms):
        out.append(
            {
                "term": term,
                "source": src,
                "pvalue": float(p) * (1.0 + i * 0.15),
                "gene_ratio": min(0.9, ratio + n * 0.02),
                "gene_count": min(n, 5 + i),
                "category": src,
            }
        )
    note = (
        "当前为演示富集气泡（基于基因集规模缩放）。"
        "接入 WebGestalt REST / topGO 时可将下方请求改为服务端调用并替换此数据。"
    )
    return out, note


def try_webgestalt_placeholder(gene_ids: list[str]) -> dict[str, Any] | None:
    """预留：可在此实现 urllib 请求 https://rest.webgestalt.org 等接口。"""
    return None

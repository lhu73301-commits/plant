"""
跨物种比较（基于本地 ubox_genes）：直系同源推断、亚家族规模、简化共线性连线数据、序列片段一致性。
同源关系由基因命名规则启发式推断（非 OrthoMCL 级别）；页面需标注「参考性推断」。
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any


UBOX_FAMILY_RE = re.compile(r"PUB\d+", re.I)
GENERIC_GENE_RE = re.compile(r"\b([A-Z]{2,10}\d+[A-Z]?\d*)\b")


def _missing_text(val: object) -> bool:
    if val is None:
        return True
    s = str(val).strip().lower()
    return s in {"", "unknown", "n/a", "?", "none"}


def subfamily_key(gene_name: str | None, gene_id: str | None) -> str:
    text = " ".join(filter(None, [gene_name or "", gene_id or ""]))
    m = UBOX_FAMILY_RE.search(text)
    if m:
        return m.group(0).upper()
    m2 = GENERIC_GENE_RE.search((gene_name or "").upper())
    if m2:
        return m2.group(1).upper()
    gn = (gene_name or "").strip()
    if gn:
        return gn.split()[0].upper()[:32]
    return (gene_id or "UNKN").upper()[:32]


def _parse_chr_order(ch: str | None) -> tuple[int, str]:
    if _missing_text(ch):
        return (999, "")
    s = str(ch).strip()
    m = re.search(r"(\d+)", s)
    num = int(m.group(1)) if m else 999
    return (num, s)


def build_cross_species_payload(rows: list[dict], species_order: list[str]) -> dict[str, Any]:
    """
    rows: list of dicts with keys gene_id, gene_name, species, chromosome, start_pos, protein_length, protein_sequence, description
    species_order: 2–3 species names in user-selected order
    """
    sp_set = set(species_order)
    genes: list[dict[str, Any]] = []
    for r in rows:
        sp = r.get("species") or ""
        if sp not in sp_set:
            continue
        gname = r.get("gene_name")
        gid = r.get("gene_id") or ""
        fk = subfamily_key(gname, gid)
        seq = r.get("protein_sequence") or ""
        if isinstance(seq, str) and len(seq) > 2000:
            seq = seq[:2000]
        chr_key = _parse_chr_order(r.get("chromosome"))
        start = r.get("start_pos")
        try:
            start_i = int(start) if start is not None else 10**12
        except (TypeError, ValueError):
            start_i = 10**12
        genes.append(
            {
                "gene_id": gid,
                "gene_name": gname or "",
                "species": sp,
                "chromosome": r.get("chromosome") or "",
                "chr_sort": chr_key[0],
                "chr_label": chr_key[1] or str(r.get("chromosome") or ""),
                "start_pos": start_i,
                "subfamily": fk,
                "protein_length": r.get("protein_length"),
                "has_protein": bool(seq and len(seq) >= 20),
                "sequence": seq if seq else "",
                "description": (r.get("description") or "")[:240],
            }
        )

    genes.sort(key=lambda g: (species_order.index(g["species"]), g["chr_sort"], g["chr_label"], g["start_pos"], g["gene_id"]))

    # --- 每个物种×亚家族选一条代表（染色体位置优先）用于同源表与连线 ---
    rep: dict[tuple[str, str], dict] = {}
    for g in genes:
        key = (g["species"], g["subfamily"])
        if key not in rep or g["start_pos"] < rep[key]["start_pos"]:
            rep[key] = g

    # 亚家族在多物种出现 → 潜在同源组
    sf_by_sp: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for g in genes:
        sf_by_sp[g["species"]][g["subfamily"]].append(g)

    ortholog_groups: list[dict[str, Any]] = []
    all_sf = set()
    for g in genes:
        all_sf.add(g["subfamily"])

    for sf in sorted(all_sf):
        members = []
        for sp in species_order:
            if sf in sf_by_sp[sp]:
                chosen = min(sf_by_sp[sp][sf], key=lambda x: (x["start_pos"], x["gene_id"]))
                members.append(
                    {
                        "species": sp,
                        "gene_id": chosen["gene_id"],
                        "gene_name": chosen["gene_name"],
                        "chromosome": chosen["chromosome"],
                        "start_pos": chosen["start_pos"],
                        "protein_length": chosen["protein_length"],
                    }
                )
        if len(members) >= 2:
            ortholog_groups.append({"subfamily": sf, "members": members})

    # --- 共线性连线：相邻物种对之间，同亚家族代表 ---
    synteny_links: list[dict[str, Any]] = []
    for i in range(len(species_order) - 1):
        sp_a, sp_b = species_order[i], species_order[i + 1]
        for og in ortholog_groups:
            ma = next((m for m in og["members"] if m["species"] == sp_a), None)
            mb = next((m for m in og["members"] if m["species"] == sp_b), None)
            if ma and mb:
                synteny_links.append(
                    {
                        "pair_index": i,
                        "subfamily": og["subfamily"],
                        "from": {"species": sp_a, "gene_id": ma["gene_id"], "gene_name": ma["gene_name"], "chr": ma["chromosome"]},
                        "to": {"species": sp_b, "gene_id": mb["gene_id"], "gene_name": mb["gene_name"], "chr": mb["chromosome"]},
                    }
                )

    # --- 亚家族扩张/收缩：按物种基因数相对均值 ---
    counts_sf_sp: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for g in genes:
        counts_sf_sp[g["subfamily"]][g["species"]] += 1

    family_trends: list[dict[str, Any]] = []
    for sf, cdict in sorted(counts_sf_sp.items()):
        vals = [cdict.get(sp, 0) for sp in species_order]
        if sum(vals) < 2:
            continue
        mx = max(vals)
        mean_v = sum(vals) / max(len([v for v in vals if v > 0]), 1)
        if mean_v < 0.01:
            mean_v = 0.01
        per_sp: dict[str, Any] = {}
        highlights: list[str] = []
        for sp, v in zip(species_order, vals):
            ratio = v / mean_v if mean_v else 0.0
            tag = "stable"
            if v >= 2 and ratio >= 1.45:
                tag = "expanded"
                highlights.append(sp)
            elif mx >= 2 and v == 0:
                tag = "contracted"
                highlights.append(sp)
            elif mx >= 4 and v >= 1 and ratio <= 0.42:
                tag = "contracted"
                highlights.append(sp)
            per_sp[sp] = {"count": v, "ratio_vs_mean": round(ratio, 3), "tag": tag}
        family_trends.append(
            {
                "subfamily": sf,
                "per_species": per_sp,
                "highlight_species": list(dict.fromkeys(highlights)),
            }
        )

    family_trends.sort(key=lambda x: -max(p["count"] for p in x["per_species"].values()))

    # --- 结构域/序列保守性：截取前 120 aa，与物种顺序中第一个有序列者为参考比对 ---
    domain_blocks: list[dict[str, Any]] = []
    window = 120
    for og in ortholog_groups[:80]:
        sf = og["subfamily"]
        seq_map: dict[str, str] = {}
        for m in og["members"]:
            gfull = next((x for x in genes if x["gene_id"] == m["gene_id"]), None)
            if gfull and gfull["sequence"]:
                seq_map[m["species"]] = gfull["sequence"][:window].upper()
        if len(seq_map) < 2:
            continue
        ref_sp = next((s for s in species_order if s in seq_map), None)
        if not ref_sp:
            continue
        ref_seq = seq_map[ref_sp]
        rows = []
        for sp in species_order:
            if sp not in seq_map:
                rows.append({"species": sp, "gene_id": "", "fragment": "", "identity_pct": None, "match_bar": ""})
                continue
            q = seq_map[sp]
            ident, bar = _pairwise_identity_bar(ref_seq, q)
            gid = next((x["gene_id"] for x in og["members"] if x["species"] == sp), "")
            rows.append(
                {
                    "species": sp,
                    "gene_id": gid,
                    "fragment": q,
                    "identity_pct": ident,
                    "match_bar": bar,
                }
            )
        domain_blocks.append({"subfamily": sf, "reference_species": ref_sp, "window_aa": len(ref_seq), "rows": rows})

    # --- 圈图：完整排序索引用于连线角度；节点绘制取前若干条减轻 DOM ---
    MAX_DOT_GENES = 340
    genes_circle_full: dict[str, list[dict[str, Any]]] = {sp: [] for sp in species_order}
    for g in genes:
        sp = g["species"]
        ii = len(genes_circle_full[sp])
        genes_circle_full[sp].append(
            {
                "i": ii,
                "gene_id": g["gene_id"],
                "gene_name": g["gene_name"],
                "subfamily": g["subfamily"],
                "chromosome": g["chromosome"],
                "start_pos": g["start_pos"],
            }
        )

    species_gene_counts = {sp: len(genes_circle_full[sp]) for sp in species_order}
    genes_for_circle: dict[str, list[dict[str, Any]]] = {
        sp: genes_circle_full[sp][:MAX_DOT_GENES] for sp in species_order
    }

    circle_links: list[dict[str, Any]] = []
    for link in synteny_links:
        sp_a = link["from"]["species"]
        sp_b = link["to"]["species"]
        ia = next((x["i"] for x in genes_circle_full[sp_a] if x["gene_id"] == link["from"]["gene_id"]), None)
        ib = next((x["i"] for x in genes_circle_full[sp_b] if x["gene_id"] == link["to"]["gene_id"]), None)
        na = len(genes_circle_full[sp_a]) or 1
        nb = len(genes_circle_full[sp_b]) or 1
        if ia is not None and ib is not None:
            circle_links.append(
                {
                    "pair_index": link["pair_index"],
                    "subfamily": link["subfamily"],
                    "a": {"species": sp_a, "index": ia, "n": na, "gene_id": link["from"]["gene_id"]},
                    "b": {"species": sp_b, "index": ib, "n": nb, "gene_id": link["to"]["gene_id"]},
                }
            )

    return {
        "species_order": species_order,
        "genes_total": len(genes),
        "species_gene_counts": species_gene_counts,
        "genes_on_circle_note": f"圆周角度按该物种全部 U-box 条目排序；为性能仅绘制前 {MAX_DOT_GENES} 个基因位点，连线仍基于完整排序索引。",
        "genes_for_circle": genes_for_circle,
        "circle_links": circle_links[:500],
        "ortholog_groups": ortholog_groups[:250],
        "synteny_links": synteny_links[:500],
        "family_trends": family_trends[:120],
        "domain_blocks": domain_blocks[:50],
        "disclaimer": "同源关系由本地基因命名亚家族（如 PUB 编号）启发式推断，仅供参考；正式发表请结合 OrthoMCL、gene phylogeny 与实验验证。",
    }


def _pairwise_identity_bar(ref: str, query: str) -> tuple[float, str]:
    if not ref or not query:
        return (0.0, "")
    L = min(len(ref), len(query))
    matches = sum(1 for i in range(L) if ref[i] == query[i])
    ident = round(100.0 * matches / L, 1)
    bar = "".join("*" if ref[i] == query[i] else "." for i in range(L))
    return (ident, bar)

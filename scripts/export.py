"""Write every output: graph.json/html/graphml via graphify, the report, ledgers and the review queue."""
from __future__ import annotations

import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx

import pdftext

VIZ_LIMIT = 5000  # graphify's viewer switches to an aggregated view above this many nodes


def _write(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _jsonl(path: Path, rows: list[dict]) -> None:
    _write(path, "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows))


def build_graph(nodes: dict, edges: list[dict]) -> nx.DiGraph:
    G = nx.DiGraph()
    for nid in sorted(nodes):
        n = nodes[nid]
        attrs = {k: v for k, v in n.items() if k not in ("id", "member_keys", "doc_keys") and v not in (None, [], "")}
        attrs.update(label=n["label"], file_type="paper" if n["in_corpus"] else "cited",
                     source_file=n["files"][0] if n["files"] else "", in_corpus=n["in_corpus"])
        G.add_node(nid, **attrs)
    for e in edges:
        G.add_edge(e["source"], e["target"], **{k: v for k, v in e.items() if k not in ("source", "target")})
    return G


def communities_sig(communities: dict) -> str:
    blob = json.dumps({str(k): sorted(v) for k, v in sorted(communities.items())}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def write_graph(out: Path, G: nx.DiGraph, labels_file: Path) -> tuple[dict, dict]:
    from graphify.cluster import cluster, label_communities_by_hub
    from graphify.export import to_graphml, to_html, to_json

    communities = cluster(G) if G.number_of_nodes() else {}
    sig = communities_sig(communities)
    labels = label_communities_by_hub(G, communities) if communities else {}
    if labels_file.exists():
        saved = json.loads(labels_file.read_text(encoding="utf-8"))
        if saved.get("signature") == sig:  # names chosen for exactly these clusters
            labels.update({int(k): v for k, v in saved.get("labels", {}).items()})
    _write(out / "communities.json", json.dumps({"signature": sig, "communities": {str(k): sorted(v) for k, v in sorted(communities.items())},
                                                  "labels": {str(k): v for k, v in sorted(labels.items())}}, indent=1, ensure_ascii=False))
    to_json(G, communities, str(out / "graph.json"), force=True, community_labels=labels)
    view = G
    if G.number_of_nodes() > VIZ_LIMIT:
        keep = [n for n, d in G.nodes(data=True) if d.get("in_corpus") or G.in_degree(n) >= 2]
        view = G.subgraph(keep).copy()
    vcomm = {c: [n for n in m if n in view] for c, m in communities.items()}
    vcomm = {c: m for c, m in vcomm.items() if m}
    if view.number_of_nodes():
        to_html(view, vcomm, str(out / "graph.html"), community_labels=labels, node_limit=VIZ_LIMIT)
        to_graphml(G, communities, str(out / "graph.graphml"))
    return communities, labels


def _cell(s, n: int = 90) -> str:
    s = str(s if s is not None else "").replace("|", "\\|").replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def write_report(out: Path, ctx: dict) -> None:
    nodes, edges, docs, refs = ctx["nodes"], ctx["edges"], ctx["docs"], ctx["refs"]
    G, communities, labels = ctx["G"], ctx["communities"], ctx["labels"]
    corpus = [n for n in nodes.values() if n["in_corpus"]]
    st = Counter(r["status"] for r in refs)
    L = ["# Citation graph report", ""]
    L += ["## Summary", "",
          f"- Files scanned: {ctx['n_files']} ({len(ctx['skipped'])} skipped, {ctx['n_dupes']} duplicate copies)",
          f"- Folder documents: {len(docs)} → {len(corpus)} nodes",
          f"- Reference entries found: {len(refs)} = resolved {st['resolved']} + in review {st['review']} + unparseable {st['unparseable']}",
          f"- Nodes: {len(nodes)} ({len(corpus)} in folder, {len(nodes) - len(corpus)} cited works not in folder)",
          f"- Citation edges: {len(edges)} ({sum(1 for e in edges if nodes[e['target']]['in_corpus'])} between folder documents)",
          f"- Open review items: {len(ctx['review'])}; decisions applied: {ctx['n_decisions']}", ""]
    L += ["## Health checks", ""]
    problems = []
    for d in docs:
        for s in d.get("sections", []):
            c = s["checks"]
            if c.get("gaps"):
                problems.append(f"{d['label']}: numbering gaps {c['gaps']} in list '{s['heading']}' (missed or merged entries?)")
            if pdftext.order_suspicious(c, len(s["entries"])):
                problems.append(f"{d['label']}: {c['order_inversions']} alphabetical-order breaks in an author-year list (reading order?)")
            if s.get("inferred"):
                problems.append(f"{d['label']}: reference list found without a heading (pages {s['pages']})")
            for t in s.get("dropped", []):
                problems.append(f"{d['label']}: text inside the reference section that is not an entry: {_cell(t, 120)}")
        if d["status"] != "ok":
            problems.append(f"{d['label']}: status **{d['status']}** ({'; '.join(d.get('notes', [])) or 'see review queue'})")
        if d["identity"].get("confidence") in ("low", "none"):
            problems.append(f"{d['label']}: low-confidence identity ({'; '.join(d['identity'].get('notes', [])) or 'title unclear'})")
    for w in ctx["warnings"]:
        problems.append(w)
    for d in ctx.get("stale", []):
        problems.append(f"decision no longer applies (its entries changed): {d.get('kind')} {d.get('a')} / {d.get('b')}: {d.get('reason')}")
    for a, b in ctx["doi_typos"]:
        problems.append(f"possible identifier typo: `{a}` and `{b}` look identical but carry different DOIs/arXiv IDs (kept apart)")
    L += [f"- {p}" for p in problems] or ["- All checks passed."]
    L += ["", "## Folder documents", "",
          "| Document | File | Identity | Entries | Resolved | Unparseable | Cited by (folder) |", "|---|---|---|---|---|---|---|"]
    per_doc = defaultdict(Counter)
    for r in refs:
        per_doc[r["citing"]][r["status"]] += 1
    for d in sorted(docs, key=lambda d: d["label"].lower()):
        nid = ctx["of"][d["key"]]
        citers = sorted({nodes[e["source"]]["label"] for e in edges if e["target"] == nid and e["source"] != nid})
        c = per_doc[d["key"]]
        L.append(f"| {_cell(d['label'], 70)} | {_cell(', '.join(d['paths']), 50)} | {d['identity'].get('confidence')} | "
                 f"{sum(c.values())} | {c['resolved']} | {c['unparseable']} | {len(citers)}: {_cell('; '.join(citers), 120)} |")
    indeg = Counter(e["target"] for e in edges if e["source"] != e["target"])
    L += ["", "## Most cited works", "", "| Cited by | Work | Year | In folder |", "|---|---|---|---|"]
    for nid, k in sorted(indeg.items(), key=lambda x: (-x[1], x[0]))[:25]:
        n = nodes[nid]
        L.append(f"| {k} | {_cell(n['label'])} | {n.get('year') or ''} | {'yes' if n['in_corpus'] else ''} |")
    in_ids = {n["id"] for n in corpus}
    orphans = [n for n in corpus if not any((e["source"] == n["id"] and e["target"] in in_ids and e["target"] != n["id"]) or
                                            (e["target"] == n["id"] and e["source"] in in_ids and e["source"] != n["id"]) for e in edges)]
    L += ["", "## Folder documents with no citation link to another folder document", ""]
    L += [f"- {_cell(n['label'], 120)}" for n in sorted(orphans, key=lambda n: n["label"].lower())] or ["- None."]
    L += ["", "## Communities", ""]
    for cid in sorted(communities, key=lambda c: (-len(communities[c]), c))[:30]:
        L.append(f"- **{labels.get(cid, f'Community {cid}')}**: {len(communities[cid])} works")
    selfloops = [e for e in edges if e["source"] == e["target"]]
    if selfloops:
        L += ["", "## Self-citations of the same work (usually a preprint merged with its published version)", ""]
        L += [f"- {_cell(nodes[e['source']]['label'])}: {_cell(e['evidence'][0]['raw'], 140)}" for e in selfloops]
    L += ["", "## Review queue", "", f"{len(ctx['review'])} open item(s); details in `review_queue.md`.", ""]
    unp = [r for r in refs if r["status"] == "unparseable"]
    L += ["## Unparseable reference entries (kept, not linked)", ""]
    L += [f"- {_cell(r['file'], 40)} p.{r['page']} [{r['n'] or '-'}]: {_cell(r['raw'], 200)}" for r in unp] or ["- None."]
    L += ["", "## Skipped files", ""]
    L += [f"- {_cell(p, 100)}: {why}" for p, why in ctx["skipped"]] or ["- None."]
    L += ["", "Files: `graph.json` (graphify format), `graph.html`, `graph.graphml`, `references.jsonl` (every entry and "
          "its fate), `merge_log.jsonl` (every merge and why), `review_queue.md/.json`, `decisions.json`.", ""]
    _write(out / "CITATION_REPORT.md", "\n".join(L))


def write_review(out: Path, items: list[dict]) -> None:
    _write(out / "review_queue.json", json.dumps(items, indent=1, ensure_ascii=False, sort_keys=True))
    L = ["# Review queue", "", "Each item defaults to the safe outcome shown. Decide with "
         "`citegraph.py decide <folder> --json '<decision>'` (see references/review-guide.md).", ""]
    for it in items:
        L.append(f"## {it['id']} · {it['kind']}")
        if it["kind"] == "pair":
            L += [f"- reason: {it['reason']}", f"- default: {it['default']}",
                  f"- A `{it['a']}` → node `{it['a_node']}` ({it['a_group_size']} entries{', IN FOLDER' if it['a_in_corpus'] else ''})",
                  f"  > {_cell(it['a_text'], 400)}",
                  f"- B `{it['b']}` → node `{it['b_node']}` ({it['b_group_size']} entries{', IN FOLDER' if it['b_in_corpus'] else ''})",
                  f"  > {_cell(it['b_text'], 400)}",
                  f"- evidence: `{json.dumps(it['evidence'], ensure_ascii=False, sort_keys=True)}`"]
        elif it["kind"] == "identity":
            L += [f"- doc `{it['doc']}` file {it['file']}", f"- found: `{json.dumps(it['found'], ensure_ascii=False, sort_keys=True)}`",
                  "- first page lines:"] + [f"  - {_cell(x, 160)}" for x in it["page1"]]
        else:
            L += [f"- doc `{it['doc']}` file {it['file']} status {it['status']}", f"- problem: {it['reason']}"]
            L += [f"  - p.{c['page']}: {_cell(c['text'], 120)}" for c in it.get("candidates", [])]
        L.append("")
    _write(out / "review_queue.md", "\n".join(L))

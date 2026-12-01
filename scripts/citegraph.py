#!/usr/bin/env python3
"""citegraph: a citation graph built only from the reference lists of the PDFs in a folder.

  citegraph.py build  <folder> [--ocr] [--online] [--workers N]
  citegraph.py decide <folder> --json '<decision object or list>'
  citegraph.py label  <folder> --json '{"<community id>": "<name>", ...}'

Outputs go to <folder>/citegraph-out/. See SKILL.md and references/ for the workflow.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import export  # noqa: E402
import pdftext  # noqa: E402
import refparse as rp  # noqa: E402
import resolve as rs  # noqa: E402

OUT = "citegraph-out"
FIELDS = ("title", "title_how", "surname", "year", "year_suffix", "doi", "arxiv", "isbns", "pmid", "venue", "volume",
          "page", "types", "markers", "part", "edition")
PAIR_KINDS, DOC_KINDS = ("same", "different"), ("identity", "ref_pages", "no_bibliography")


# ---------------------------------------------------------------- files and cache

def discover(root: Path) -> list[Path]:
    files = []
    for dirpath, dirnames, filenames in os.walk(root):  # does not follow directory symlinks
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != OUT)
        files += [Path(dirpath) / f for f in sorted(filenames) if not f.startswith(".") and (Path(dirpath) / f).is_file()]
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_pdf(p: Path) -> bool:
    with open(p, "rb") as f:
        return b"%PDF-" in f.read(1024)


def _cache_path(cache: Path, sha: str, ocr: bool) -> Path:
    return cache / f"{sha}{'.ocr' if ocr else ''}.json"


def _cached(cache: Path, sha: str, ocr: bool) -> bool:
    p = _cache_path(cache, sha, ocr)
    if not p.exists():
        return False
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("v") == pdftext.EXTRACTOR_VERSION
    except (OSError, ValueError):
        return False


def _extract(args: tuple) -> tuple[str, dict]:
    sha, path, ocr = args
    return sha, pdftext.extract_raw(path, ocr)


def run_extract(root: Path, by_sha: dict, shas: list[str], cache: Path, ocr: bool, workers: int | None) -> None:
    if not shas:
        return
    jobs = [(s, str(root / by_sha[s][0]), ocr) for s in shas]
    n = workers or min(len(jobs), os.cpu_count() or 1)
    if n <= 1:
        results = map(_extract, jobs)
    else:
        pool = ProcessPoolExecutor(max_workers=n)
        results = pool.map(_extract, jobs)
    for sha, raw in results:
        export._write(_cache_path(cache, sha, ocr), json.dumps(raw, ensure_ascii=False))
    if n > 1:
        pool.shutdown()


# ---------------------------------------------------------------- decisions

def load_decisions(out: Path) -> list[dict]:
    p = out / "decisions.json"
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("decisions", []) if isinstance(data, dict) else []


def split_decisions(decisions: list[dict]) -> tuple[dict, list[dict]]:
    """Per-document overrides and pair decisions. A user decision always beats a model decision."""
    per_doc: dict = {}
    pairs: dict = {}
    for d in decisions:
        if d.get("kind") in DOC_KINDS:
            slot = per_doc.setdefault(d["doc"], {})
            if slot.get("_by", {}).get(d["kind"]) == "user" and d.get("by") != "user":
                continue
            slot[d["kind"]] = d.get("fields") if d["kind"] == "identity" else d.get("pages", True)
            slot.setdefault("_by", {})[d["kind"]] = d.get("by")
        elif d.get("kind") in PAIR_KINDS:
            key = tuple(sorted((d["a"], d["b"])))
            if pairs.get(key, {}).get("by") == "user" and d.get("by") != "user":
                continue
            pairs[key] = d
    return per_doc, list(pairs.values())


def decide(folder: str, payload) -> int:
    out = Path(folder).resolve() / OUT
    keys_file = out / ".keys.json"
    if not keys_file.exists():
        print("error: run `build` first", file=sys.stderr)
        return 2
    keys = json.loads(keys_file.read_text(encoding="utf-8"))
    refs, docs = set(keys["refs"]), keys["docs"]
    items = payload if isinstance(payload, list) else [payload]
    errors, new = [], []
    for i, d in enumerate(items):
        where = f"decision {i + 1}"
        if not isinstance(d, dict):
            errors.append(f"{where}: must be an object")
            continue
        kind, by, reason = d.get("kind"), d.get("by", "model"), str(d.get("reason") or "").strip()
        if kind not in PAIR_KINDS + DOC_KINDS:
            errors.append(f"{where}: kind must be one of {PAIR_KINDS + DOC_KINDS}")
            continue
        if by not in ("model", "user") or not reason:
            errors.append(f"{where}: needs by=model|user and a non-empty reason")
            continue
        rec = {"kind": kind, "by": by, "reason": reason}
        if kind in PAIR_KINDS:
            a, b = d.get("a"), d.get("b")
            if a == b or a not in refs | set(docs) or b not in refs | set(docs):
                errors.append(f"{where}: a and b must be two different keys from the last build")
                continue
            rec.update(a=a, b=b)
        else:
            doc = d.get("doc")
            if doc not in docs:
                errors.append(f"{where}: unknown doc key {doc!r}")
                continue
            rec["doc"] = doc
            if kind == "identity":
                f = d.get("fields") or {}
                allowed = {"title": str, "first_author": str, "year": int, "doi": str, "arxiv": str, "venue": str,
                           "volume": str, "page": str}
                bad = [k for k, v in f.items() if k not in allowed or not isinstance(v, allowed[k])]
                if bad or not f.get("title"):
                    errors.append(f"{where}: identity needs fields.title, only {sorted(allowed)}, right types")
                    continue
                rec["fields"] = f
            elif kind == "ref_pages":
                pages = d.get("pages")
                ok = isinstance(pages, list) and pages and all(
                    isinstance(r, list) and len(r) == 2 and all(isinstance(x, int) for x in r)
                    and 1 <= r[0] <= r[1] <= docs[doc] for r in pages)
                if not ok:
                    errors.append(f"{where}: pages must be [[first, last], ...] within 1..{docs[doc]}")
                    continue
                rec["pages"] = pages
        new.append(rec)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 2

    def target(d):
        return (d["kind"] in PAIR_KINDS,
                tuple(sorted((d["a"], d["b"]))) if d["kind"] in PAIR_KINDS else (d["doc"], d["kind"]))

    kept, skipped = list(load_decisions(out)), 0
    for d in new:
        if d["by"] != "user" and any(e["by"] == "user" and target(e) == target(d) for e in kept):
            skipped += 1
            continue
        kept = [e for e in kept if target(e) != target(d)] + [d]
    export._write(out / "decisions.json", json.dumps({"decisions": kept}, indent=1, ensure_ascii=False))
    print(f"saved {len(new) - skipped} decision(s)" + (f"; {skipped} skipped (a user decision exists)" if skipped else "")
          + ". Run `build` again to apply.")
    return 0


# ---------------------------------------------------------------- online identity check (opt-in)

def _fetch(cache: Path, name: str, url: str, delay: float) -> dict:
    cache.mkdir(parents=True, exist_ok=True)
    p = cache / f"{name}.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    import urllib.request
    mail = os.environ.get("CITEGRAPH_MAILTO")  # never sent unless the user sets it
    ua = "citegraph/0.1" + (f" (mailto:{mail})" if mail else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ua}), timeout=20) as r:
            body = r.read().decode("utf-8", "replace")
    except Exception as e:  # network problems never stop the build
        return {"error": f"{type(e).__name__}: {e}"[:200]}
    finally:
        time.sleep(delay)
    data = {"body": body}
    export._write(p, json.dumps(data, ensure_ascii=False))
    return data


def verify_online(ident: dict, cache: Path) -> None:
    """Confirm a folder document's identity from its DOI (Crossref) or arXiv ID. Never a fuzzy search."""
    from urllib.parse import quote
    if ident.get("confidence") == "decided":
        return
    found = None
    if ident.get("doi"):
        d = _fetch(cache, "crossref_" + rs._h(ident["doi"], 16),
                   "https://api.crossref.org/works/" + quote(ident["doi"], safe="/"), 0.2)
        if "body" in d:
            try:
                m = json.loads(d["body"])["message"]
                found = {"title": re.sub(r"<[^>]+>", "", (m.get("title") or [""])[0]).strip() or None,
                         "first_author": ((m.get("author") or [{}])[0]).get("family"),
                         "year": ((m.get("issued") or {}).get("date-parts") or [[None]])[0][0],
                         "venue": (m.get("container-title") or [None])[0], "volume": m.get("volume"),
                         "page": (m.get("page") or "").split("-")[0] or None, "source": "Crossref"}
            except (ValueError, KeyError, IndexError, TypeError):
                pass
    elif ident.get("arxiv"):
        d = _fetch(cache, "arxiv_" + rs._h(ident["arxiv"], 16),
                   "https://export.arxiv.org/api/query?id_list=" + quote(ident["arxiv"]), 3.0)
        if "body" in d:
            t = re.search(r"<entry>.*?<title>(.*?)</title>", d["body"], re.S)
            a = re.search(r"<entry>.*?<author>\s*<name>(.*?)</name>", d["body"], re.S)
            y = re.search(r"<entry>.*?<published>(\d{4})", d["body"], re.S)
            if t:
                found = {"title": re.sub(r"\s+", " ", t.group(1)).strip(),
                         "first_author": a.group(1).split()[-1] if a else None,
                         "year": int(y.group(1)) if y else None, "source": "arXiv"}
    if not found or not found.get("title"):
        ident["notes"].append("online check unavailable")
        return
    local = ident.get("title")
    if local and rs.fuzz.ratio(rp.compact(local), rp.compact(found["title"])) < 85:
        ident["notes"].append(f"{found['source']} says this identifier is '{found['title'][:100]}', not the page-1 title")
        ident["confidence"] = "low"
        return
    for k, v in found.items():
        if k != "source" and v:
            ident[k] = v
    ident["confidence"] = "high"
    ident["notes"].append(f"identity confirmed by {found['source']}")


# ---------------------------------------------------------------- build

def build(folder: str, ocr: bool = False, online: bool = False, workers: int | None = None) -> int:
    root = Path(folder).resolve()
    if not root.is_dir():
        print(f"error: {folder} is not a folder", file=sys.stderr)
        return 2
    out = root / OUT
    cache = out / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    skipped, by_sha, n_files = [], {}, 0
    for p in discover(root):
        n_files += 1
        rel = p.relative_to(root).as_posix()
        try:
            if not is_pdf(p):
                skipped.append((rel, "not a PDF"))
                continue
            by_sha.setdefault(sha256_file(p), []).append(rel)
        except OSError as e:
            skipped.append((rel, f"unreadable: {e}"))
    if not by_sha:
        print(f"No PDF files found in {root}.")
        return 1
    run_extract(root, by_sha, [s for s in sorted(by_sha) if not _cached(cache, s, False)], cache, False, workers)
    raws = {s: json.loads(_cache_path(cache, s, False).read_text(encoding="utf-8")) for s in sorted(by_sha)}
    if ocr:
        need = [s for s in sorted(by_sha)
                if any(p["img"] and sum(len(l[7]) for l in p["lines"]) < 20 for p in raws[s]["pages"])]
        run_extract(root, by_sha, [s for s in need if not _cached(cache, s, True)], cache, True, workers)
        for s in need:
            raws[s] = json.loads(_cache_path(cache, s, True).read_text(encoding="utf-8"))
    decisions = load_decisions(out)
    per_doc, pair_dec = split_decisions(decisions)
    docs = [pdftext.analyze(raws[s], s, by_sha[s], per_doc.get("doc:" + s[:12])) for s in sorted(by_sha)]
    if online:
        for d in docs:
            verify_online(d["identity"], cache / "online")
    for d in docs:
        d["label"] = d["identity"].get("title") or d["paths"][0]

    recs, refs = [], []
    for d in docs:
        recs.append(rs.doc_rec(d["key"], d["identity"]))
        seen = Counter()
        for sec in d["sections"]:
            for e in sec["entries"]:
                f = rp.parse_reference(e["text"])
                base = d["key"][4:] + ":" + rs._h(rp.compact(f["text"]) or f["text"], 12)
                seen[base] += 1
                key = base if seen[base] == 1 else f"{base}#{seen[base]}"
                refs.append({"ref_key": key, "citing": d["key"], "file": d["paths"][0], "list_id": sec["list_id"],
                             "page": e["page"], "n": e["n"], "raw": f["text"], "flags": e["flags"],
                             "fields": {k: f[k] for k in FIELDS},
                             "status": "resolved" if f["parseable"] else "unparseable"})
                if f["parseable"]:
                    recs.append(rs.ref_rec(key, d["key"], sec["list_id"], f))
    res = rs.Resolver(recs, pair_dec)
    res.run()
    idents = {d["key"]: d["identity"] for d in docs}
    nodes, of = rs.build_nodes(res, idents)
    review_keys = {k for p in res.review for k in p}

    emap: dict = {}
    for row in refs:
        if row["status"] == "unparseable":
            continue
        k = row["ref_key"]
        m = res.method.get(k, {"method": "new", "score": 1.0, "decided_by": None})
        row.update(node=of[k], method=m["method"], score=min(m["score"], 1.0), decided_by=m["decided_by"])
        if k in review_keys:
            row["status"] = "review"
        src, tgt = of[row["citing"]], of[k]
        e = emap.setdefault((src, tgt), {"source": src, "target": tgt, "relation": "cites", "citing": row["citing"],
                                         "evidence": []})
        e["evidence"].append({"ref_key": k, "raw": row["raw"], "page": row["page"], "n": row["n"],
                              "method": row["method"], "score": row["score"], "status": row["status"]})
    doc_file = {d["key"]: d["paths"][0] for d in docs}
    edges = []
    for (src, tgt), e in sorted(emap.items()):
        ev = e.pop("evidence")
        citing = e.pop("citing")
        if any(x["status"] == "review" for x in ev):
            conf, score = "AMBIGUOUS", 0.2
        elif any(res.method.get(x["ref_key"], {}).get("decided_by") for x in ev):
            conf, score = "INFERRED", 0.85
        else:
            conf, score = "EXTRACTED", round(max(x["score"] for x in ev), 3)
        edges.append(dict(e, evidence=ev, confidence=conf, confidence_score=score, weight=1.0,
                          source_file=doc_file[citing],
                          source_location="; ".join(f"p.{x['page']} [{x['n'] or '-'}]" for x in ev)))

    # invariants: never silently drop or misplace anything
    problems = []
    st = Counter(r["status"] for r in refs)
    for d in docs:
        if d["key"] not in of:
            problems.append(f"folder document {d['key']} has no node")
    ref_keys = {r["ref_key"] for r in refs}
    if len(ref_keys) != len(refs):
        problems.append("duplicate reference keys")
    if any(x["ref_key"] not in ref_keys for e in edges for x in e["evidence"]):
        problems.append("an edge has evidence missing from the ledger")
    if sum(len(e["evidence"]) for e in edges) != st["resolved"] + st["review"]:
        problems.append("edge evidence does not cover every parsed entry exactly once")
    for n in nodes.values():
        if len({d for d in n["doi"] if not rp.is_preprint_doi(d)}) > 1:
            problems.append(f"node {n['id']} holds two DOIs")
    if problems:
        print("ABORTED, nothing written:\n- " + "\n- ".join(problems), file=sys.stderr)
        return 3

    G = export.build_graph(nodes, edges)
    communities, labels = export.write_graph(out, G, out / "labels.json")
    text_of = {r["ref_key"]: r["raw"] for r in refs}
    text_of.update({d["key"]: f"[FOLDER DOCUMENT] {d['label']} ({d['paths'][0]})" for d in docs})
    items = []
    for (a, b), r in sorted(res.review.items()):
        items.append({"id": f"p{len(items) + 1:03d}", "kind": "pair", "a": a, "b": b, "a_node": of[a], "b_node": of[b],
                      "a_text": text_of[a], "b_text": text_of[b],
                      "a_group_size": len(nodes[of[a]]["member_keys"]), "b_group_size": len(nodes[of[b]]["member_keys"]),
                      "a_in_corpus": nodes[of[a]]["in_corpus"], "b_in_corpus": nodes[of[b]]["in_corpus"],
                      "reason": r["reason"], "evidence": r["evidence"], "default": "keep separate"})
    for d in docs:
        pages = raws[d["sha"]]["pages"]
        p1 = [rp.clean_text(l[7]) for l in (pages[0]["lines"] if pages else [])][:25]
        if d["identity"].get("confidence") in ("low", "none"):
            items.append({"id": f"i{len(items) + 1:03d}", "kind": "identity", "doc": d["key"], "file": d["paths"][0],
                          "found": {k: d["identity"].get(k) for k in ("title", "first_author", "year", "doi", "arxiv", "notes")},
                          "page1": p1 or ["(no text layer: read the PDF pages to identify it)"], "status": d["status"]})
        reasons = []
        if d["status"] in ("no_bibliography", "no_text_layer", "garbled_text", "footnote_style"):
            reasons.append(f"status {d['status']}")
        for s in d["sections"]:
            c = s["checks"]
            if c.get("gaps"):
                reasons.append(f"numbering gaps {c['gaps']}")
            if pdftext.order_suspicious(c, len(s["entries"])):
                reasons.append(f"{c['order_inversions']} alphabetical-order breaks")
            if s["inferred"] and not (c.get("style") not in (None, "unnumbered", "label") and not c.get("gaps")):
                reasons.append("reference list found without a heading")  # a gap-free numbered list checks itself
            if s["dropped"]:
                reasons.append(f"{len(s['dropped'])} text block(s) in the section are not entries")
        if reasons:
            items.append({"id": f"s{len(items) + 1:03d}", "kind": "sections", "doc": d["key"], "file": d["paths"][0],
                          "status": d["status"], "reason": "; ".join(reasons),
                          "sections": [{"heading": s["heading"], "pages": s["pages"], "entries": len(s["entries"])}
                                       for s in d["sections"]],
                          "candidates": d.get("candidates", [])})
    export.write_review(out, items)
    export._jsonl(out / "references.jsonl", refs)
    export._jsonl(out / "merge_log.jsonl", [dict(m, a_text=text_of[m["a"]], b_text=text_of[m["b"]]) for m in res.merge_log])
    n_dupes = sum(len(v) - 1 for v in by_sha.values())
    export.write_report(out, {"nodes": nodes, "edges": edges, "docs": docs, "refs": refs, "G": G,
                              "communities": communities, "labels": labels, "of": of, "review": items,
                              "skipped": skipped, "n_files": n_files, "n_dupes": n_dupes, "warnings": res.warnings,
                              "doi_typos": res.doi_typos, "n_decisions": len(decisions), "stale": res.stale_decisions})
    export._write(out / ".keys.json", json.dumps({"refs": sorted(ref_keys), "docs": {d["key"]: d["pages"] for d in docs},
                                                  "flags": {"ocr": ocr, "online": online}}, sort_keys=True))
    kinds = Counter(i["kind"] for i in items)
    corpus_edges = sum(1 for e in edges if nodes[e["target"]]["in_corpus"] and e["source"] != e["target"])
    print(f"citegraph: {len(by_sha)} PDFs ({len(skipped)} other files skipped, {n_dupes} duplicate copies) -> "
          f"{len(nodes)} nodes ({sum(n['in_corpus'] for n in nodes.values())} in folder), "
          f"{len(edges)} edges ({corpus_edges} between folder documents)")
    print(f"references: {len(refs)} = resolved {st['resolved']} + review {st['review']} + unparseable {st['unparseable']}")
    print(f"review queue: {kinds['pair']} pair, {kinds['identity']} identity, {kinds['sections']} sections "
          f"-> {out / 'review_queue.md'}")
    print(f"outputs: {out}/{{graph.json, graph.html, graph.graphml, CITATION_REPORT.md, references.jsonl, merge_log.jsonl}}")
    return 0


def label(folder: str, payload) -> int:
    out = Path(folder).resolve() / OUT
    comm = json.loads((out / "communities.json").read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or any(k not in comm["communities"] or not isinstance(v, str) for k, v in payload.items()):
        print("error: expected {\"<community id>\": \"<name>\"} with ids from communities.json", file=sys.stderr)
        return 2
    export._write(out / "labels.json", json.dumps({"signature": comm["signature"], "labels": payload}, indent=1,
                                                  ensure_ascii=False))
    flags = json.loads((out / ".keys.json").read_text(encoding="utf-8")).get("flags", {})
    return build(folder, ocr=flags.get("ocr", False), online=flags.get("online", False))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="citegraph", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="extract, resolve and write all outputs")
    b.add_argument("folder")
    b.add_argument("--ocr", action="store_true", help="OCR pages without a text layer (needs Tesseract)")
    b.add_argument("--online", action="store_true", help="confirm folder documents by DOI/arXiv ID (Crossref/arXiv)")
    b.add_argument("--workers", type=int, default=None)
    for name, hlp in (("decide", "record review decisions"), ("label", "name communities, then rebuild")):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("folder")
        s.add_argument("--json", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "build":
        return build(a.folder, a.ocr, a.online, a.workers)
    try:
        payload = json.loads(a.json)
    except ValueError as e:
        print(f"error: --json is not valid JSON: {e}", file=sys.stderr)
        return 2
    return decide(a.folder, payload) if a.cmd == "decide" else label(a.folder, payload)


if __name__ == "__main__":
    sys.exit(main())

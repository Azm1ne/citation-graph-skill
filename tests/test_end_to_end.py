"""Whole pipeline on the synthetic corpus against its hand-labelled ground truth."""
import json
import shutil
from pathlib import Path

import pytest

import citegraph
import make_corpus as mc


def _build(folder: Path) -> dict:
    assert citegraph.build(str(folder), workers=1) == 0
    out = folder / "citegraph-out"
    g = json.loads((out / "graph.json").read_text())
    refs = [json.loads(l) for l in (out / "references.jsonl").read_text().splitlines()]
    return {"g": g, "refs": refs, "out": out}


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    folder = tmp_path_factory.mktemp("corpus")
    files = mc.make(folder)
    return folder, files, _build(folder)


def _doc_nodes(g, files):
    by_file = {}
    for n in g["nodes"]:
        for f in n.get("files", []):
            by_file[f] = n["id"]
    return {k: by_file[v] for k, v in files.items()}


def test_every_folder_document_is_a_node(corpus):
    folder, files, r = corpus
    ids = _doc_nodes(r["g"], files)
    assert len(set(ids.values())) == 4
    titles = {n["id"]: n["label"] for n in r["g"]["nodes"]}
    assert titles[ids["A"]] == mc.A and titles[ids["B"]] == mc.B and titles[ids["C"]] == mc.C and titles[ids["D"]] == mc.D


def test_links_between_folder_documents_exact(corpus):
    folder, files, r = corpus
    ids = _doc_nodes(r["g"], files)
    inv = {v: k for k, v in ids.items()}
    got = {}
    for e in r["g"]["links"]:
        if e["source"] in inv and e["target"] in inv and e["source"] != e["target"]:
            got.setdefault(inv[e["source"]], set()).add(inv[e["target"]])
    assert got == mc.CITES_CORPUS


def test_external_works_merge_across_styles(corpus):
    folder, files, r = corpus
    ids = _doc_nodes(r["g"], files)
    inv = {v: k for k, v in ids.items()}
    for key, citers in mc.EXTERNAL_SAME.items():
        if key == "Einstein 1935":
            nodes = [n for n in r["g"]["nodes"] if n.get("year") == 1935]
        else:
            nodes = [n for n in r["g"]["nodes"] if n["label"] == key]
        assert len(nodes) == 1, (key, [n["label"] for n in nodes])
        sources = {inv[e["source"]] for e in r["g"]["links"] if e["target"] == nodes[0]["id"]}
        assert sources == citers, key


def test_look_alikes_stay_apart(corpus):
    folder, files, r = corpus
    for a, b in mc.MUST_DIFFER:
        na = [n["id"] for n in r["g"]["nodes"] if n["label"] == a]
        nb = [n["id"] for n in r["g"]["nodes"] if n["label"] == b]
        assert len(na) == 1 and len(nb) == 1 and na != nb


def test_every_entry_accounted_for(corpus):
    folder, files, r = corpus
    assert len(r["refs"]) == sum(len(v) for v in mc.REFS.values())
    assert all(x["status"] in ("resolved", "review", "unparseable") for x in r["refs"])
    assert all(x["node"] for x in r["refs"] if x["status"] != "unparseable")
    assert any("repeated_author" in x["flags"] for x in r["refs"])


def test_duplicates_non_pdf_and_scans_reported(corpus):
    folder, files, r = corpus
    dup = [n for n in r["g"]["nodes"] if len(n.get("files", [])) == 2]
    assert len(dup) == 1 and set(dup[0]["files"]) == {"smith2024_gnn.pdf", "copy of smith.pdf"}
    report = (r["out"] / "CITATION_REPORT.md").read_text()
    assert "notes.txt: not a PDF" in report and "no_text_layer" in report


def test_deterministic_rebuild(corpus):
    folder, files, r = corpus
    before = {p: (r["out"] / p).read_bytes() for p in ("graph.json", "references.jsonl", "merge_log.jsonl", "review_queue.json")}
    assert citegraph.build(str(folder), workers=1) == 0
    for p, b in before.items():
        assert (r["out"] / p).read_bytes() == b, p


def test_incremental_equals_fresh(tmp_path):
    inc, fresh = tmp_path / "inc", tmp_path / "fresh"
    mc.make(inc)
    _build(inc)
    extra = [f"Smith, A. (2024). {mc.A}. arXiv:2401.01234.", "Okafor, D. (2025). A brand new external work on graphs. J. New, 1, 1-2."]
    mc._paper(inc / "new.pdf", "Incremental Citation Updates in Practice", "Erin Ford", "Workshop 2025", extra, "apa", False, None)
    a = _build(inc)
    shutil.copytree(inc, fresh, ignore=shutil.ignore_patterns("citegraph-out"))
    b = _build(fresh)
    assert (a["out"] / "graph.json").read_bytes() == (b["out"] / "graph.json").read_bytes()


def test_decisions_apply_and_are_validated(tmp_path):
    folder = tmp_path / "c"
    mc.make(folder)
    r = _build(folder)
    x1 = [x for x in r["refs"] if mc.X1 in x["raw"]]
    a, b = x1[0]["ref_key"], x1[1]["ref_key"]
    assert x1[0]["node"] == x1[1]["node"]
    assert citegraph.decide(str(folder), {"kind": "different", "a": a, "b": b, "reason": ""}) == 2  # reason required
    assert citegraph.decide(str(folder), {"kind": "bogus"}) == 2
    assert citegraph.decide(str(folder), {"kind": "different", "a": a, "b": b, "by": "user", "reason": "test split"}) == 0
    r2 = _build(folder)
    nodes = {x["ref_key"]: x["node"] for x in r2["refs"]}
    assert nodes[a] != nodes[b]
    # a model decision cannot overturn a user decision
    assert citegraph.decide(str(folder), {"kind": "same", "a": a, "b": b, "by": "model", "reason": "x"}) == 0
    r3 = _build(folder)
    assert {x["ref_key"]: x["node"] for x in r3["refs"]}[a] != {x["ref_key"]: x["node"] for x in r3["refs"]}[b]

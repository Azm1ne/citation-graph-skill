"""Audit external nodes: suspicious merges (aliases disagree) and suspicious splits (near-identical labels)."""
import json, sys, itertools
import pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "scripts"))
import refparse as rp
from rapidfuzz import fuzz
D = sys.argv[1]
g = json.load(open(f"{D}/citegraph-out/graph.json"))
ext = [n for n in g["nodes"] if not n.get("in_corpus")]
multi = [n for n in ext if len(n.get("aliases", [])) > 1]
print("external nodes", len(ext), "with >1 alias", len(multi))
bad = 0
for n in multi:
    al = n["aliases"]
    ts = [rp.parse_reference(a) for a in al]
    for x, y in itertools.combinations(ts, 2):
        sx, sy = rp.surname_keys(x["surname"]), rp.surname_keys(y["surname"])
        tx, ty = x["title"] or "", y["title"] or ""
        tsim = fuzz.token_set_ratio(rp.fold(tx), rp.fold(ty)) if tx and ty else None
        if (sx and sy and not sx & sy) or (tsim is not None and tsim < 70):
            bad += 1
            print("SUSPECT MERGE", n["id"], "|", x["text"][:90], "||", y["text"][:90]); break
print("suspect merges:", bad)
lab = [(n["id"], rp.compact(n.get("title") or ""), n.get("year"), n["label"]) for n in ext if n.get("title")]
splits = 0
by = {}
for nid, c, y, l in lab:
    by.setdefault(c[:12], []).append((nid, c, y, l))
for k, grp in by.items():
    for (a, ca, ya, la), (b, cb, yb, lb) in itertools.combinations(grp, 2):
        if len(ca) > 15 and fuzz.ratio(ca, cb) >= 92:
            splits += 1
            print("POSSIBLE SPLIT", a, b, ya, yb, "|", la[:70], "||", lb[:70])
print("possible missed merges:", splits)

import json, sys, re
D = sys.argv[1]; gt = json.load(open(sys.argv[2]))
g = json.load(open(f"{D}/citegraph-out/graph.json"))
stem = {}
for n in g["nodes"]:
    for f in n.get("files", []):
        s = re.sub(r"v1$", "", f.rsplit(".", 1)[0])
        if s in ("bert copy",): s = "1810_04805"
        stem.setdefault(n["id"], s)
pred = {(stem[e["source"]], stem[e["target"]]) for e in g["links"] if e["source"] in stem and e["target"] in stem and e["source"] != e["target"]}
truth = {(a, b) for a, v in gt.items() for b in v}
print("pred", len(pred), "truth-candidates", len(truth))
print("MISSED (in text, not in graph):"); [print("  ", p) for p in sorted(truth - pred)]
print("EXTRA (in graph, not in text):"); [print("  ", p) for p in sorted(pred - truth)]

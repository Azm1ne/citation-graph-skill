---
name: citegraph
description: Build a citation graph from a folder of research PDFs (papers, preprints, books, chapters, theses, reports) using only their reference lists. One node per unique work, including works not in the folder; one directed edge per citation; the same work cited in different styles becomes one node, and look-alike works stay apart. Use this whenever the user wants a citation graph, reference graph or citation network of their PDFs, asks which papers in a folder cite each other or what the most-cited works are, wants references across papers deduplicated or matched to the files they have, or wants a bibliography map of a literature collection, even if they never say "graph". Produces graphify-compatible graph.json, an interactive HTML graph, GraphML and a plain-language report.
---

# citegraph

Turn a folder of PDFs into a citation graph built **only from the reference lists**. Scripts do all the
bulk work (extraction, splitting, parsing, matching, clustering, export). Your job is the part that needs
judgment: the review queue, and reporting honestly to the user.

The design rule is **no silent mistakes**: anything uncertain lands in `review_queue.md` with its
evidence, and every reference entry is accounted for in `references.jsonl` (resolved, in review, or
unparseable with its raw text).

## Setup

```bash
SKILL_DIR="<absolute path of the folder holding this SKILL.md>"
cg() { uv run --no-project --quiet --with-requirements "$SKILL_DIR/requirements.txt" python "$SKILL_DIR/scripts/citegraph.py" "$@"; }
```

If your shell tool starts a fresh shell for each command, put these two lines at the start of every command
that uses `cg`. Paths like `references/review-guide.md` below are relative to `SKILL_DIR`.

Without `uv`: `python3 -m venv .cgenv && .cgenv/bin/pip install -r "$SKILL_DIR/requirements.txt"`, then
`cg() { .cgenv/bin/python "$SKILL_DIR/scripts/citegraph.py" "$@"; }`. Python 3.11.5–3.14 (graphify's range).

## Workflow

### 1. Build

```bash
cg build "<folder>"
```

It prints a four-line summary. Outputs go to `<folder>/citegraph-out/`. Re-running is cheap: PDF
extraction is cached by file hash, and the whole graph is re-resolved every time, so the result is
always the same for the same folder.

- `--ocr`: only if the user wants scanned (image-only) PDFs read. Slow (about 5 s per page, needs Tesseract).
  Without it, scanned files are listed as `no_text_layer`.
- `--online`: only if the user agrees to send each folder document's DOI or arXiv ID to Crossref or
  arXiv to confirm its identity. Never on by default. Nothing else is ever sent.

### 2. Work the review queue

Read `citegraph-out/review_queue.md`, then `references/review-guide.md`, which says how to judge each
kind of item. Record decisions in batches (about 30 per call):

```bash
cg decide "<folder>" --json '[{"kind":"same","a":"<key>","b":"<key>","by":"model","reason":"same title, authors and year; one cites the arXiv version"}]'
```

Then run `build` again (seconds), and repeat until only the items you deliberately left are open. An item
you leave keeps its safe default (the two works stay separate). Leaving is the right answer when the
evidence does not settle it; say so in the final report rather than guessing.

- `pair` items: are entries A and B the same work? Decide `same` or `different`.
- `identity` items: a folder document whose title or authors are unclear. Read the first-page lines
  in the item; if needed, read only that page of the PDF. Decide `identity` with the correct fields.
- `sections` items: a reference list that was missing, cut short, or misordered. Look at the listed
  pages; decide `ref_pages` (page ranges of the reference list) or `no_bibliography`.

Decisions go to `citegraph-out/decisions.json` and are replayed on every build. A decision with
`"by":"user"` always beats a model decision. Two different DOIs or arXiv IDs are never merged,
whatever the decision says.

### 3. Name the communities (optional)

Communities start out named after their most-cited member. To give them better names, read
`citegraph-out/communities.json` and the labels of each community's members in `graph.json`, then:

```bash
cg label "<folder>" --json '{"0": "Pretrained language models", "1": "Image classification"}'
```

This saves the names and rebuilds.

### 4. Report to the user

Give the summary counts and the health checks from `CITATION_REPORT.md`. Say how many review decisions
you made (all in `decisions.json`, and the user can override any of them), and which items you left open
and why. Name any file that could not be read (encrypted, scanned, footnote-only). Point to
`graph.html` (open in a browser) and `CITATION_REPORT.md`. The graph also works with graphify's tools:
`graphify query "<question>" --graph <folder>/citegraph-out/graph.json`.

## Rules

- Never edit `graph.json`, `references.jsonl` or the other outputs by hand. Change results only
  through `decide` and a rebuild, so every change is logged and reproducible.
- Edges come only from reference lists. Pages 1–2 and the PDF metadata are read only to identify each
  folder document itself.
- Footnote-only documents (law, humanities: Ibid., op. cit.) are out of scope. They are reported as
  `footnote_style`. Say so; do not try to extract footnotes by hand.
- If `build` prints `ABORTED`, an internal check failed and nothing was written. Report the message to the user.

## Outputs (`<folder>/citegraph-out/`)

| File | What it is |
|---|---|
| `graph.json` | Every work (`in_corpus` true for folder documents) and every citation, in graphify's format. Works are under `nodes`, citations under `links` (not `edges`) |
| `graph.html` | Interactive graph (graphify viewer); above 5,000 nodes it shows folder documents plus works cited at least twice |
| `graph.graphml` | For Gephi or yEd |
| `CITATION_REPORT.md` | Summary, health checks, every folder document, most-cited works, unparseable entries, skipped files |
| `references.jsonl` | One line per reference entry: raw text, page, number, parsed fields, status, node, match method |
| `merge_log.jsonl` | Every merge and the rule that made it |
| `review_queue.md` / `.json` | Open uncertain items with evidence |
| `decisions.json` | Your and the user's decisions |

## More detail

- `references/review-guide.md`: how to judge review items, and the decision format. Read before deciding.
- `references/pipeline.md`: how extraction, matching and clustering work, with every rule and threshold.
  Read it when explaining a result or investigating a surprising one.
- `references/outputs.md`: field-by-field formats of every output file.
- `references/edge-cases.md`: the edge cases handled and the tests that cover them.

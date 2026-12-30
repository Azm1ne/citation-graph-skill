# Citation Graph Skill

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11.5–3.14](https://img.shields.io/badge/python-3.11.5%E2%80%933.14-blue.svg)](pyproject.toml)
[![Agent Skill](https://img.shields.io/badge/Agent%20Skills-SKILL.md-5b6ee1.svg)](https://agentskills.io/specification)

An [agent skill](https://agentskills.io/specification) that turns a folder of research PDFs into a
**citation graph built only from their reference lists**. It works with any coding agent that reads
`SKILL.md` and can run shell commands, or from the command line with no agent. Each unique work becomes one node,
including works you don't have a copy of. Each citation becomes one directed edge. The same paper cited
in IEEE, APA, Vancouver or physics style ends up as one node. Look-alikes stay apart because explicit
rules handle them: Part I vs Part II, a reply vs the original, a preprint server's duplicate listing.

![Citation graph of 20 open-access papers: 849 works, 1,164 citations, 18 communities](examples/graph-real-corpus.png)

*Graph of 20 open-access papers: Transformer, BERT, RoBERTa, XLNet, ALBERT, T5, ELECTRA, DistilBERT,
GPT-3, ResNet, DenseNet, EfficientNet, ViT, Swin, BioBERT, ClinicalBERT, the LIGO PRL and the Quantum
Supremacy supplement. It has 849 works and 1,164 citations. The two physics documents (top left and bottom
right) stand apart because nothing else in the folder cites them.*

## Contents

- [What it does](#what-it-does)
- [Quick start](#quick-start)
- [A small worked example](#a-small-worked-example)
- [How it works](#how-it-works)
- [Command-line use](#command-line-use)
- [Outputs](#outputs)
- [Accuracy](#accuracy)
- [Limitations](#limitations)
- [Privacy](#privacy)
- [Development](#development)
- [License](#license)

## What it does

- **Finds and splits reference lists**
  - Headings in 13 languages, plus physics lists that have no heading.
  - Numbered, labelled (`[VSP+17]`), author-year and hanging-indent entries.
  - Two-column layouts and chapter bibliographies; running headers and page numbers are removed.
- **Matches citations to works**
  - Identifiers first: DOI, arXiv, ISBN, PMID.
  - Then the title, checked against the first author and year.
  - Then venue, volume and page for physics references that have no title.
  - A preprint and its published version become one node.
- **Matches citations to your files**, even when a file is named `x9f2.pdf` or `copy of smith.pdf`.
  Identical files are detected by hash and treated as one document.
- **Never guesses when unsure.** Anything ambiguous goes to a review queue with its evidence. Your agent
  (or you) decides each item, and decisions are saved and replayed on every build.
- **Accounts for every reference entry.** Each entry is resolved, waiting in review, or listed as
  unparseable with its raw text. The build aborts rather than write a graph that fails its internal checks.
- **Deterministic.** Rebuilding, adding files to the folder, or re-applying decisions gives the same
  graph as a fresh build, byte for byte.
- **Works with graphify.** `graph.json` uses [graphify](https://pypi.org/project/graphifyy/)'s
  node-link format, so `graphify query/path/explain --graph` work on it. There is also an interactive
  HTML viewer and a GraphML file for Gephi or yEd.

## Quick start

### 1. Install the skill

Clone it into the folder your agent reads skills from. Keep the folder name `citegraph`.

| Agent | All projects | One project |
|---|---|---|
| Codex, GitHub Copilot, Gemini CLI, OpenCode | `~/.agents/skills/citegraph` | `.agents/skills/citegraph` |
| Claude Code | `~/.claude/skills/citegraph` | `.claude/skills/citegraph` |

```bash
git clone https://github.com/Azm1ne/citation-graph-skill.git ~/.agents/skills/citegraph
```

For any other agent, use its own skills folder, or clone the repository anywhere and tell the agent to
follow its `SKILL.md`.

### 2. Requirements

- Python 3.11.5–3.14 (graphify's supported range).
- [uv](https://docs.astral.sh/uv/) (recommended). The skill runs its scripts with
  `uv run --no-project --with-requirements requirements.txt`, so nothing is installed globally.
  Without uv, run `pip install -r requirements.txt` in a virtual environment.
- Tesseract, only if you want scanned PDFs read (`--ocr`).

Python dependencies: [PyMuPDF](https://pymupdf.readthedocs.io/), [rapidfuzz](https://github.com/rapidfuzz/RapidFuzz),
[graphify](https://pypi.org/project/graphifyy/) and [networkx](https://networkx.org/).

### 3. Ask for it

Describe what you want in your own words:

> build a citation graph of the PDFs in ./papers

> which of these papers cite each other, and what's the most cited work?

> dedupe the references across my reading folder and match them to the files I have

The agent builds the graph, works through the review queue, and reports what it found, including anything
it left undecided.

## A small worked example

[`examples/synthetic/`](examples/synthetic/) holds the complete output for a deliberately awkward
folder. It has:

- a two-column IEEE paper, plus a renamed duplicate of it;
- an APA paper whose file is named `x9f2.pdf`;
- a Vancouver paper in a nested folder;
- a book with chapter bibliographies, and a short workshop paper;
- a scanned PDF with no text layer, and a non-PDF file (`notes.txt`).

![Interactive viewer with one document selected: its title, source file and neighbours in the side panel](examples/synthetic/graph.png)

*The selected node is the paper stored as `x9f2.pdf`, identified by its real title. Edges show which
works it cites and which folder documents cite it. "a reply" stays a separate node from the paper it
replies to. The isolated node labelled "?" is the scanned PDF: without `--ocr` it has no readable text,
and the report says so.*

An excerpt from its `CITATION_REPORT.md`:

```text
- Files scanned: 8 (1 skipped, 1 duplicate copies)
- Folder documents: 6 → 6 nodes
- Reference entries found: 23 = resolved 19 + in review 4 + unparseable 0
- Nodes: 15 (6 in folder, 9 cited works not in folder)
- Citation edges: 22 (7 between folder documents)
```

| Document | File | Cited by (folder) |
|---|---|---|
| A Survey of Reference String Parsing Methods | x9f2.pdf | 2 |
| Graph Neural Networks for Large-Scale Citation Analysis | copy of smith.pdf, smith2024_gnn.pdf | 3 |
| Robust Entity Resolution with Hard Constraints | nested/deeper/jones_icde.pdf | 2 |

## How it works

```mermaid
flowchart LR
    A[PDF folder] --> B[Find files<br/>dedupe by SHA-256]
    B --> C[Extract text<br/>PyMuPDF, cached]
    C --> D[Find and split<br/>reference lists]
    D --> E[Parse entries<br/>IDs, authors, year, title]
    E --> F[Resolve<br/>match and cluster]
    F --> G{Uncertain?}
    G -- no --> H[Export<br/>graph, report, ledgers]
    G -- yes --> R[Review queue<br/>with evidence]
    R -- decisions.json --> F
```

The scripts do all the bulk work deterministically. The agent only handles what needs judgment: the review
queue, and reporting honestly. The matching rules favour precision:

- Two different DOIs or arXiv IDs never merge (preprint-server DOIs excepted).
- Two entries in the same bibliography are presumed to be different works.
- Two groups merge only when there is **no evidence of difference between any of their members**
  (complete linkage). So A≈B and B≈C never pulls in an A≠C.
- Uncertain pairs keep the safe default (separate nodes) until someone decides them.

Before anything is written, the build checks that every folder document has a node, every parsed entry
appears exactly once, no node holds two DOIs, and reference keys are unique. If a check fails, it writes
nothing.

Full details: [pipeline](references/pipeline.md), [review guide](references/review-guide.md),
[output formats](references/outputs.md), [edge cases and their tests](references/edge-cases.md).

## Command-line use

The scripts also work without an agent:

```bash
python scripts/citegraph.py build papers/                 # writes papers/citegraph-out/
python scripts/citegraph.py build papers/ --ocr           # also read scanned PDFs (needs Tesseract)
python scripts/citegraph.py decide papers/ --json '[{"kind":"different","a":"<key>","b":"<key>","by":"user","reason":"Part I vs Part II"}]'
python scripts/citegraph.py label papers/ --json '{"0":"Language models"}'
```

| Command | What it does |
|---|---|
| `build <folder>` | Extract, resolve and write all outputs. Extraction is cached by file hash, so rebuilds take seconds. |
| `build --ocr` | OCR pages without a text layer (about 5 s per page). |
| `build --online` | Confirm folder documents by DOI or arXiv ID via Crossref or arXiv. Off by default. |
| `build --workers N` | Number of parallel extraction processes. |
| `decide <folder> --json` | Record review decisions: `same`, `different`, `identity`, `ref_pages`, `no_bibliography`. |
| `label <folder> --json` | Name graph communities, then rebuild. |

## Outputs

Everything is written to `<folder>/citegraph-out/`:

| File | Contents |
|---|---|
| `graph.json` | Works (`in_corpus` marks your files) and citations, in graphify's node-link format. Each edge carries the raw reference string, page and match method. |
| `graph.html` | Interactive viewer with search, node details and community filters. It loads vis-network from a CDN, so it needs internet. |
| `graph.graphml` | For Gephi or yEd. |
| `CITATION_REPORT.md` | Summary, health checks, every folder document and who cites it, most-cited works, unparseable entries, skipped files. |
| `references.jsonl` | Every reference entry and what happened to it. |
| `merge_log.jsonl` | Every merge and the rule that made it. |
| `review_queue.md` / `.json` | Open questions, with evidence. |
| `decisions.json` | Decisions made so far; replayed on every build. |

## Accuracy

Every number here comes from this repository's tests and a hand-checked run on real PDFs. Nothing is
extrapolated.

**Unit and end-to-end tests:** 125 pytest tests, all passing. They cover:

- every normalisation and parser rule;
- 17 must-merge and 17 must-not-merge reference pairs;
- clustering behaviour: chaining, ambiguous attachment, decisions, order independence;
- an end-to-end build of a synthetic corpus with hand-labelled ground truth.

**Real corpus:** the 20 papers pictured above, plus a second version of one paper, a renamed duplicate,
a rasterised scan and two HTML files named `.pdf`.

| Check | Result |
|---|---|
| Reference entries extracted | 1,207. Every numbered list is complete, including LIGO's 118 entries without a heading. |
| Links between folder documents (ground truth from a title and arXiv-ID search, every hit checked by hand) | **55 / 55 found, 0 false** |
| False merges (audit of every multi-citation node; flagged cases checked by hand) | **0 found** |
| Missed merges (audit of near-identical titles) | None silent. The remaining splits are genuinely different works, plus one citation with a wrong arXiv ID, which the report flags as a possible typo. |
| Review queue | 19 items, settled by 22 model decisions in 3 rounds |
| Determinism | Rebuild, incremental (+2 PDFs) and fresh copy + `decisions.json` give byte-identical output |
| Speed | About 3.5 s cold for 20 PDFs on one laptop; OCR about 5 s per page |

**Caveats:**

- This corpus was also used during development, so these are not held-out results.
- These citation styles are covered by real PDFs: NeurIPS, ICML, ICLR and ACL author-year; CVPR and IEEE
  numbered; APS physics without titles; Nature numbered with footnotes; OUP (`Devlin,J. et al.`); and
  alphanumeric labels.
- APA, Chicago, Harvard and Vancouver styles, theses, and non-English headings are covered only by unit
  and synthetic tests.

**Skill evals:** [`evals/`](evals/) holds two cases in skill-creator format with 11 assertions. The
skill and a no-skill baseline both scored 100% on these small folders, so they test triggering and
workflow, not accuracy at scale. With the skill, runs averaged 92 s instead of 256 s and used about 15%
fewer tokens (one run each).

## Limitations

- Footnote and endnote citation styles (law, much of the humanities) are out of scope. Such documents are
  reported as `footnote_style`.
- Non-Latin titles match only by identifier or exact text.
- OCR is only as good as the scan: a 150 dpi rasterised scan gave 27 of 118 entries. OCR'd documents get
  a low-confidence identity, which goes to review.
- A work cited once, with no identifier and a generic title such as "Introduction", can't be checked
  against anything else, so it stays its own node.
- Unusual layouts (three or more columns, rotated pages) may need a `ref_pages` decision.

## Privacy

Everything runs locally. The scripts send no PDF text, reference or file name anywhere. The only exception is
`--online`, which is off by default: it sends each folder document's DOI or arXiv ID to Crossref or
arXiv to confirm its identity. The graph viewer loads its JavaScript library from a CDN when you open it.

## Development

```bash
uv venv && uv pip install -r requirements.txt pytest
.venv/bin/python -m pytest -q tests/
```

To reproduce the real-corpus evaluation (about 140 MB of downloads), see
[`tests/real_corpus/README.md`](tests/real_corpus/README.md).

```text
SKILL.md              instructions the agent follows (workflow, review, reporting)
scripts/
  citegraph.py        CLI: build, decide, label; file discovery and build checks
  pdftext.py          PDF extraction, reading order, reference sections, document identity
  refparse.py         parsing one reference entry
  resolve.py          matching, no-merge rules, clustering, decisions
  export.py           graph.json / html / graphml, report, ledgers, review queue
references/           design and format documentation (loaded by the agent on demand)
tests/                unit, synthetic end-to-end and real-corpus checks
evals/                skill-creator eval cases
examples/synthetic/   complete output for a small awkward folder
```

## License

MIT, see [LICENSE](LICENSE).

PyMuPDF, a dependency, is licensed under AGPL-3.0 (or commercially by Artifex). This project imports it
at run time and doesn't bundle it. If you redistribute a bundle that includes PyMuPDF, its license
applies to that bundle. The graph viewer and community detection come from
[graphify](https://pypi.org/project/graphifyy/).

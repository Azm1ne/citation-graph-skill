# Output formats

All files are in `<folder>/citegraph-out/`, written atomically (temporary file, then rename), with no
timestamps, so they are byte-identical across rebuilds.

## graph.json

graphify node-link format (`directed: true`), loadable by `networkx.node_link_graph(data, edges="links")`
and by graphify's tools (`graphify query/path/explain --graph`).

**Node**

| Field | Meaning |
|---|---|
| `id` | Stable ID (see pipeline.md §6) |
| `label` | Title, or "Surname Year, Venue Volume" when no title is known |
| `title`, `first_author`, `year`, `venue`, `volume`, `first_page` | Canonical values (identity card for folder documents, otherwise the most common across citations) |
| `doi`, `arxiv`, `pmid`, `isbn` | Lists of every identifier seen |
| `type` | book, chapter, thesis, report, dataset, software, article, preprint, or absent |
| `in_corpus` | true for documents in the folder |
| `files` | Folder paths (several when the same file is present twice) |
| `identity_confidence` | high, medium, low, decided, none (folder documents) |
| `aliases` | Every distinct raw citation string that resolved to this node |
| `member_keys` | Reference keys and document keys in the node |
| `confidence` | 1.0, or the weakest automatic merge score inside the node |
| `file_type` | `paper` (in the folder) or `cited`, shown as "Type" in graphify's viewer |
| `community`, `community_name` | graphify community |

**Edge** (`links`)

| Field | Meaning |
|---|---|
| `source`, `target`, `relation` | citing node, cited node, `cites` |
| `confidence` | `EXTRACTED` (identifier or rule), `INFERRED` (a decision), `AMBIGUOUS` (open review item) |
| `confidence_score` | 1.0 for identifiers, the rule score otherwise, 0.2 when ambiguous |
| `evidence` | One item per reference entry: `ref_key`, `raw`, `page`, `n`, `method`, `score`, `status` |
| `source_file`, `source_location` | Citing PDF path; `p.12 [7]; p.13 [21]` |

## references.jsonl

One JSON object per reference entry, in document and list order:
`ref_key` (`<doc sha12>:<hash12 of the compact text>`, plus `#2` for an exact duplicate in the same
document), `citing` (doc key), `file`, `list_id`, `page`, `n` (number or label, null when unnumbered),
`raw`, `flags` (`repeated_author`, `bundled`, `possible_merged`, `fragment`), `fields` (parsed fields),
`status` (`resolved`, `review`, `unparseable`), and for parsed entries `node`, `method`, `score`, `decided_by`.

## merge_log.jsonl

One object per merge, in merge order: `a`, `b` (member keys), `verdict` (`must`/`auto`), `score`,
`rule`, `evidence`, `a_text`, `b_text`.

## review_queue.json

A list of items, each with `id` (`p…` pair, `i…` identity, `s…` sections) and `kind`.
- `pair`: `a`, `b`, `a_node`, `b_node`, `a_text`, `b_text`, `a_group_size`, `b_group_size`, `a_in_corpus`, `b_in_corpus`, `reason`, `evidence`, `default`
- `identity`: `doc`, `file`, `found`, `page1`, `status`
- `sections`: `doc`, `file`, `status`, `reason`, `sections`, `candidates`

## decisions.json

`{"decisions": [...]}`, in the format described in review-guide.md. Edit it by hand only to remove a
decision; add decisions with `citegraph.py decide`.

## communities.json / labels.json

`communities.json`: `signature` (hash of the membership), `communities` (id → node ids) and `labels`.
`labels.json` is written by `label` and applied only while the signature still matches.

## cache/

`<sha256>.json` (`.ocr.json` for OCR runs) per PDF, holding the raw positioned lines. Safe to delete;
it is rebuilt on the next run. `cache/online/` holds Crossref and arXiv responses for `--online`.

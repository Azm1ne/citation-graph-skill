# Changelog

## 0.2.0 (2026-12-31)

- Works with any agent that reads `SKILL.md`: install paths and wording no longer assume Claude Code.
- `SKILL.md` commands use a shell function, so they also work in zsh and when paths contain spaces.
- `SKILL.md` says that citations are under `links` in `graph.json`.

## 0.1.0 (2026-12-01)

First release.

- Builds a citation graph from the reference lists of every PDF in a folder (recursive): one node per
  unique work, including works not in the folder, and one directed edge per citation.
- Reference lists: heading detection in 13 languages, numbered/label/author-year/hanging-indent splitting,
  physics lists without a heading, chapter bibliographies, two-column reading order, running headers removed.
- Matching: identifiers first (DOI, arXiv, ISBN, PMID), then title containment with boundary checks,
  first-author and year support, venue-volume-page for title-less physics references; hard no-merge rules;
  complete-linkage clustering without chaining; preprint and published versions merged.
- Folder documents identified from page 1–2 and metadata (all page-1 authors, candidate years); optional
  `--online` confirmation by identifier; optional `--ocr`.
- Review queue with evidence, model/user decisions replayed on every build (`decide`), community names (`label`).
- Outputs in graphify's format (graph.json, graph.html, graph.graphml) plus a report, a per-entry ledger and a merge log.
- Deterministic: rebuilds and incremental runs are byte-identical to a fresh build.

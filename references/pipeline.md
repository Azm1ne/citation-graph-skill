# How citegraph works

## Contents
1. Pipeline
2. Finding and splitting reference lists
3. Identifying folder documents
4. Parsing an entry
5. Matching: signals, decision table, hard rules
6. Clustering
7. Determinism and incremental runs
8. Known limitations

## 1. Pipeline

| Step | Module | What happens |
|---|---|---|
| Find files | `citegraph.py` | Walk the folder in sorted order (skipping `citegraph-out/` and hidden files). A file is a PDF if its first 1 KB contains `%PDF-`; others are listed as skipped. Identical files (same SHA-256) become one document with several paths. |
| Extract | `pdftext.extract_raw` | One PyMuPDF pass per new file, in parallel, cached as `cache/<sha256>.json`. Lines keep position, font size, bold and superscript markers. Ligatures are expanded. Encrypted files are tried with an empty password. `--ocr` runs Tesseract on pages with no text. |
| Analyse | `pdftext.analyze` | Remove running headers, footers and page numbers; put lines in reading order; find reference lists; split entries; identify the document. Pure and fast, re-run every build. |
| Parse | `refparse.parse_reference` | Identifiers, year, first author, title, venue, volume, page, type and markers for each entry. |
| Resolve | `resolve.Resolver` | Compare candidate pairs, apply decisions, cluster, assign node IDs. |
| Export | `export.py` | Graph via graphify (`cluster`, `to_json`, `to_html`, `to_graphml`), then the report, ledgers and review queue. |

Internal checks run before anything is written: every folder document has a node, every parsed entry
appears exactly once as edge evidence, no node holds two DOIs, and reference keys are unique. If any
fails, the build aborts without writing.

## 2. Finding and splitting reference lists

**Reading order.** For each page, lines are split into left and right columns when each side has at least
3 lines and 10% of the page. Full-width lines cut the page into bands, and each band is read left
column then right. Fragments on the same visual row are joined left to right, but never across a gap
wider than three times the font size, so columns are not glued. A second "stream" order (the PDF's own
block order) is also tried, and the order whose lists pass the checks best is kept.

**Headings.** A short line whose text (ignoring numbering) is one of about 40 heading variants in English,
German, French, Spanish, Italian, Portuguese, Dutch, Nordic, Polish and Turkish ("References",
"Bibliography", "Works Cited", "Literatur", "Références", "Bibliografía", …). It must be styled (bold,
larger, all-caps, numbered, or set apart by space), must not be on a table-of-contents page, and must be
followed by reference-like lines. Books produce one list per chapter bibliography.

**End of a list.** The next heading of a known kind (Appendix, Acknowledgments, Supplementary, author
biographies, Index, a new chapter, …), a clearly larger heading, an IEEE-style biography ("received the
B.S. degree"), or the end of the document.

**No heading.** First, the last `[1]`/`1.` that starts a valid 1, 2, 3… run anywhere in the second half
of the document (physics letters). Otherwise, a trailing run of reference-like lines. Both are marked
"found without a heading", and the last entry of such a list is capped at 12 lines.

**Splitting.** Numbered styles (`[n]`, `(n)`, `n.`, `n`, superscript) are detected by the longest 1, 2, 3…
sequence; gaps of up to 3 are accepted and reported, and a restart at 1 starts a new list. Alphanumeric
labels (`[VSP+17]`) are supported. Unnumbered lists are split by hanging indent: the group of lines with
more space above it starts entries, with author-name patterns as the tie-breaker. With no indent at all,
vertical gaps and author patterns are used. Lines are joined with care for DOIs and URLs broken across
lines, syllable hyphens and compound names. `———.` is replaced by the previous entry's authors. Physics
entries bundling several works with `;` (and `ibid.`) are split into `12a`, `12b`. Table rows and
captions inside a list are moved out and reported.

**Checks.** Numbered lists must run without gaps. Author-year lists should be roughly alphabetical:
only a moderate number of order breaks (10–35%) is flagged, because about 50% simply means the list is
in citation order.

## 3. Identifying folder documents

Only pages 1–2 and the PDF metadata are used.

- **Title:** the top-most block of the largest rows on page 1, joined with following rows at 90% or more of
  its size (or all-caps rows, for small caps). Journal mastheads, "Research Article" and similar are skipped.
  Compared with the metadata title, which is ignored when it is a file name or "Microsoft Word - …".
- **Authors:** every name between the title and the abstract (not just a guessed first author). A citation
  supports a match if its first author is any of them.
- **Identifiers:** the arXiv margin stamp, a DOI in the XMP metadata, a DOI labelled "doi" on pages
  1–2, or a single unlabelled DOI in a header or footer. An identifier that the document's own reference
  list cites is never taken as its identity.
- **Years:** a set of candidates (arXiv ID month, stamp date, published/© dates, the volume line on physics
  papers), since citations may use any of them. The node's displayed year is the one most citations use.
- **Confidence:** `high` (identifier and a clear title), `medium` (clear title), `low` (conflicts, OCR, or
  unclear), which sends the document to an identity review item. `--online` confirms identity from
  Crossref or arXiv by identifier only.

## 4. Parsing an entry

Normalisation: NFKC, plain quotes and dashes, LaTeX residue (`{\"u}` → ü), diacritics folded
(Müller → muller, also mueller), and a "compact" form with only letters and digits, which makes matching
immune to hyphenation, spacing and punctuation.

| Field | How |
|---|---|
| DOI | `10.NNNN/…`, with `doi:`/URL prefixes stripped, lowercased, trailing punctuation dropped (balanced brackets kept, SICI `<>` allowed); `%2F` decoded |
| arXiv | new (`2101.00001`, version dropped) and old (`hep-th/9901001`); `CoRR abs/…`; arXiv DOIs `10.48550/arXiv.X` are arXiv IDs |
| ISBN | checksum-verified; ISBN-10 converted to 13 |
| PMID, PMCID | labelled numbers |
| Year | in brackets > author-date `2020.` early in the entry > the last year; access/retrieval dates and identifiers ignored; `2020a` suffix kept |
| First author | initials-first, surname-first, Vancouver `Smith JA`, full names, particles (`van der Berg`, `'t Hooft`), organisations |
| Title | quoted > after the bracketed year > after an author-date year > first sentence that is not an author list, a venue, a URL or "et al." |
| Venue, volume, page | physics `Venue Vol, Page (Year)`, Vancouver `Venue. Year;Vol:Page`, APA `Venue, Vol(Issue), Page`, IEEE `vol.`/`pp.` |
| Type (strong evidence only) | chapter (`In: … (Ed.)`), book (ISBN or publisher, no volume/pages), thesis, report, dataset (`[Data set]`, data repository DOIs), software (`[Computer software]`), article (journal or proceedings venue) |
| Markers | Erratum/Correction/Retraction/Reply/Comment/Addendum at the start of a title or just before it; `(E)` physics erratum pages; Part N; edition N |

An entry with none of identifier, title plus author or year, venue-volume-page, author plus year, or
URL plus author is **unparseable**. It is kept in the ledger and the report with its raw text and never linked.

## 5. Matching

Candidate pairs come from blocking on identifiers, (surname, year ±1), the first and last three content
words of each title, (volume, page), and for folder documents, any entry sharing at least half of the
title's 5-character n-grams (robust to bad title parsing).

**Signals.** Title containment: rapidfuzz `partial_ratio` of one title inside the other entry's compact
text, in both directions, with identifiers masked so they never break a title. The **boundary check**
requires that the matched title is not followed by more title words, and flags an extra subtitle.
Supporting signals: the same first author, a year within ±1. Contradicting signals: a different first
author, a year 2 or more apart, conference vs journal, different volume or page, different numbers or
ordinals in the titles, a failed boundary, an extra subtitle, and different URLs when neither entry has a title.

**Decision table** (`AUTO = 95`, `REVIEW = 85`):

| Case | Merge automatically | Review | Otherwise |
|---|---|---|---|
| Same DOI / arXiv / PMID / PMCID, or ISBN (books) | always, unless the titles disagree (< 50) and neither title appears in the other entry | identifier conflict | |
| Title ≥ 95, informative (≥ 25 chars, ≥ 3 content words, not generic) | ≥ 1 supporting signal and no contradiction | 1 contradiction or no support (generic titles with contradictions are kept separate) | separate |
| Short title, exactly equal | same first author and year ±1 | | |
| Main title (before the colon) of a folder document | same first author and same year | | |
| Title 85–95 | | supporting signal and no contradiction | separate |
| Truncated title (prefix ≥ 60%) | | with a supporting signal | |
| No titles to compare | venue, volume, page all equal and year ±1 | 3 of these 4 | neutral |
| Two folder documents | identifier or decision only | any title match | |

**Hard rules (never merge):** different non-preprint DOIs (preprint servers such as arXiv, bioRxiv,
SSRN, OSF, ChemRxiv, Research Square are exempt, so preprint and published versions can merge);
different arXiv IDs or PMIDs; two entries of the same list (unless they look identical, then review);
years 3 or more apart (between entries); different parts or editions; a reply/erratum/comment vs the
original; book vs chapter; dataset or software vs article; different volumes of a multi-volume book; a
`different` decision. Identifier rules outrank decisions. Near-identical entries kept apart by an
identifier rule are reported as "possible identifier typo".

## 6. Clustering

1. Identifier and `same` decision links are applied first. They are blocked only by a hard rule, which goes to review.
2. **Ambiguous attachment:** an entry that would merge automatically with two works that are incompatible with each other merges with neither; it goes to review.
3. Automatic links are applied best first, with ties broken by key. Two groups merge only if **no pair across them shows evidence of difference** (a hard rule, a low score, or a review verdict naming a contradiction). This complete-linkage check is what stops A≈B≈C chaining when A≠C.
4. Remaining review-band pairs between different groups become review items, one per pair of works.

Node IDs come from the strongest identifier: `doi_<slug>_<hash8>`, `arxiv_<id>`, `pmid_<n>`, `isbn_<13>`,
`doc_<sha12>` for a folder document, otherwise `ref_<hash12>` of the smallest member key. Collisions get
`_2`, `_3`.

## 7. Determinism and incremental runs

Everything is processed in sorted order, nothing is random, graphify's clustering is seeded, and no
output holds a timestamp. Only extraction is cached; resolution runs from scratch each build. So a
rebuild, or a build after adding PDFs, produces exactly the same bytes as a fresh build of the same
folder. Both are covered by the tests and were checked on the real test corpus.

## 8. Known limitations

- Footnote and endnote citation styles are out of scope (`footnote_style`).
- Titles in non-Latin scripts match only by identifier or exact compact text.
- OCR quality depends on scan resolution: a 150 dpi scan recovered 27 of 118 entries in testing, so
  OCR'd documents get low-confidence identities.
- Reference lists inside unusual layouts (three or more columns, rotated pages) may need a `ref_pages` decision.
- A work cited once, with no identifier and a generic title, cannot be checked against anything; it stays its own node.

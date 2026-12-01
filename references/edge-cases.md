# Edge cases and where they are tested

`tests/test_refparse.py` (R), `tests/test_resolve.py` (V), `tests/test_end_to_end.py` (E, synthetic corpus
from `tests/make_corpus.py`), and the real-PDF evaluation in the README (P).

## Text extraction
| Case | Handling | Test |
|---|---|---|
| Ligatures ﬁ ﬂ ﬃ | NFKC, and PyMuPDF ligature preservation off | R `test_ligatures_quotes_dashes_soft_hyphen` |
| Hyphenation across lines | compact matching ignores it; joining drops syllable hyphens, keeps compound-name hyphens | R `test_diacritic_folding_and_compact` |
| Two-column order | column bands, plus a stream-order fallback kept only if it checks better | E, P (ResNet, BERT, EfficientNet, LIGO) |
| Running headers, footers, page numbers | repeated margin lines (2+ pages) and lone page numbers removed | E (entry across a page break) |
| Smart quotes, dashes, soft hyphens | mapped to plain ASCII | R |
| LaTeX residue | `{\"u}`, `\&`, `\textit{}` converted | R `test_latex_residue` |
| Diacritics Müller/Mueller/Muller | folded keys plus German transliteration | R `test_surname_keys_match`, V |
| Garbled encodings | `(cid:)`, U+FFFD and private-use characters over 5% → `garbled_text` status | code path in `pdftext.analyze` |
| Scanned PDFs | `no_text_layer`; `--ocr` with Tesseract and a low-confidence identity | E, P |
| Encrypted or corrupt PDFs | empty password tried; otherwise status, and the file is still a node | `pdftext.extract_raw` |
| Non-PDF files, even named `.pdf` | content sniffing | E, P (two HTML files named .pdf) |

## Finding the reference section
| Case | Handling | Test |
|---|---|---|
| Heading variants and other languages | about 40 variants matched on compact text, numbering ignored, small caps "R EFERENCES" | E (REFERENCES), P |
| No heading | numbered 1..N run anywhere in the second half, or a trailing reference-like run | P (LIGO PRL) |
| "References" in the table of contents | TOC pages (contents line or dot leaders) skipped | E (book with a TOC) |
| Appendices or biographies after the list | end headings, IEEE biography pattern | P (RoBERTa, ViT) |
| Floats (tables) inside the list | caption or table-row text moved out and reported | P (ViT) |
| Multiple lists (chapter bibliographies) | one list per heading, each with its own list ID | E (book) |
| Footnote-only documents | `footnote_style` status (out of scope) | `pdftext.analyze` |

## Splitting
| Case | Handling | Test |
|---|---|---|
| `[1]`, `1.`, `(1)`, superscript, alphanumeric labels | sequence detection | E (IEEE, Vancouver), P (GPT-3 labels) |
| Author-year with hanging indent, or none | indent groups by spacing, author patterns as tie-breaker | E (APA), P (DistilBERT, ACL papers) |
| Entries across pages or columns | reading order and joining | E, P |
| DOIs and URLs broken across lines | joined without a space | `pdftext._join` |
| `———.` repeated author | replaced by the previous entry's authors | E `test_every_entry_accounted_for` |
| One entry bundling several works | split on `;` with `ibid.` resolved | `pdftext._bundle` |

## Same work cited differently (must merge)
All in V `MUST_MERGE`: IEEE vs APA; Nature vs Vancouver; abbreviated vs full venue; initials vs full
names; name order; et al.; capitalisation and punctuation; typos; title-less physics vs titled; year off
by one; DOI in one only; DOI variants; arXiv v1 vs v5; old-style arXiv; preprint vs published; ISBN-10
vs 13; two hosting URLs. Truncated titles go to review (V `test_truncated_title_goes_to_review`).

## Different works that look alike (must not merge)
All in V `MUST_NOT_MERGE`: two DOIs; Smith 2020a vs 2020b; Part I vs II; longer title ("…in speech
separation"); generic titles; erratum and reply vs original; book vs chapter; dataset and software vs
paper; Nature vs Nature Physics; Phys. Rev. B vs E; editions; series titles (second vs third challenge,
2014 vs 2015 findings); title-less web documents with different URLs; same author and year with
different titles. Chaining A≈B≈C is covered by V `test_no_transitive_chaining`, and ambiguous attachment
by V `test_ambiguous_attachment_is_not_guessed`.

## Folder and corpus
| Case | Handling | Test |
|---|---|---|
| The same PDF twice | SHA-256: one node, both paths | E `test_duplicates_non_pdf_and_scans_reported`, P |
| Two versions of one paper (arXiv v1 and v7) | same arXiv ID → one node with two files | P |
| Meaningless file names, wrong metadata | identity from page 1; "Microsoft Word - …" titles ignored | E (`x9f2.pdf`) |
| Nested subfolders | recursive, sorted | E |
| Self-citations, mutual citations, cycles | kept (self-loops listed in the report) | E (A↔B↔C) |
| Folder documents with no reference list | node with no outgoing edges, reported | E (scanned) |
| Large books, hundreds of PDFs | page-by-page extraction, cache, parallel workers | P (20 PDFs in about 3.5 s) |
| Determinism and incremental runs | sorted processing, no timestamps; adding a PDF equals a fresh build | E `test_deterministic_rebuild`, `test_incremental_equals_fresh`, P |

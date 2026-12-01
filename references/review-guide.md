# Review guide

Each item in `review_queue.md` exists because the scripts found evidence both ways and would not
guess. The default for every item is the safe one: two entries stay separate works, and a document keeps
what was found. You only change that when the evidence settles it.

## Pair items: are A and B the same work?

The item shows both raw reference strings, the node each currently belongs to (with its size and
whether it is a folder document), the reason, and the evidence the matcher computed.

| Evidence field | Meaning |
|---|---|
| `title_score` | 0–100: how well one title appears inside the other entry (95+ is near-identical) |
| `title_boundary` | false: the matched title continues with more words in the other entry ("…need **in speech separation**") |
| `surname` | `strong` (same first author), `weak` (typo or listed elsewhere), `false` (different), null (unknown) |
| `year` | `exact`, `near` (±1), `far` (±2), `conflict` (3+) |
| `venue`, `volume`, `page` | true/false/null comparisons |
| `contradictions` | the specific reasons the matcher refused to merge |
| `rule` | a named situation, e.g. "same bibliography lists it twice" |

Decide **same** when the entries clearly describe one work. Typical cases:

- the same title and first author in different citation styles, abbreviations or capitalisation
- a typo, a truncated title, or a mangled line break in one of them
- a preprint and its published version (one node per work, by design), even one listed twice in a single bibliography
- one entry missing its title (physics style) but with venue, volume, page and year all matching

Decide **different** when they are distinct works that look alike:

- a reply, comment, erratum or retraction vs the original
- Part I vs Part II, the 2014 vs the 2015 edition of a recurring report or challenge, a different edition of a book
- a book vs a chapter in it, a dataset or software release vs the paper describing it
- a conference paper vs its extended journal version when the titles differ
- same author and year but different titles (Smith 2020a vs 2020b)

Decide nothing (leave the item) when you cannot tell from the text, e.g. a very short generic title
("Introduction", "Editorial") with no venue, volume or page to compare. Leaving is correct; mention
it in the report.

When one side is a `[FOLDER DOCUMENT]`, the question is whether the entry cites that file. This matters
most to the user, so check the title, first author and year against the document carefully.

## Identity items: what is this folder document?

The item shows what was found and the first 25 lines of page 1. If those lines are not enough (scanned
file, unusual cover page), read only page 1 or 2 of the PDF. Then record the title, and whatever else
you can confirm (first author's surname, year, DOI, arXiv ID). Only write what the document shows; do not
fill fields from memory.

## Sections items: is the reference list right?

Reasons you may see:

- `status no_bibliography`: no list was found. Look at the candidate headings and the last pages. If there
  is a list, give its pages with `ref_pages`; if the document truly has none, decide `no_bibliography`.
- `numbering gaps`: a numbered list skips numbers, so entries may be missing or merged. Look at those
  pages; if the list is fine as found (the document itself skips numbers), leave it.
- `alphabetical-order breaks`: an author-year list is out of order, often a reading-order problem
  on a page. Check the page; `ref_pages` can restrict the list to the right pages.
- `reference list found without a heading`: found from the layout alone. Confirm the pages.
- `text block(s) in the section are not entries`: tables or captions that sat inside the list. They are
  reported only, so usually nothing is needed.
- `status no_text_layer` / `garbled_text`: suggest `--ocr` to the user, or leave it.

## Decision format

Send a list to `citegraph.py decide <folder> --json '<list>'`. Every decision needs `kind`, `by`
(`model` for you) and a one-line `reason`. Keys come from the review item (`a`, `b`, `doc`).

```json
[
  {"kind": "same", "a": "1a2b3c4d5e6f:0f1e2d3c4b5a", "b": "doc:9f8e7d6c5b4a", "by": "model",
   "reason": "entry cites this folder document: same title and first author, year 2019 vs 2018 arXiv"},
  {"kind": "different", "a": "1a2b3c4d5e6f:aa11bb22cc33", "b": "7e6d5c4b3a29:dd44ee55ff66", "by": "model",
   "reason": "second vs third PASCAL RTE challenge"},
  {"kind": "identity", "doc": "doc:9f8e7d6c5b4a", "by": "model", "reason": "title read from page 1",
   "fields": {"title": "Deep Residual Learning for Image Recognition", "first_author": "He", "year": 2016}},
  {"kind": "ref_pages", "doc": "doc:9f8e7d6c5b4a", "by": "model", "reason": "list runs pages 11-13",
   "pages": [[11, 13]]},
  {"kind": "no_bibliography", "doc": "doc:9f8e7d6c5b4a", "by": "model", "reason": "an editorial with no references"}
]
```

`decide` checks every decision (known keys, required fields, page ranges within the document) and
rejects the whole batch if any is invalid. A later decision on the same pair or document replaces an
earlier one, except that a model decision never replaces a user decision. Rebuild after deciding.

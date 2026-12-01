# Review queue

Each item defaults to the safe outcome shown. Decide with `citegraph.py decide <folder> --json '<decision>'` (see references/review-guide.md).

## p001 · pair
- reason: uncertain match
- default: keep separate
- A `215e0deecbd4:210c8c018e6d` → node `arxiv_2401_01234` (4 entries, IN FOLDER)
  > Smith, A. (2024). Graph Neural Networks for Large-Scale Citation Analysis. arXiv preprint arXiv:2401.01234.
- B `460d4d5ba82a:d031dbc93d66` → node `ref_4a3c1effe538` (1 entries)
  > Smith, A. (2024). Graph neural networks for large-scale citation. arXiv preprint.
- evidence: `{"contradictions": ["title continues (longer title)"], "method": "title", "page": null, "surname": "strong", "title_boundary": false, "title_main_only": false, "title_score": 100.0, "venue": false, "volume": null, "year": "exact"}`

## p002 · pair
- reason: uncertain match
- default: keep separate
- A `215e0deecbd4:3b01950286a9` → node `ref_aeb98dfce3e6` (3 entries)
  > Jones, C. (2023). Probabilistic record linkage at national scale. Statistics Today, 12(3), 45-67.
- B `460d4d5ba82a:7b50f619e2ca` → node `ref_2b69babc4a2d` (2 entries)
  > Jones, C. (2024). Probabilistic record linkage at national scale: a reply. Statistics Today, 13(1), 1-3.
- evidence: `{"contradictions": ["volume differs", "page differs", "extra subtitle"], "method": "title", "page": false, "surname": "strong", "title_boundary": true, "title_main_only": false, "title_score": 100.0, "venue": true, "volume": false, "year": "near"}`

## i003 · identity
- doc `doc:937c3530f3b8` file scanned.pdf
- found: `{"arxiv": null, "doi": null, "first_author": null, "notes": [], "title": null, "year": null}`
- first page lines:
  - (no text layer: read the PDF pages to identify it)

## s004 · sections
- doc `doc:937c3530f3b8` file scanned.pdf status no_text_layer
- problem: status no_text_layer

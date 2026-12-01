# Real-PDF evaluation (Phase 5)

```bash
bash tests/real_corpus/fetch.sh /tmp/real                      # 22 files, ~140 MB
python scripts/citegraph.py build /tmp/real
python tests/real_corpus/gt.py /tmp/real > /tmp/gt.json        # ground truth: title phrase / arXiv ID hits
python tests/real_corpus/cmp.py /tmp/real /tmp/gt.json         # missed / extra links between folder documents
python tests/real_corpus/audit.py /tmp/real                    # suspect merges and splits among external works
```

`gt.py` hits are candidates; each was checked by hand against the evidence string (55 true links;
Swin->ViT is missed by gt.py because the PDF prints "16×16"). `decisions.json` holds the 22 model
decisions from the worked run; copy it to `/tmp/real/citegraph-out/` to reproduce that state.
Results as of 2026-12-01 are in the main README and in LAB_NOTEBOOK.md.

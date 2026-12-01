"""Independent ground truth: title phrases / arXiv IDs of folder docs found in each PDF's raw text."""
import sys, json, re, pymupdf
import pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "scripts"))
import refparse as rp
D = sys.argv[1]
KEYS = {  # file stem -> (key phrase, arXiv id)
 "1706_03762": ("Attention is all you need", "1706.03762"), "1810_04805": ("Pre-training of deep bidirectional transformers", "1810.04805"),
 "1907_11692": ("A robustly optimized BERT pretraining", "1907.11692"), "1906_08237": ("Generalized autoregressive pretraining", "1906.08237"),
 "1909_11942": ("A lite BERT for self-supervised", "1909.11942"), "1910_10683": ("limits of transfer learning with a unified", "1910.10683"),
 "2003_10555": ("Pre-training text encoders as discriminators", "2003.10555"), "1910_01108": ("a distilled version of BERT", "1910.01108"),
 "1512_03385": ("Deep residual learning for image recognition", "1512.03385"), "1608_06993": ("Densely connected convolutional networks", "1608.06993"),
 "1905_11946": ("Rethinking model scaling for convolutional", "1905.11946"), "2010_11929": ("An image is worth 16x16 words", "2010.11929"),
 "1602_03837": ("Observation of gravitational waves from a binary black hole merger", "1602.03837"),
 "1910_11333": ("Quantum supremacy using a programmable superconducting", "1910.11333"),
 "1901_08746": ("a pre-trained biomedical language representation model", "1901.08746"),
 "1904_03323": ("Publicly available clinical BERT embeddings", "1904.03323"),
 "2005_14165": ("Language models are few-shot learners", "2005.14165"),
 "2103_14030": ("Hierarchical vision transformer using shifted windows", "2103.14030"),
}
texts = {}
for stem in KEYS:
    with pymupdf.open(f"{D}/{stem}.pdf") as doc:
        texts[stem] = " ".join(p.get_text() for p in doc)
pairs = {}
for a, t in texts.items():
    c = rp.compact(t)
    for b, (phrase, aid) in KEYS.items():
        if a == b: continue
        hits = []
        pc = rp.compact(phrase)
        i = c.rfind(pc)
        if i >= 0: hits.append("title")
        if aid in t or aid.replace(".", "") in c: hits.append("arxiv")
        if hits:
            pairs.setdefault(a, {})[b] = hits
print(json.dumps(pairs, indent=0, sort_keys=True))

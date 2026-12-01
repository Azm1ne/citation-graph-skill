"""Synthetic test corpus with hand-labelled ground truth (fictional works, generated with PyMuPDF).

Layouts covered: two-column IEEE numbered, single-column APA with hanging indents and the ———.
repeated-author dash, Vancouver numbered, a book with per-chapter bibliographies, running
headers/footers/page numbers, an entry split across a page break, a duplicate file under another
name, a non-PDF file and an image-only (scanned) page.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pymupdf

A = "Graph Neural Networks for Large-Scale Citation Analysis"
B = "A Survey of Reference String Parsing Methods"
C = "Robust Entity Resolution with Hard Constraints"
D = "Foundations of Bibliometric Measurement"

# external works cited in several styles: each id must become exactly one node
X1 = "Learning deep representations of scholarly documents"   # cited by A, B, C (three styles)
X2 = "Probabilistic record linkage at national scale"          # cited by B and D
X3 = "Probabilistic record linkage at national scale: a reply"  # looks like X2 but is a different work

REFS = {
    "A": [  # IEEE, numbered, two columns
        f'B. Müller and K. Ito, "{B}," ACM Comput. Surv., vol. 54, no. 2, pp. 1–35, 2021, doi: 10.1145/3400000.',
        f'C. Jones, "{C}," in Proc. Int. Conf. Data Eng. (ICDE), 2022, pp. 101–112.',
        f'R. Patel, S. Kim, and T. Nguyen, "{X1}," J. Mach. Learn. Res., vol. 21, pp. 1–40, 2020.',
        'D. Rivera, "Scalable graph partitioning for sparse networks," IEEE Trans. Knowl. Data Eng., vol. 30, no. 4, pp. 700–712, 2018.',
        'A. Einstein, B. Podolsky, and N. Rosen, Phys. Rev. 47, 777 (1935).',
        'E. Lopez, "Message passing on citation graphs: a tutorial with extensive worked examples and practical guidance for researchers," Data Sci. J., vol. 9, pp. 10–30, 2019.',
    ],
    "B": [  # APA, hanging indent, alphabetical, repeated-author dash
        "Fellegi, I. P., & Sunter, A. B. (1969). A theory for record linkage. Journal of the American Statistical Association, 64(328), 1183–1210.",
        f"Jones, C. (2022). {C}. In Proceedings of the International Conference on Data Engineering (pp. 101–112).",
        f"Jones, C. (2023). {X2}. Statistics Today, 12(3), 45–67.",
        f"———. (2024). {X3}. Statistics Today, 13(1), 1–3.",
        f"Patel, R., Kim, S., & Nguyen, T. (2020). {X1}. Journal of Machine Learning Research, 21, 1–40.",
        f"Smith, A. (2024). {A}. arXiv preprint arXiv:2401.01234.",
    ],
    "C": [  # Vancouver, numbered
        f"Smith A. {A}. arXiv. 2024. arXiv:2401.01234v2.",
        f"Patel R, Kim S, Nguyen T. {X1}. J Mach Learn Res. 2020;21:1-40.",
        "Einstein A, Podolsky B, Rosen N. Can quantum-mechanical description of physical reality be considered complete? Phys Rev. 1935;47:777.",
        f"Müller B, Ito K. {B}. ACM Comput Surv. 2021;54(2):1-35. doi:10.1145/3400000",
    ],
    "D1": [  # book chapter 1 bibliography
        f"Jones, C. (2023). {X2}. Statistics Today, 12(3), 45–67.",
        f"Smith, A. (2024). {A}. arXiv:2401.01234.",
    ],
    "D2": [  # book chapter 2 bibliography (Jones 2023 again: same work, different chapter list)
        f"Jones, C. (2023). {X2}. Statistics Today, 12(3), 45–67.",
        "Garfield, E. (1955). Citation indexes for science. Science, 122(3159), 108–111.",
    ],
}

# ground truth: which folder documents each folder document cites
CITES_CORPUS = {"A": {"B", "C"}, "B": {"C", "A"}, "C": {"A", "B"}, "D": {"A"}}
# external works that must each be ONE node, with the citing documents
EXTERNAL_SAME = {X1: {"A", "B", "C"}, X2: {"B", "D"}, "Einstein 1935": {"A", "C"}}
MUST_DIFFER = [(X2, X3)]


_TTF = {"r": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "b": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"}
HAVE_TTF = all(Path(f).exists() for f in _TTF.values())  # base-14 fonts cannot draw em dashes or ü
_FONT = pymupdf.Font(fontfile=_TTF["r"]) if HAVE_TTF else pymupdf.Font("helv")


def _wrap(text: str, width: float, size: float) -> list[str]:
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if _FONT.text_length(t, fontsize=size) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


class Writer:
    def __init__(self, doc, header: str, two_col: bool):
        self.doc, self.header, self.two_col = doc, header, two_col
        self.page = None
        self.new_page()

    def new_page(self):
        self.page = self.doc.new_page(width=612, height=792)
        if HAVE_TTF:
            self.page.insert_font(fontname="dvr", fontfile=_TTF["r"])
            self.page.insert_font(fontname="dvb", fontfile=_TTF["b"])
        n = self.doc.page_count
        self.page.insert_text((72, 40), self.header, fontsize=8, fontname=self.f())
        self.page.insert_text((300, 770), str(n), fontsize=8, fontname=self.f())
        self.col, self.y, self.top = 0, 80, 80

    @staticmethod
    def f(bold: bool = False) -> str:
        return ("dvb" if bold else "dvr") if HAVE_TTF else ("hebo" if bold else "helv")

    @property
    def x(self):
        return 72 if not self.two_col else (72 if self.col == 0 else 318)

    @property
    def width(self):
        return 468 if not self.two_col else 222

    def advance(self, h):
        if self.y + h > 730:
            if self.two_col and self.col == 0:
                self.col, self.y = 1, self.top
            else:
                self.new_page()

    def line(self, text, size=10, bold=False, indent=0.0):
        self.advance(size * 1.3)
        self.page.insert_text((self.x + indent, self.y), text, fontsize=size, fontname=self.f(bold))
        self.y += size * 1.35

    def para(self, text, size=10):
        for l in _wrap(text, self.width, size):
            self.line(l, size)
        self.y += 4

    def entry(self, text, marker=None, hanging=False, size=9):
        lines = _wrap(text, self.width - 18, size)
        for i, l in enumerate(lines):
            if marker and i == 0:
                self.advance(size * 1.3)
                self.page.insert_text((self.x, self.y), marker, fontsize=size, fontname=self.f())
                self.page.insert_text((self.x + 18, self.y), l, fontsize=size, fontname=self.f())
                self.y += size * 1.35
            elif marker:
                self.line(l, size, indent=18)
            else:
                self.line(l, size, indent=(14 if hanging and i else 0))
        self.y += 3


BODY = ("Citation networks reveal how ideas travel between research communities. In this work we study the "
        "structure of such networks and propose methods that remain reliable when references are noisy. ") * 6


def _paper(path: Path, title: str, author: str, header: str, refs: list[str], style: str, two_col: bool, doi: str | None):
    doc = pymupdf.open()
    w = Writer(doc, header, two_col=False)
    w.y = 110
    for l in _wrap(title, 468, 18):
        w.line(l, 18, bold=True)
    w.y += 6
    w.line(author + "  ·  University of Somewhere", 11)
    if doi:
        w.line(f"doi: {doi}", 8)
    w.y += 10
    w.two_col, w.top = two_col, w.y  # columns start below the title block
    w.line("Abstract", 11, bold=True)
    w.para(BODY)
    w.line("1 Introduction", 11, bold=True)
    w.para(BODY + BODY)
    w.line("References" if style != "vancouver" else "REFERENCES", 11, bold=True)
    for i, r in enumerate(refs, 1):
        if style == "ieee":
            w.entry(r, marker=f"[{i}]")
        elif style == "vancouver":
            w.entry(r, marker=f"{i}.")
        else:
            w.entry(r, hanging=True)
    doc.set_metadata({"title": title if style != "apa" else "Microsoft Word - draft_v3.docx", "author": author})
    doc.subset_fonts()
    doc.save(path, garbage=4, deflate=True)


def _book(path: Path):
    doc = pymupdf.open()
    w = Writer(doc, "Foundations of Bibliometric Measurement", two_col=False)
    w.y = 200
    for l in _wrap(D, 468, 24):
        w.line(l, 24, bold=True)
    w.line("Dana Okafor", 14)
    w.new_page()
    w.line("Contents", 14, bold=True)
    for t, p in (("1 Counting citations", 3), ("2 Linking records", 5), ("References", 4)):
        w.line(f"{t} {'.' * 40} {p}", 10)
    for ch, (name, refs) in enumerate((("Counting citations", REFS["D1"]), ("Linking records", REFS["D2"])), 1):
        w.new_page()
        w.line(f"Chapter {ch}", 20, bold=True)
        w.line(name, 16, bold=True)
        w.para(BODY + BODY + BODY)
        w.line("References", 12, bold=True)
        for r in refs:
            w.entry(r, hanging=True)
    doc.set_metadata({"title": D, "author": "Dana Okafor"})
    doc.subset_fonts()
    doc.save(path, garbage=4, deflate=True)


def make(folder: Path) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    _paper(folder / "smith2024_gnn.pdf", A, "Alice Smith", "Preprint · 2024", REFS["A"], "ieee", True, None)
    _paper(folder / "x9f2.pdf", B, "Bernd Müller", "ACM Computing Surveys 54(2) 2021", REFS["B"], "apa", False, "10.1145/3400000")
    sub = folder / "nested" / "deeper"
    sub.mkdir(parents=True, exist_ok=True)
    _paper(sub / "jones_icde.pdf", C, "Carol Jones", "ICDE 2022", REFS["C"], "vancouver", False, None)
    _book(folder / "book.pdf")
    shutil.copy(folder / "smith2024_gnn.pdf", folder / "copy of smith.pdf")
    (folder / "notes.txt").write_text("not a pdf", encoding="utf-8")
    scan = pymupdf.open()
    page = scan.new_page(width=612, height=792)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 100), False)
    pix.clear_with(200)
    page.insert_image(pymupdf.Rect(72, 72, 400, 300), pixmap=pix)
    scan.save(folder / "scanned.pdf")
    return {"A": "smith2024_gnn.pdf", "B": "x9f2.pdf", "C": "nested/deeper/jones_icde.pdf", "D": "book.pdf"}


if __name__ == "__main__":
    import sys
    print(make(Path(sys.argv[1])))


def make_review_case(folder: Path) -> dict:
    """make() plus a fifth paper whose citation of A is truncated: linking it needs the review step."""
    files = make(folder)
    refs = [f"Smith, A. (2024). Graph neural networks for large-scale citation. arXiv preprint.",
            f"Jones, C. (2024). {X3}. Statistics Today, 13(1), 1–3.",
            "Garfield, E. (1955). Citation indexes for science. Science, 122(3159), 108–111."]
    _paper(folder / "eriksen_workshop.pdf", "Tracing Influence Through Reference Lists", "Eva Eriksen",
           "Workshop on Scholarly Data 2025", refs, "apa", False, None)
    files["E"] = "eriksen_workshop.pdf"
    return files

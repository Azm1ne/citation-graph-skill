"""PDF -> positioned lines -> identity card, reference sections and reference entries.

extract_raw() is the only PyMuPDF call and is cached by file hash. analyze() is pure and
cheap, so section finding and splitting are re-run on every build (and honour decisions).
"""
from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter, defaultdict

from rapidfuzz import fuzz

import refparse as rp

EXTRACTOR_VERSION = 1

# ---------------------------------------------------------------- raw extraction (cached)


def _is_bold(span: dict) -> bool:
    return bool(span["flags"] & 16) or bool(re.search(r"bold|black|heavy|semibold|demi", span.get("font", ""), re.I))


def _lines(d: dict) -> list:
    out = []
    for bi, b in enumerate(d.get("blocks", [])):
        if b.get("type") != 0:
            continue
        for line in b.get("lines", []):
            spans = [s for s in line.get("spans", []) if s.get("text")]
            if not spans or not "".join(s["text"] for s in spans).strip():
                continue
            sup, texts = "", []
            for s in spans:
                t = s["text"]
                if s["flags"] & 1:  # superscript
                    if not "".join(texts).strip() and not sup and re.fullmatch(r"\s*\d{1,4}[.,]?\s*", t):
                        sup = t.strip().rstrip(".,")
                        continue
                    texts.append("⁣" + t + "⁣")
                    continue
                texts.append(t)
            text = "".join(texts)
            if not text.strip():
                continue
            main = max(spans, key=lambda s: len(s["text"].strip()))
            body = [s for s in spans if s["text"].strip() and not s["flags"] & 1]
            bold = bool(body) and all(_is_bold(s) for s in body)
            dx, dy = line.get("dir", (1.0, 0.0))
            x0, y0, x1, y1 = (round(v, 1) for v in line["bbox"])
            out.append([x0, y0, x1, y1, round(main["size"], 1), int(bold), sup, text, int(abs(dx - 1) > 0.01), bi])
    return out


def _xmp_dois(xmp: str) -> list[str]:
    found = re.findall(r"prism:doi(?:>|=\")\s*([^<\"]+)", xmp) + re.findall(r"(?:doi:|doi\.org/)(10\.\d{4,9}/[^<\"\s]+)", xmp)
    out = []
    for d in found:
        n = rp.normalize_doi(d)
        if n and n not in out:
            out.append(n)
    return out


def extract_raw(path: str, ocr: bool = False) -> dict:
    """One PyMuPDF pass. Never raises: problems are returned in 'error' / 'warnings'."""
    import pymupdf

    flags = pymupdf.TEXT_MEDIABOX_CLIP | pymupdf.TEXT_PRESERVE_WHITESPACE  # ligatures expanded
    out = {"v": EXTRACTOR_VERSION, "ocr": ocr, "pages": [], "meta": {}, "xmp_dois": [], "error": None, "warnings": []}
    try:
        doc = pymupdf.open(path)
    except Exception as e:  # corrupt or not really a PDF
        out["error"] = f"corrupt: {type(e).__name__}: {e}"[:300]
        return out
    with doc:
        if doc.needs_pass and not doc.authenticate(""):
            out["error"] = "encrypted"
            return out
        meta = doc.metadata or {}
        out["meta"] = {k: (meta.get(k) or "").strip() for k in ("title", "author", "subject", "keywords")}
        try:
            out["xmp_dois"] = _xmp_dois(doc.get_xml_metadata() or "")
        except Exception:
            pass
        for pno in range(doc.page_count):
            try:
                page = doc[pno]
                lines = _lines(page.get_text("dict", flags=flags))
                chars = sum(len(l[7]) for l in lines)
                imgs = len(page.get_images()) if chars < 20 else 0
                ocred = False
                if chars < 20 and imgs and ocr:
                    try:
                        tp = page.get_textpage_ocr(flags=flags, dpi=300, full=True)
                        lines = _lines(page.get_text("dict", flags=flags, textpage=tp))
                        ocred = True
                    except Exception as e:
                        out["warnings"].append(f"OCR failed on page {pno + 1}: {e}"[:200])
                out["pages"].append({"w": round(page.rect.width, 1), "h": round(page.rect.height, 1),
                                     "img": imgs, "ocr": ocred, "lines": lines})
            except Exception as e:
                out["warnings"].append(f"page {pno + 1} unreadable: {type(e).__name__}: {e}"[:200])
                out["pages"].append({"w": 612.0, "h": 792.0, "img": 0, "ocr": False, "lines": []})
    return out


# ---------------------------------------------------------------- line model

class Line:
    __slots__ = ("page", "x0", "y0", "x1", "y1", "size", "bold", "sup", "text", "rot", "block", "col", "clean")

    def __init__(self, page, row):
        self.page = page
        self.x0, self.y0, self.x1, self.y1, self.size, b, self.sup, self.text, r, self.block = row
        self.bold, self.rot, self.col = bool(b), bool(r), 0
        self.clean = rp.clean_text(self.text)


def _copy(l: Line) -> Line:
    c = object.__new__(Line)
    for k in Line.__slots__:
        setattr(c, k, getattr(l, k))
    return c


def _merge_row(parts: list[Line]) -> Line:
    parts = sorted(parts, key=lambda l: l.x0)
    if len(parts) == 1:
        return parts[0]
    m = _copy(parts[0])  # never mutate: the same lines are ordered twice (geometric and stream)
    for p in parts[1:]:
        m.text = m.text + " " + p.text
        m.x1, m.y0, m.y1 = max(m.x1, p.x1), min(m.y0, p.y0), max(m.y1, p.y1)
        m.size, m.bold = max(m.size, p.size), m.bold and p.bold
    m.clean = rp.clean_text(m.text)
    return m


def _rows(lines: list[Line]) -> list[Line]:
    """Join fragments printed on the same visual row (e.g. a '[12]' marker in its own block)."""
    rows: list[list[Line]] = []
    for l in sorted(lines, key=lambda l: (l.y0, l.x0)):
        if rows:
            r = rows[-1]
            top, bot = min(x.y0 for x in r), max(x.y1 for x in r)
            hmin = min(min(x.y1 - x.y0 for x in r), l.y1 - l.y0)
            if min(bot, l.y1) - max(top, l.y0) > 0.5 * hmin:
                r.append(l)
                continue
        rows.append([l])
    out: list[Line] = []
    for r in rows:  # within a row: left to right; only near neighbours merge (never across a gutter)
        r.sort(key=lambda l: l.x0)
        group = [r[0]]
        for l in r[1:]:
            right = max(x.x1 for x in group)
            if right - 1 <= l.x0 < right + 3 * max(group[-1].size, l.size):
                group.append(l)
            else:
                out.append(_merge_row(group))
                group = [l]
        out.append(_merge_row(group))
    return out


def _geo_order(lines: list[Line], w: float) -> list[Line]:
    """Reading order from geometry: one or two columns, full-width lines split the column bands."""
    if not lines:
        return []
    mid, tol = w / 2, 0.02 * w
    left = [l for l in lines if l.x1 <= mid + tol]
    right = [l for l in lines if l.x0 >= mid - tol and l not in left]
    if len(lines) < 8 or min(len(left), len(right)) < max(3, 0.1 * len(lines)):
        return _rows(lines)
    span = [l for l in lines if l not in left and l not in right]
    cuts = sorted(l.y0 for l in span)
    bands = defaultdict(lambda: ([], []))
    for l in left:
        l.col = 0
        bands[bisect_right(cuts, l.y0)][0].append(l)
    for l in right:
        l.col = 1
        bands[bisect_right(cuts, l.y0)][1].append(l)
    out = []
    span_sorted = sorted(span, key=lambda l: (l.y0, l.x0))
    for b in range(len(cuts) + 1):
        L, R = bands[b] if b in bands else ([], [])
        out += _rows(L) + _rows(R)
        if b < len(span_sorted):
            out.append(span_sorted[b])
    return out


def _stream_order(lines: list[Line]) -> list[Line]:
    out: list[Line] = []
    for b in sorted({l.block for l in lines}):
        out += _rows([l for l in lines if l.block == b])
    return out


# ---------------------------------------------------------------- headings and sections

_HEADS = """references|reference|bibliography|works cited|literature cited|cited literature|reference list|
list of references|sources|notes and references|references and notes|bibliography and references|
select bibliography|selected bibliography|further reading|literature|literatur|literaturverzeichnis|
quellenverzeichnis|quellen|literatur und quellen|références|références bibliographiques|bibliographie|
bibliografía|bibliografia|referencias|referencias bibliográficas|referências|referências bibliográficas|
riferimenti bibliografici|literatuur|literatuurlijst|litteratur|litteraturliste|litteraturförteckning|
kirjallisuus|referenser|referanser|bibliografi|kaynakça|kaynaklar|bibliografie|piśmiennictwo|literatura"""
HEAD_SET = frozenset(rp.compact(h) for h in _HEADS.replace("\n", "").split("|"))
_END = ("appendix", "appendices", "supplementary", "supplemental", "supportinginformation", "acknowledg",
        "authorcontributions", "abouttheauthor", "biograph", "index", "glossary", "abbreviations", "funding",
        "competinginterest", "conflictofinterest", "conflictsofinterest", "declarationof", "dataavailability",
        "codeavailability", "ethic", "authorinformation", "additionalinformation", "chapter", "endnotes",
        "footnotes", "vita", "curriculumvitae", "anhang", "annexe", "anexo", "danksagung", "remerciements",
        "agradecimientos", "figurecaptions", "tables", "notesoncontributors")
_NUM_PREFIX = re.compile(r"^\s*((?:\d{1,2}(?:\.\d{1,2})*|[IVXLC]{1,5}|[A-Z])[.):]?)\s+(.*?)\s*:?\s*$")
BIO_RE = re.compile(r"\breceived (?:the|his|her) (?:B\.?\s?S|M\.?\s?S|Ph\.?\s?D|B\.?\s?E|M\.?\s?E|B\.?\s?Sc|M\.?\s?Sc|B\.?\s?A|"
                    r"M\.?\s?A|Dipl|[A-Z][a-z]+'?s? degree|degree)|\((?:S|M|SM|F|LSM|GS|StM)'\d{2}\)")
_REFLIKE = re.compile(r"\b(?:1[5-9]|20)\d\d[a-z]?\b|10\.\d{4,9}/|^\s*\[\d{1,4}\]|^\s*\d{1,4}\.\s|\bet al\b|"
                      r"\b[A-Z]\.\s?,|\bpp?\.\s*\d|\bvol\.|\bdoi\b|https?://|\b[A-Z][a-z]+,\s+[A-Z]\.|"
                      r"\b(?:[Pp]roceedings|[Pp]roc\.|[Jj]ournal|[Cc]onference|[Tt]ransactions|[Ww]orkshop|[Ss]ymposium|arXiv|"
                      r"[Pp]reprint|[Ee]ditors?|[Pp]ages|[Pp]ress|[Aa]ssociation for|IEEE|ACM)\b|"
                      r"^[A-Z][a-z]+(?:[\s-][A-Z][a-z]+)*(?:\s[A-Z]\.)*\s[A-Z][\w'’\-]+,\s+(?:and\s+)?[A-Z]")
_IBID = re.compile(r"\b(?:ibid|op\.\s?cit|loc\.\s?cit)\b", re.I)


def reflike(text: str) -> bool:
    return bool(_REFLIKE.search(text))


def _styled(l: Line, body: float) -> bool:
    letters = [c for c in l.clean if c.isalpha()]
    return l.bold or l.size >= body + 0.8 or (len(letters) >= 4 and all(c.isupper() for c in letters))


def _gap_above(seq: list[Line], i: int) -> bool:
    if i == 0:
        return True
    p = seq[i - 1]
    return p.page != seq[i].page or p.col != seq[i].col or seq[i].y0 - p.y1 >= 0.8 * seq[i].size


def _heading_core(text: str) -> tuple[str, bool]:
    m = _NUM_PREFIX.match(text)
    if m and rp.compact(m.group(2)):
        return rp.compact(m.group(2)), True
    return rp.compact(text), False


def is_ref_heading(seq: list[Line], i: int, body: float) -> bool:
    l = seq[i]
    t = l.clean
    if not t or len(t) > 60 or t.endswith(".") or not t.lstrip("0123456789.IVXLC )")[:1].isupper():
        return False
    core, numbered = _heading_core(t)
    if core not in HEAD_SET:
        return False
    return _styled(l, body) or numbered or _gap_above(seq, i)


def is_end(seq: list[Line], i: int, body: float) -> bool:
    l = seq[i]
    t = l.clean
    if BIO_RE.search(t):
        return True
    if not t or len(t) > 80:
        return False
    core, numbered = _heading_core(t)
    styled = _styled(l, body)
    if core.startswith(_END) and (styled or numbered or _gap_above(seq, i)) and not reflike(t):
        return True
    if l.size >= body + 2 and not reflike(t) and len(t) > 2:
        return True
    return styled and numbered and not reflike(t) and len(t.split()) <= 10 and l.bold


def _validated(seq: list[Line], i: int, body: float) -> bool:
    nxt = []
    for j in range(i + 1, min(len(seq), i + 40)):
        if is_end(seq, j, body) or is_ref_heading(seq, j, body):
            break
        nxt.append(seq[j].clean)
        if len(nxt) >= 15:
            break
    return len(nxt) >= 2 and sum(reflike(t) for t in nxt) >= max(2, 0.4 * len(nxt))


def toc_pages(pages: list[list[Line]]) -> set[int]:
    out = set()
    for pno, lines in enumerate(pages[: max(8, len(pages) // 10)]):
        cores = [rp.compact(l.clean) for l in lines]
        leaders = sum(bool(re.search(r"(?:\.\s?){4,}\s*\d+\s*$", l.clean)) for l in lines)
        if any(c in ("contents", "tableofcontents", "inhaltsverzeichnis", "tabledesmatieres", "indice", "sommaire")
               for c in cores) or leaders >= 5:
            out.add(pno)
    return out


def find_sections(seq: list[Line], body: float, toc: set[int]) -> list[dict]:
    heads = [i for i in range(len(seq)) if seq[i].page not in toc and is_ref_heading(seq, i, body)
             and _validated(seq, i, body)]
    sections = []
    for n, i in enumerate(heads):
        stop = heads[n + 1] if n + 1 < len(heads) else len(seq)
        end = next((j for j in range(i + 1, stop) if is_end(seq, j, body)), stop)
        sections.append({"heading": seq[i].clean, "inferred": False, "lines": seq[i + 1:end],
                         "after": [seq[j].clean for j in range(end, min(end + 3, len(seq)))]})
    if not sections and seq:  # no heading, numbered list (e.g. physics letters): the last [1]/1. that starts 1,2,3...
        for i in range(len(seq) - 1, int(0.3 * len(seq)) - 1, -1):
            if re.match(r"\s*(?:\[1\]|\(1\)|1\.)\s", seq[i].clean + " ") or seq[i].sup == "1":
                num = _numbered(seq[i:i + 80])
                if num and num[1] != "label" and len(num[2]) >= 5:
                    end = next((j for j in range(i + 1, len(seq)) if is_end(seq, j, body) or is_ref_heading(seq, j, body)), len(seq))
                    sections.append({"heading": None, "inferred": True, "lines": seq[i:end],
                                     "after": [l.clean for l in seq[end:end + 3]]})
                    break
    if not sections and seq:  # no heading: trailing run of reference-like lines
        flags = [reflike(l.clean) for l in seq]
        e = max((i for i, f in enumerate(flags) if f), default=-1)
        if e >= 0:
            s, quiet = e, 0
            for i in range(e, -1, -1):
                if is_end(seq, i, body) or is_ref_heading(seq, i, body):
                    break
                quiet = 0 if flags[i] else quiet + 1
                if quiet > 4:
                    break
                if flags[i]:
                    s = i
            if e - s + 1 >= 10 and s >= 0.6 * len(seq):
                sections.append({"heading": None, "inferred": True, "lines": seq[s:e + 1],
                                 "after": [l.clean for l in seq[e + 1:e + 4]]})
    return sections


# ---------------------------------------------------------------- splitting into entries

_NUM_STYLES = (("bracket", re.compile(r"^\s*\[(\d{1,4})\]\s*")), ("paren", re.compile(r"^\s*\((\d{1,4})\)\s+")),
               ("dot", re.compile(r"^\s*(\d{1,4})\.\s+")), ("plain", re.compile(r"^\s*(\d{1,4})\s+(?=\S)")))
_CAPS = "A-ZÀ-ÖØ-ÞĀ-ſ"
AUTHOR_START = re.compile(
    rf"^(?:(?:(?:van|von|de|der|den|la|le|di|da|du|del|della|dos|ter|'t)\s+)*[{_CAPS}][\w'’\-]+,\s*(?:[{_CAPS}]\.|[{_CAPS}][a-z]+)"
    rf"|(?:[{_CAPS}]\.\s?-?){{1,3}}\s*[{_CAPS}][\w'’\-]+|[{_CAPS}][\w'’\-]+\s+[{_CAPS}]{{1,3}}[,.]"
    rf"|[{_CAPS}][a-z]+(?:[\s-][{_CAPS}][a-z]+)*(?:\s[{_CAPS}]\.)*\s[{_CAPS}][\w'’\-]+,"
    rf"|[—–_-]{{2,}}|[{_CAPS}][\w&'’\-\s]{{2,60}}\.\s*\(?(?:1[5-9]|20)\d\d)")


_LABEL = re.compile(r"^\s*\[([A-Za-z][A-Za-z+\-.\s]{0,16}\d{2,4}[a-z]?)\]\s*")


def _numbered(lines: list[Line]):
    best = None
    for style, rx in _NUM_STYLES + (("sup", None),):
        starts, expected, gaps, restarts = [], None, [], 0
        for i, l in enumerate(lines):
            if rx is None:
                if not l.sup.isdigit():
                    continue
                n, rest = int(l.sup), l.clean
            else:
                m = rx.match(l.clean)
                if not m:
                    continue
                n, rest = int(m.group(1)), l.clean[m.end():]
            if expected is None:
                ok = i <= 3
            elif n == expected:
                ok = True
            elif n == 1 and len(starts) >= 3:
                ok, restarts = True, restarts + 1
            elif expected < n <= expected + 3:
                ok = True
                gaps.append([expected, n - 1])
            else:
                ok = False
            if ok:
                starts.append((i, str(n), rest))
                expected = n + 1
        score = len(starts) - 3 * len(gaps)
        if len(starts) >= 3 and (best is None or score > best[0]):
            best = (score, style, starts, gaps, restarts)
    labels = [(i, m.group(1).replace(" ", ""), l.clean[m.end():]) for i, l in enumerate(lines) if (m := _LABEL.match(l.clean))]
    if len(labels) >= 3 and labels[0][0] <= 3 and (best is None or len(labels) > best[0]):
        best = (len(labels), "label", labels, [], 0)  # alphanumeric keys: [VSP+17], [Knu84]
    return best


def _join(parts: list[str]) -> str:
    out = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if not out:
            out = p
        elif (re.search(r"(?:https?://|www\.|10\.\d{4,9}/)\S*$", out) and not out.endswith((",", ";"))
              and re.match(r"[\w./\-#?=&%~:;()]+", p) and not re.match(r"[A-Z][a-z]+\b", p)) or out.endswith("/"):
            out += p  # a DOI/URL broken across lines
        elif out.endswith("-") and p[:1].islower() and not re.search(r"\d-$", out):
            out = out[:-1] + p  # syllable split: learn-/ing
        elif out.endswith("-"):
            out += p  # compound: Müller-/Lüdenscheidt
        else:
            out += " " + p
    return out


def _unnumbered_starts(lines: list[Line]) -> list[int]:
    groups = defaultdict(list)
    for i, l in enumerate(lines):
        groups[(l.page, l.col)].append(i)
    left = {}
    for g, idxs in groups.items():
        xs = Counter(round(lines[i].x0) for i in idxs)
        common = [x for x, c in xs.items() if c >= 2]
        left[g] = min(common) if common else min(xs)
    ind = [lines[i].x0 - left[(lines[i].page, lines[i].col)] > max(2.5, 0.3 * lines[i].size) for i in range(len(lines))]
    flush = [i for i in range(len(lines)) if not ind[i]]
    inden = [i for i in range(len(lines)) if ind[i]]
    if flush and inden:
        def gap_before(idx):
            g = [lines[i].y0 - lines[i - 1].y1 for i in idx if i and lines[i].page == lines[i - 1].page
                 and lines[i].col == lines[i - 1].col]
            return sum(g) / len(g) if g else None
        rate = lambda idx: sum(bool(AUTHOR_START.match(lines[i].clean)) for i in idx) / len(idx)
        gf, gi = gap_before(flush), gap_before(inden)
        size = sorted(l.size for l in lines)[len(lines) // 2]
        if gf is not None and gi is not None and abs(gf - gi) > 0.3 * size:
            starts = flush if gf > gi else inden  # entries are separated by extra space
        else:
            starts = flush if rate(flush) >= rate(inden) else inden
        starts = [i for i in starts if not lines[i].clean[:1].islower()]
        return sorted(set([0] + starts))
    gaps = [lines[i].y0 - lines[i - 1].y1 for i in range(1, len(lines))
            if lines[i].page == lines[i - 1].page and lines[i].col == lines[i - 1].col]
    med = sorted(gaps)[len(gaps) // 2] if gaps else 0
    starts = [0]
    for i in range(1, len(lines)):
        p, l = lines[i - 1], lines[i]
        same = p.page == l.page and p.col == l.col
        if same and l.y0 - p.y1 > med + 0.4 * l.size:
            starts.append(i)
        elif AUTHOR_START.match(l.clean) and p.clean.endswith((".", ")")):
            starts.append(i)
    return starts


def _bundle(text: str) -> list[str]:
    """'A, Phys. Rev. 1, 2 (2000); B, ibid. 3, 4 (2001)' -> two works (physics style)."""
    if ";" not in text or len(rp.VVP_PAREN_RE.findall(text)) < 2:
        return [text]
    parts, out = [p.strip() for p in text.split(";")], []
    for p in parts:
        if out and not rp.VVP_PAREN_RE.search(p) and not re.search(r"\bibid\b", p, re.I):
            out[-1] += "; " + p
        else:
            out.append(p)
    for i in range(1, len(out)):
        prev = rp.VVP_PAREN_RE.search(out[i - 1])
        if prev and re.search(r"\bibid\.?", out[i], re.I):
            out[i] = re.sub(r"\bibid\.?", rp._venue_tail(prev.group(1)) or "", out[i], flags=re.I)
    return out if len(out) > 1 else [text]


_CAPTION = re.compile(r"^(?:Table|Figure|Fig\.|Tab\.|Algorithm|Listing)\s*[A-Z]?\d+[.:]", re.I)


def order_suspicious(checks: dict, n: int) -> bool:
    """A few alphabetical-order breaks hint at a reading-order error; ~50% just means citation order."""
    inv = checks.get("order_inversions", 0)
    return inv > 2 and 0.1 < inv / max(n, 1) < 0.35


def split_entries(lines: list[Line], inferred: bool = False) -> dict:
    num = _numbered(lines)
    entries, dropped = [], []
    if num:
        _, style, starts, gaps, restarts = num
        bounds = [(s[0], s[1], s[2]) for s in starts]
        if bounds[0][0] > 0:
            dropped.append(_join([l.clean for l in lines[: bounds[0][0]]]))
        for k, (i, n, rest) in enumerate(bounds):
            j = bounds[k + 1][0] if k + 1 < len(bounds) else len(lines)
            if inferred and k + 1 == len(bounds) and j - i > 12:  # no heading means no known end: cap the last entry
                dropped.append(_join([l.clean for l in lines[i + 12:j]])[:2000])
                j = i + 12
            entries.append({"n": n, "page": lines[i].page + 1, "text": _join([rest] + [l.clean for l in lines[i + 1:j]])})
        checks = {"style": style, "gaps": gaps, "restarts": restarts}
    else:
        starts = _unnumbered_starts(lines)
        for k, i in enumerate(starts):
            j = starts[k + 1] if k + 1 < len(starts) else len(lines)
            entries.append({"n": None, "page": lines[i].page + 1, "text": _join([l.clean for l in lines[i:j]])})
        keys = [rp.fold(rp.first_surname(e["text"]) or e["text"][:8]) for e in entries]
        inv = sum(1 for a, b in zip(keys, keys[1:]) if a > b)
        checks = {"style": "unnumbered", "order_inversions": inv}
    out, prev = [], None
    for e in entries:
        m = rp.REPEATED_AUTHOR_RE.match(e["text"])
        flags = []
        if m and prev:
            e["text"] = rp.author_block(prev) + " " + e["text"][m.end():]
            flags.append("repeated_author")
        if BIO_RE.search(e["text"]):
            dropped.append(e["text"])
            break
        body = e["text"].replace(" ", "")
        if _CAPTION.match(e["text"]) or (body and sum(c.isalpha() for c in body) < 0.5 * len(body) and not reflike(e["text"])):
            dropped.append(e["text"])  # a float (table row / caption) printed inside the list: reported, not an entry
            continue
        prev = e["text"]
        parts = _bundle(e["text"])
        for s, txt in enumerate(parts):
            f = list(flags) + (["bundled"] if len(parts) > 1 else [])
            if len(txt) > 1500:
                f.append("possible_merged")
            if len(txt) < 25:
                f.append("fragment")
            n = e["n"] if len(parts) == 1 or e["n"] is None else f"{e['n']}{chr(97 + s)}"
            out.append({"n": n, "page": e["page"], "text": txt, "flags": f})
    return {"entries": out, "checks": checks, "dropped": dropped}


def _quality(sections: list[dict]) -> int:
    q = 0
    for s in sections:
        c = s["checks"]
        q += len(s["entries"]) - 3 * len(c.get("gaps", [])) - 3 * c.get("order_inversions", 0)
    return q


# ---------------------------------------------------------------- identity card

_TITLE_STOP = re.compile(r"^(?:article|research article|original article|review article|review|open access|letter|"
                         r"research|report|preprint|short communication|communication|editorial|perspective|"
                         r"technical report|working paper|thesis|dissertation|chapter \d+|contents)$|journal of|"
                         r"proceedings|\bvol\.|\bissn\b|\bdoi\b|https?://|www\.|©|copyright|elsevier|springer|"
                         r"available online|contents lists|downloaded from|\barxiv\b", re.I)


def _plausible_meta_title(t: str, paths: list[str]) -> bool:
    if len(rp.compact(t)) < 10 or len(t.split()) < 2:
        return False
    if re.search(r"^microsoft (?:word|powerpoint)|\.(?:docx?|pdf|tex|dvi|indd|rtf)\s*$|^untitled", t, re.I):
        return False
    stems = {rp.compact(p.rsplit("/", 1)[-1].rsplit(".", 1)[0]) for p in paths}
    return rp.compact(t) not in stems


def _surname_from_authorline(text: str) -> str | None:
    first = re.split(r"⁣|[,;&·•∗*†‡§¶]|\band\b|\s{2,}|\d", text, maxsplit=1)[0]
    toks = [t for t in first.split() if t]
    if not 2 <= len(toks) <= 5 or not all(t[:1].isupper() or t.lower() in rp.PARTICLES for t in toks):
        return None
    if re.search(r"universit|institut|department|school|college|laborator|abstract|@", text, re.I):
        return None
    j = len(toks) - 1
    while j > 0 and toks[j - 1].lower() in rp.PARTICLES:
        j -= 1
    return " ".join(toks[j:]).strip(".")


def identity(pages: list[list[Line]], raw: dict, body: float, paths: list[str], ref_lines: set, cited_ids: set) -> dict:
    meta = raw.get("meta", {})
    first_pages = [l for p in pages[:2] for l in p]
    p1 = [l for l in (pages[0] if pages else []) if not l.rot] or [l for l in (pages[1] if len(pages) > 1 else []) if not l.rot]
    notes = []
    # identifiers: arXiv margin stamp, labelled or header/footer DOIs; never ones the document itself cites
    def margin(l: Line) -> bool:
        h = raw["pages"][l.page]["h"]
        return l.rot or l.y0 < 0.12 * h or l.y1 > 0.88 * h

    cand = [l for l in first_pages if id(l) not in ref_lines]
    arxiv, year = None, None
    for l in cand:
        m = re.search(r"arXiv:\s*(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?", l.clean)
        if m and margin(l) and rp.find_arxiv("arXiv:" + m.group(1)) not in cited_ids:
            arxiv = rp.find_arxiv("arXiv:" + m.group(1))
            ym = re.search(r"\b(?:19|20)\d\d\b", l.clean[m.end():])
            year = int(ym.group(0)) if ym else None
            break
    labelled, unlabelled = [], []
    for l in cand:
        for d in rp.find_dois(l.clean):
            if d in cited_ids:
                continue
            if re.search(r"\bdoi\b|doi\.org", l.clean, re.I):
                labelled.append(d)
            elif margin(l):
                unlabelled.append(d)
    doi = None
    xmp = [d for d in raw.get("xmp_dois", []) if d not in cited_ids]
    if xmp:
        doi = xmp[0]
    elif len(set(labelled)) == 1:
        doi = labelled[0]
    elif labelled and all(d.startswith(min(labelled, key=len)) for d in labelled):
        doi = min(labelled, key=len)  # '10.1093/x/btz682' and its URL form '10.1093/x/btz682/5566506'
    elif not labelled and len(set(unlabelled)) == 1:
        doi = unlabelled[0]
    elif len(set(labelled)) > 1:
        notes.append(f"several DOIs on the first pages ({', '.join(sorted(set(labelled))[:3])}); none chosen")
    if doi and doi.startswith("10.48550/arxiv."):
        arxiv, doi = arxiv or rp.find_arxiv(doi), None
    # title: the top-most block of large rows on page 1 that looks like a title (small caps vary in size)
    title, tsize, tblock = None, 0.0, []
    rows = _rows([l for l in p1])
    h = max((l.y1 for l in rows), default=1)
    cands = [l for l in rows if l.y0 < 0.7 * h and sum(c.isalpha() for c in l.clean) >= 2]
    for size in sorted({round(l.size * 2) / 2 for l in cands}, reverse=True):
        for i, start in enumerate(cands):
            if abs(start.size - size) > 0.6:
                continue
            block = [start]
            for l in cands[i + 1:]:
                caps = all(c.isupper() for c in l.clean if c.isalpha()) and all(c.isupper() for c in start.clean if c.isalpha())
                if (l.size >= 0.9 * size or (caps and l.size >= 0.7 * size)) and l.y0 - block[-1].y1 < 1.6 * size and len(block) < 4:
                    block.append(l)
                elif l.y0 > block[-1].y1:
                    break
            text = rp.clean_text(" ".join(l.clean for l in block))
            if 2 <= len(text.split()) <= 40 and not _TITLE_STOP.search(text) and sum(c.isdigit() for c in text) < 0.3 * len(text):
                title, tsize, tblock = text, size, block
                break
        if title:
            break
    mtitle = meta.get("title", "")
    meta_ok = _plausible_meta_title(mtitle, paths)
    agree = bool(title and meta_ok and fuzz.ratio(rp.compact(title), rp.compact(mtitle)) >= 90)
    if not title and meta_ok:
        title = rp.clean_text(mtitle)
        notes.append("title from PDF metadata only")
    elif title and meta_ok and not agree:
        notes.append(f"PDF metadata title differs: {mtitle[:120]}")
    # authors: every name in the rows between the title and the abstract (who is first is not needed)
    first, author_keys = None, set()
    if tblock:
        below = [l for l in rows if l.y0 > tblock[-1].y1 - 1 and l.size < tsize]
        for l in below[:14]:
            if re.match(r"(?:abstract|summary|keywords|introduction|1\s)", rp.fold(l.clean)) or len(l.clean) > 160:
                break
            for w in re.findall(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*", l.text.replace("\u2063", " ")):
                if w[:1].isupper() and len(w) >= 2:
                    author_keys |= rp.surname_keys(w)
            first = first or _surname_from_authorline(l.text)
    mauth = meta.get("author", "")
    msur = None
    if mauth and not re.search(r"^(?:admin|user|owner|unknown|author)$", mauth, re.I):
        for w in re.findall(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*", mauth):
            if w[:1].isupper() and len(w) >= 2:
                author_keys |= rp.surname_keys(w)
        toks = re.split(r"[,;]|\band\b", mauth)[0].split()
        msur = toks[-1] if len(toks) >= 2 else None
    if not first and msur:
        first = msur
    # year and the venue/volume/page line physics journals print on page 1
    p1all = " \n ".join(l.clean for l in (pages[0] if pages else []))
    if not year:
        for rx in (r"published(?: online)?:?\s[^\n]{0,40}?\b((?:19|20)\d\d)\b", r"(?:©|\(c\)|copyright)\s*((?:19|20)\d\d)",
                   r"accepted:?\s[^\n]{0,40}?\b((?:19|20)\d\d)\b", r"received:?\s[^\n]{0,40}?\b((?:19|20)\d\d)\b"):
            m = re.search(rx, p1all, re.I)
            if m:
                year = int(m.group(1))
                break
    venue = vol = page = vyear = None
    for l in (pages[0] if pages else []):
        m = rp.VVP_PAREN_RE.search(l.clean)
        if m and len(l.clean) < 120:
            venue, vol, page = rp._venue_tail(m.group(1)), m.group(2), m.group(3).lstrip("0") or "0"
            vyear = int(m.group(5))
            break
    years = {y for y in (year, vyear) if y}
    if arxiv:  # first-version year from the identifier; the margin stamp shows the latest version
        m = re.match(r"(\d{2})\d{2}\.|[a-z\-]+/(\d{2})", arxiv)
        yy = int(m.group(1) or m.group(2))
        years.add(2000 + yy if yy < 90 else 1900 + yy)
    if any(p.get("ocr") for p in raw["pages"][:2]):
        conf = "low"  # OCR'd first pages: font sizes (and so the title) are guesses
        notes.append("identity read from OCR text")
    elif title and (doi or arxiv) and (agree or tsize >= body + 2):
        conf = "high"
    elif title and tsize >= body + 1.5 and not any("differs" in n or "several" in n for n in notes):
        conf = "medium"
    else:
        conf = "low"
    return {"title": title, "first_author": first, "author_keys": sorted(author_keys), "years": sorted(years),
            "year": year or vyear or (min(years) if years else None), "doi": doi, "arxiv": arxiv, "venue": venue,
            "volume": vol, "page": page, "confidence": conf, "notes": notes, "paths": paths,
            "meta_title": mtitle or None, "title_size": tsize, "body_size": body}


# ---------------------------------------------------------------- whole document

def analyze(raw: dict, sha: str, paths: list[str], decisions: dict | None = None) -> dict:
    """Pure: raw extraction -> identity, sections, entries and status. decisions: per-doc overrides."""
    decisions = decisions or {}
    key = "doc:" + sha[:12]
    doc = {"key": key, "sha": sha, "paths": paths, "status": "ok", "notes": list(raw.get("warnings", [])),
           "sections": [], "pages": len(raw.get("pages", []))}
    base_ident = {"title": None, "first_author": None, "year": None, "doi": None, "arxiv": None, "venue": None,
                  "volume": None, "page": None, "confidence": "none", "notes": [], "paths": paths}
    if raw.get("error"):
        doc["status"] = "encrypted" if raw["error"] == "encrypted" else "corrupt"
        doc["notes"].append(raw["error"])
        doc["identity"] = dict(base_ident, **_identity_override(decisions))
        return doc
    pages = [[Line(pno, r) for r in p["lines"]] for pno, p in enumerate(raw["pages"])]
    alltext = " ".join(l.text for p in pages for l in p)
    chars = len(alltext)
    if chars < 50 * max(1, len(pages)) and sum(p["img"] for p in raw["pages"]):
        doc["status"] = "no_text_layer"
    elif chars and (alltext.count("�") + alltext.count("(cid:") + sum(0xE000 <= ord(c) <= 0xF8FF for c in alltext)) > 0.05 * chars:
        doc["status"] = "garbled_text"
    sizes = Counter()
    for p in pages:
        for l in p:
            sizes[round(l.size * 2) / 2] += len(l.clean)
    body = sizes.most_common(1)[0][0] if sizes else 10.0
    # running headers/footers and page numbers
    n = len(pages)
    hdr = Counter()
    for pno, p in enumerate(pages):
        h = raw["pages"][pno]["h"]
        hdr.update({re.sub(r"\d+", "#", rp.fold(l.clean)) for l in p if l.y0 < 0.09 * h or l.y1 > 0.91 * h})
    bodies = []
    for pno, p in enumerate(pages):
        h = raw["pages"][pno]["h"]
        keep = []
        for l in p:
            if l.rot:
                continue
            if l.y0 < 0.09 * h or l.y1 > 0.91 * h:
                if n >= 2 and hdr[re.sub(r"\d+", "#", rp.fold(l.clean))] >= max(2, 0.3 * n):
                    continue
                if re.fullmatch(r"(?:page\s+)?(?:\d{1,4}|[ivxlcdm]{1,7})(?:\s+of\s+\d+)?", l.clean, re.I):
                    continue
            keep.append(l)
        bodies.append(keep)
    toc = toc_pages(bodies)
    # try both reading orders, keep the one whose reference lists check out best
    best = None
    for name in ("geo", "stream"):
        seq = []
        for pno, p in enumerate(bodies):
            seq += _geo_order(p, raw["pages"][pno]["w"]) if name == "geo" else _stream_order(p)
        if decisions.get("ref_pages"):
            secs = _override_sections(seq, decisions["ref_pages"], body)
        elif decisions.get("no_bibliography"):
            secs = []
        else:
            secs = find_sections(seq, body, toc)
        for s in secs:
            s.update(split_entries(s["lines"], s["inferred"]))
        q = _quality(secs)
        if best is None or q > best[0]:
            best = (q, name, secs, seq)
    _, order, secs, seq = best
    ref_lines = {id(l) for s in secs for l in s["lines"]}
    for k, s in enumerate(secs):
        if s.get("inferred") and len(s["entries"]) < 5:
            continue
        pg = [l.page + 1 for l in s["lines"]]
        doc["sections"].append({"list_id": f"{key}#{k}", "heading": s["heading"], "inferred": s["inferred"],
                                "pages": [min(pg), max(pg)] if pg else None, "checks": s["checks"],
                                "entries": s["entries"], "dropped": s["dropped"], "after": s.get("after", [])})
    doc["order"] = order
    cited = set()
    for s in doc["sections"]:
        for e in s["entries"]:
            cited.update(rp.find_dois(e["text"]))
            if rp.find_arxiv(e["text"]):
                cited.add(rp.find_arxiv(e["text"]))
    ident = identity(pages, raw, body, paths, ref_lines, cited)
    ident.update(_identity_override(decisions))
    doc["identity"] = ident
    if doc["status"] == "ok" and not doc["sections"]:
        doc["status"] = "footnote_style" if len(_IBID.findall(alltext)) >= 3 else "no_bibliography"
        doc["candidates"] = [{"page": l.page + 1, "text": l.clean} for l in seq
                             if len(l.clean) < 60 and (rp.compact(l.clean) in HEAD_SET or l.bold)][-15:]
    return doc


def _identity_override(decisions: dict) -> dict:
    o = decisions.get("identity")
    if not o:
        return {}
    keep = {k: o[k] for k in ("title", "first_author", "year", "doi", "arxiv", "venue", "volume", "page") if k in o}
    if keep.get("doi"):
        keep["doi"] = rp.normalize_doi(keep["doi"])
    keep["confidence"] = "decided"
    return keep


def _override_sections(seq: list[Line], ranges: list, body: float) -> list[dict]:
    pages = {p - 1 for a, b in ranges for p in range(int(a), int(b) + 1)}
    lines = [l for l in seq if l.page in pages]
    for i, l in enumerate(lines):
        if is_ref_heading(lines, i, body):
            lines = lines[i + 1:]
            break
    return [{"heading": "(pages set by decision)", "inferred": False, "lines": lines, "after": []}] if lines else []

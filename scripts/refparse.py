"""Pure text functions: normal forms, identifiers and best-effort reference fields.

Everything here is deterministic and side-effect free so each edge case can be
unit-tested on its own (tests/test_refparse.py). Linking never depends on the
best-effort fields alone: see resolve.py for how they are used.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from urllib.parse import unquote

MAX_YEAR = 2035  # shortcut: fixed upper bound for plausible years, raise it after 2034

# ---------------------------------------------------------------- cleaning

_PUNCT = str.maketrans({
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"', "\u00ab": '"', "\u00bb": '"',
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'", "\u00b4": "'",
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2015": "-",
    "\u2212": "-", "\u00ad": "", "\u200b": "", "\ufeff": "", "\u2063": " ", "\u00a0": " ",
})
_TEX_ACC = {'"': "\u0308", "'": "\u0301", "`": "\u0300", "^": "\u0302", "~": "\u0303",
            "=": "\u0304", ".": "\u0307", "u": "\u0306", "v": "\u030c", "H": "\u030b",
            "c": "\u0327", "k": "\u0328", "r": "\u030a"}
_TEX_ACC_RE = re.compile(r"\{?\\([\"'`^~=.])\s*\{?\s*([A-Za-z])\s*\}?\}?")
_TEX_LACC_RE = re.compile(r"\{?\\([uvHckr])\s*\{\s*([A-Za-z])\s*\}\}?")
_TEX_SYM = {r"\ss": "ß", r"\o": "ø", r"\O": "Ø", r"\ae": "æ", r"\AE": "Æ", r"\oe": "œ",
            r"\OE": "Œ", r"\l": "ł", r"\L": "Ł", r"\aa": "å", r"\AA": "Å", r"\i": "ı",
            r"\&": "&", r"\%": "%", r"\_": "_", r"\$": "$"}
_TEX_SYM_RE = re.compile(r"\{?(" + "|".join(re.escape(k) for k in sorted(_TEX_SYM, key=len, reverse=True)) + r")(?![A-Za-z])\}?")
_TEX_CMD_RE = re.compile(r"\\(?:textit|textbf|emph|textsc|textrm|mathrm|mbox|url|href)\s*\{([^{}]*)\}")


def detex(s: str) -> str:
    if "\\" not in s and "{" not in s:
        return s
    s = _TEX_CMD_RE.sub(r"\1", s)
    s = _TEX_ACC_RE.sub(lambda m: unicodedata.normalize("NFC", m.group(2) + _TEX_ACC[m.group(1)]), s)
    s = _TEX_LACC_RE.sub(lambda m: unicodedata.normalize("NFC", m.group(2) + _TEX_ACC[m.group(1)]), s)
    s = _TEX_SYM_RE.sub(lambda m: _TEX_SYM[m.group(1)], s)
    return s.replace("{", "").replace("}", "")


def clean_text(s: str) -> str:
    """NFKC (expands ﬁ/ﬂ ligatures), plain quotes/dashes, LaTeX residue, single spaces."""
    s = unicodedata.normalize("NFKC", s or "").translate(_PUNCT)
    s = detex(s)
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- folding

_SPECIAL = {"ß": "ss", "ẞ": "ss", "ø": "o", "Ø": "o", "æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe",
            "ł": "l", "Ł": "l", "đ": "d", "Đ": "d", "ð": "d", "Ð": "d", "þ": "th", "Þ": "th", "ı": "i"}
_GERMAN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"})


@lru_cache(maxsize=None)
def _fold_char(ch: str) -> str:
    if ch in _SPECIAL:
        return _SPECIAL[ch]
    d = unicodedata.normalize("NFKD", ch)
    return "".join(c for c in d if not unicodedata.combining(c)).casefold()


def fold(s: str) -> str:
    """Casefold and strip diacritics: Müller -> muller, Ø -> o."""
    return "".join(_fold_char(c) for c in s)


def compact(s: str) -> str:
    """fold() keeping only letters/digits: robust to hyphenation, spacing and punctuation."""
    return "".join(c for c in fold(s) if c.isalnum())


def compact_map(s: str) -> tuple[str, list[int]]:
    """compact() plus, for each output char, the index of the source char in s."""
    out, idx = [], []
    for i, ch in enumerate(s):
        for c in _fold_char(ch):
            if c.isalnum():
                out.append(c)
                idx.append(i)
    return "".join(out), idx


_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
STOPWORDS = frozenset("""a an the of and or for in on at to by with from into as is are be via its
their our your this that these those using use based towards toward between within without over under
de der die das und la le les des du di da del della et en y el los las""".split())


def words(s: str) -> list[str]:
    return _WORD_RE.findall(fold(s))


def content_words(s: str) -> list[str]:
    return [w for w in words(s) if len(w) >= 3 and w not in STOPWORDS and not w.isdigit()]


# ---------------------------------------------------------------- names

PARTICLES = frozenset("van von der den de del della dei di da du des le la los las dos das do ter ten "
                      "af al el bin ibn zu vom zum zur y st 't".split())


def surname_keys(name: str | None) -> frozenset:
    """Comparable keys for a surname: diacritics folded, German transliteration, particles optional.

    Müller -> {muller, mueller}; Mueller -> {mueller}; 'van der Berg' -> {vanderberg, berg}.
    """
    if not name:
        return frozenset()
    ws = re.findall(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*", name)
    if not ws:
        return frozenset()
    core = [w for w in ws if w.lower() not in PARTICLES] or ws
    keys = set()
    for variant in ("".join(ws), "".join(core)):
        keys.add(compact(variant))
        keys.add(compact(variant.translate(_GERMAN)))
    return frozenset(k for k in keys if len(k) >= 2)


_CAP = "A-ZÀ-ÖØ-Þ\u0100-\u017f"
_INITIALS_RE = re.compile(rf"^(?:[{_CAP}]\.?-?){{1,3}}\.?$")
_ORG_WORDS = frozenset("organization organisation association institute society agency department ministry council "
                       "committee office bureau group consortium foundation university commission service board "
                       "center centre collaboration corporation inc ltd team project nations union federation "
                       "academy authority network initiative program programme".split())


def _is_initials(tok: str) -> bool:
    t = tok.strip(".,;")
    return bool(t) and (bool(_INITIALS_RE.match(tok.strip(",;"))) or (t.isupper() and len(t) <= 3 and t.isalpha()))


def _is_cap(tok: str) -> bool:
    return bool(tok) and tok[0].isupper()


def first_surname(text: str) -> str | None:
    """First author's surname, or None when unsure (unknown is safer than wrong)."""
    t = re.sub(r"^[\s\-_.,;:*]+", "", text)
    head = re.split(r"\(\s*(?:1[5-9]|20)\d\d|\"|\b(?:1[5-9]|20)\d\d\b", t, maxsplit=1)[0][:160]
    if not head.strip():
        return None
    toks = head.split()
    if not toks:
        return None
    # "J. A. Smith" / "J.-P. Sartre" / "J Smith"
    if _is_initials(toks[0]) and len(toks) > 1:
        i = 0
        while i < len(toks) and _is_initials(toks[i]):
            i += 1
        parts = []
        while i < len(toks) and toks[i].lower() in PARTICLES:
            parts.append(toks[i])
            i += 1
        if i < len(toks) and _is_cap(toks[i]):
            parts.append(toks[i])
            return re.sub(r"[.,;:]+$", "", " ".join(parts)) or None
        return None
    # first author block: up to the first comma / " and " / "&" / ". "
    m = re.match(r"^(.*?)(?:,|\s&\s|\sand\s|;|(?<=[a-z\u00df-\u00ff])\.\s)", head + ",")  # never cut after an initial
    block = (m.group(1) if m else head).strip()
    btoks = [b for b in block.split() if b]
    if not btoks:
        return None
    lw = [b.strip(".") for b in btoks]
    if any(w.lower() in _ORG_WORDS for w in lw) and len(lw) >= 2:
        return " ".join(lw)  # organisation as author
    if not all(_is_cap(b) or b.lower() in PARTICLES for b in btoks):
        if len(btoks) >= 2 and _is_cap(btoks[0]) and not _is_initials(btoks[0]) and _is_initials(btoks[1]):
            return btoks[0].strip(".")  # single-author Vancouver: "Smith J. Title of the paper"
        return None
    if len(btoks) == 1:  # "Smith, J." / "SMITH, J."
        return btoks[0].strip(".") or None
    if all(b.lower() in PARTICLES for b in btoks[:-1]):  # "van der Berg, J."
        return " ".join(btoks).strip(".")
    if _is_initials(btoks[-1]) and not _is_initials(btoks[0]):  # Vancouver "Smith JA", "van Gogh V"
        j = next(i for i in range(len(btoks)) if _is_initials(btoks[i]))
        return " ".join(btoks[:j]).strip(".") or None
    if _is_initials(btoks[0]):
        return None
    if 2 <= len(btoks) <= 6:  # "John Smith", "Samuel R. Bowman", "Peter F Brown", "Quoc Le", "Ludwig van Beethoven"
        j = len(btoks) - 1
        while j - 1 >= 1 and btoks[j - 1].lower() in PARTICLES:
            j -= 1
        return " ".join(btoks[j:]).strip(".")
    return None


# ---------------------------------------------------------------- identifiers

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"\[\]{}|\\^`]+", re.I)  # <> allowed: old Wiley SICI DOIs
_PREPRINT_DOI = ("10.48550/", "10.2139/", "10.31219/", "10.31234/", "10.31235/", "10.26434/",
                 "10.20944/", "10.21203/", "10.22541/", "10.36227/")
_BIORXIV_RE = re.compile(r"^10\.1101/(?:\d{4}\.\d{2}\.\d{2}\.)?\d+(?:v\d+)?$")


def normalize_doi(d: str | None) -> str | None:
    if not d:
        return None
    d = unquote(d).strip().lower()
    d = re.sub(r"^(?:https?://)?(?:dx\.)?doi\.org/|^doi:\s*", "", d)
    while d and d[-1] in ".,;:'\"":
        d = d[:-1]
    while d.endswith(")") and d.count("(") < d.count(")"):
        d = d[:-1]
    return d if re.match(r"^10\.\d{4,9}/\S+$", d) else None


def is_preprint_doi(d: str | None) -> bool:
    return bool(d) and (d.startswith(_PREPRINT_DOI) or bool(_BIORXIV_RE.match(d)))


_ARXIV_ARCHIVES = ("astro-ph|cond-mat|gr-qc|hep-ex|hep-lat|hep-ph|hep-th|math-ph|nlin|nucl-ex|nucl-th|physics|"
                   "quant-ph|math|cs|q-bio|q-fin|stat|eess|econ|chao-dyn|solv-int|patt-sol|adap-org|comp-gas|"
                   "chem-ph|alg-geom|dg-ga|funct-an|q-alg|mtrl-th|supr-con|acc-phys|ao-sci|atom-ph|bayes-an|"
                   "plasm-ph|cmp-lg")
ARXIV_NEW_RE = re.compile(
    r"(?:arxiv(?:[\s:.,-]+(?:preprint|e-?prints?|arxiv))*[\s:.,/-]*|arxiv\.org/(?:abs|pdf)/|\babs/|10\.48550/arxiv\.)"
    r"(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
ARXIV_OLD_RE = re.compile(r"\b(" + _ARXIV_ARCHIVES + r")(?:\.[A-Za-z]{2})?/(\d{7})(?:v\d+)?\b", re.I)


def find_arxiv(text: str) -> str | None:
    for m in ARXIV_NEW_RE.finditer(text):
        aid = m.group(1)
        if 1 <= int(aid[2:4]) <= 12:
            return aid
    m = ARXIV_OLD_RE.search(text)
    if m and ("arxiv" in text.lower() or "/" + m.group(2) in text):
        return f"{m.group(1).lower()}/{m.group(2)}"
    return None


def _isbn10_ok(s: str) -> bool:
    return bool(re.fullmatch(r"\d{9}[\dX]", s)) and sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(s)) % 11 == 0


def _isbn13_ok(s: str) -> bool:
    return bool(re.fullmatch(r"97[89]\d{10}", s)) and sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(s)) % 10 == 0


def isbn10_to_13(s: str) -> str:
    core = "978" + s[:9]
    return core + str((10 - sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(core)) % 10) % 10)


ISBN_RE = re.compile(r"\bISBN(?:-1[03])?\s*:?\s*([0-9][0-9\s-]{8,20}[0-9Xx])", re.I)


def find_isbns(text: str) -> list[str]:
    out = []
    for m in ISBN_RE.finditer(text):
        digits = re.sub(r"[\s-]", "", m.group(1)).upper()
        for cand in (digits[:13], digits[:10]):
            if len(cand) == 13 and _isbn13_ok(cand):
                out.append(cand)
                break
            if len(cand) == 10 and _isbn10_ok(cand):
                out.append(isbn10_to_13(cand))
                break
    return sorted(set(out))


PMID_RE = re.compile(r"\bPMID\s*:?\s*(\d{1,8})\b", re.I)
PMCID_RE = re.compile(r"\bPMC\s?(\d{5,9})\b")
URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.I)


def find_dois(text: str) -> list[str]:
    t = re.sub(r"%2[Ff]", "/", text)
    out = []
    for m in DOI_RE.finditer(t):
        d = normalize_doi(m.group(0))
        if d and not d.startswith("10.48550/arxiv.") and d not in out:
            out.append(d)
    return out


# ---------------------------------------------------------------- years

YEAR_RE = re.compile(r"(?<![\d./-])(1[5-9]\d\d|20\d\d)([a-z])?(?![a-z\d])")
_ACCESS_RE = re.compile(r"\b(accessed|retrieved|viewed|consulted|visited|abgerufen|consulté|last\s+checked)[^()]{0,30}$", re.I)


def _strip_ids(text: str) -> str:
    for rx in (URL_RE, DOI_RE, ARXIV_NEW_RE, ARXIV_OLD_RE, ISBN_RE, PMID_RE, PMCID_RE):
        text = rx.sub(" ", text)
    return text


def find_year(text: str) -> tuple[int | None, str | None, list[int]]:
    """(primary year, a/b suffix, all candidate years). Parenthesised > author-date > last."""
    t = _strip_ids(text)
    parens = [(m.start(), m.end()) for m in re.finditer(r"\([^()]{0,30}\)", t)]
    best = None
    cands = []
    n = max(len(t), 1)
    for m in YEAR_RE.finditer(t):
        y = int(m.group(1))
        if y > MAX_YEAR or _ACCESS_RE.search(t[max(0, m.start() - 45): m.start()]):
            continue
        cands.append(y)
        if any(a < m.start() and m.end() < b for a, b in parens):
            score = 3
        elif re.match(r"\.(?:\s|$)", t[m.end():]) and m.start() / n < 0.45:
            score = 2
        else:
            score = 1
        key = (score, -m.start() if score > 1 else m.start())
        if best is None or key > best[0]:
            best = (key, y, m.group(2))
    if best is None:
        return None, None, []
    return best[1], best[2], sorted(set(cands))


# ---------------------------------------------------------------- titles

_ABBR = frozenset("vs e.g i.e etc al no nos vol vols pp ed eds cf approx inc ltd co jr sr dr st mr mrs ms fig figs "
                  "proc trans j int natl intl conf symp rev lett phys chem biol med sci res eng comput univ dept "
                  "assoc soc am ann acad mol cell".split())


def _sentence_end(s: str, start: int = 0) -> int:
    """Index just after the first sentence end at/after start, skipping initials/abbreviations."""
    for m in re.finditer(r"[.?!](?=\s|$)", s[start:]):
        i = start + m.start()
        if s[i] == ".":
            prev = re.search(r"([\w.]+)$", s[:i])
            word = prev.group(1).lower() if prev else ""
            if (len(word) == 1 and word.isalpha()) or word in _ABBR or re.fullmatch(r"(?:[a-z]\.)+[a-z]", word):
                continue
        return i + 1
    return len(s)


def _name_like(seg: str) -> bool:
    toks = [t for t in re.split(r"[\s,;]+", seg.strip()) if t]
    if not toks:
        return True
    for t in toks:
        w = t.strip(".:()")
        if not w:
            continue
        if w[0].islower() and w.lower() not in PARTICLES | {"and", "et", "al", "al."}:
            return False
    if any(_is_initials(t) for t in toks) or "," in seg or "&" in seg or " and " in seg or "et al" in seg:
        return True
    return False


_VENUEISH = re.compile(r"^(?:in\s*:?\s+)?(?:proc\.|proceedings|journal|j\.|trans\.|transactions|vol\.|pp\.|arxiv|"
                       r"advances in|conference|workshop|symposium|retrieved|available|\d)", re.I)


def find_title(text: str) -> tuple[str | None, str | None]:
    """(title, how). how: quoted | after-year | segment. None when nothing title-like is found."""
    t = text
    m = re.search(r'"([^"]{8,400}?)"', t)
    if m:
        title = m.group(1).strip().rstrip(",.;: ")
        if len(content_words(title)) >= 1:
            return title, "quoted"
    m = re.search(r"\(\s*(?:[^()]{0,20}?\b)?(?:1[5-9]\d\d|20\d\d)[a-z]?(?:\s*,[^()]{0,40})?\)\s*[.,:]?\s+", t)
    if m and m.start() < 0.6 * len(t):
        rest = t[m.end():]
        title = rest[: _sentence_end(rest)].strip().rstrip(".")
        if len(title) >= 4 and not _VENUEISH.match(title):
            return title, "after-year"
    m = re.search(r"\b(?:1[5-9]\d\d|20\d\d)[a-z]?\.\s+", t)
    if m and m.start() < 0.45 * len(t) and _name_like(t[: m.start()]):
        rest = t[m.end():]
        title = rest[: _sentence_end(rest)].strip().rstrip(".")
        if len(title) >= 4 and not _VENUEISH.match(title):
            return title, "after-year"
    vstart = len(t)  # where a venue-volume-page citation starts; a title never overlaps it
    vm = VVP_PAREN_RE.search(t) or VVP_VANC_RE.search(t)
    if vm:
        tail = _venue_tail(vm.group(1))
        vstart = vm.start(1) + vm.group(1).rfind(tail) if tail else vm.start()
    spans, pos = [], 0
    for part in re.split(r"(?<=[.?!])\s+", t):
        if part:
            start = t.find(part, pos)
            spans.append((start, start + len(part)))
            pos = start + len(part)
    for i, (a, b) in enumerate(spans):
        while i + 1 < len(spans) and _ends_abbrev(t[a:b]) and t[spans[i + 1][0]].islower():
            i += 1  # "Deep vs. shallow nets": the split was at an abbreviation, keep going
            b = spans[i][1]
        s = t[a:b].rstrip(".").strip()
        if len(s.split()) < 2 or _name_like(s) or _VENUEISH.match(s) or s[0].islower() or b > vstart:
            continue
        if re.search(r"\bet al\b|https?://|www\.|\bdoi\b", s, re.I):  # never part of a title
            continue
        if sum(c.isalpha() for c in s) < 0.6 * len(s.replace(" ", "")):
            continue
        return s, "segment"
    return None, None


def _ends_abbrev(s: str) -> bool:
    m = re.search(r"([\w.]+)\.$", s)
    return bool(m) and (len(m.group(1)) == 1 or m.group(1).lower() in _ABBR or "." in m.group(1))


GENERIC_TITLES = frozenset(compact(x) for x in """introduction|editorial|preface|foreword|erratum|corrigendum|
correction|reply|response|comment|commentary|discussion|conclusion|conclusions|book review|review|letter|
obituary|index|abstracts|untitled|overview|summary|notes|acknowledgments|acknowledgements|references|appendix|
contents|author reply|editor's note|guest editorial|introduction to the special issue|news|in brief|
correspondence|retraction|addendum|reply to comment|response to comment""".replace("\n", "").split("|"))


def is_generic_title(title: str) -> bool:
    c = compact(title)
    return c in GENERIC_TITLES or len(c) < 12


def is_informative_title(title: str) -> bool:
    return len(compact(title)) >= 25 and len(content_words(title)) >= 3 and not is_generic_title(title)


# ---------------------------------------------------------------- venue / volume / page

VVP_PAREN_RE = re.compile(r"([A-Z][A-Za-z.&' ]{1,70}?)\.?\s+(\d{1,4})\s*,\s*([A-Za-z]?\d{1,7})(?:\s*-\s*[A-Za-z]?\d+)?"
                          r"\s*(\(E\))?\s*\((1[5-9]\d\d|20\d\d)\)")
VVP_VANC_RE = re.compile(r"([A-Z][A-Za-z.&' ]{1,80}?)\.?\s+(1[5-9]\d\d|20\d\d)[^;]{0,25};\s*(\d{1,4})(?:\s*\([^)]*\))?\s*:\s*([A-Za-z]?\d{1,7})")
VOL_RE = re.compile(r"\bvol(?:ume|\.)?\s*(\d{1,4})\b", re.I)
PAGE_RE = re.compile(r"\bpp?\.\s*([A-Za-z]?\d{1,7})", re.I)
VVP_APA_RE = re.compile(r"^\s*[.,]?\s*([A-Z][^,]{2,100}?),\s*(\d{1,4})\s*(?:\([^)]*\))?\s*,\s*([A-Za-z]?\d{1,7})\b")


_CONNECT = frozenset("of and the for in on & de der und la le des du für".split())


def _venue_tail(s: str) -> str | None:
    """Trailing venue-like words of s: 'G. Deep learning. Nature' -> 'Nature'."""
    out = []
    for tok in reversed(s.split()):
        bare = tok.strip(",;:").rstrip(".")
        if not bare:
            continue
        if out and tok.endswith(".") and len(bare) > 5 and bare.lower() not in _ABBR and not bare.isupper():
            break
        if bare.lower() in _CONNECT or bare[:1].isupper():
            out.append(tok)
            continue
        break
    while out and out[-1].strip(".").lower() in _CONNECT:
        out.pop()
    return " ".join(reversed(out)).strip(" .,;:") or None


def _page(p: str | None) -> str | None:
    return (p.lstrip("0") or "0") if p else None


def find_vvp(text: str, title: str | None) -> tuple[str | None, str | None, str | None, bool]:
    """(venue, volume, first page, erratum-page). Best effort; any part may be None."""
    m = VVP_PAREN_RE.search(text)
    if m:
        venue = m.group(1)
        if title and title in venue:
            venue = venue[venue.index(title) + len(title):]
        venue = _venue_tail(venue)
        if venue:
            return venue, m.group(2), _page(m.group(3)), bool(m.group(4))
    m = VVP_VANC_RE.search(text)
    if m:
        venue = m.group(1)
        if title and title in venue:
            venue = venue[venue.index(title) + len(title):]
        return _venue_tail(venue), m.group(3), _page(m.group(4)), False
    vol = VOL_RE.search(text)
    page = PAGE_RE.search(text)
    venue = None
    if title:
        i = text.find(title)
        if i >= 0:
            after = text[i + len(title):]
            ma = VVP_APA_RE.match(after.lstrip("\"' "))
            if ma:
                return ma.group(1).strip(), ma.group(2), _page(ma.group(3)), False
            mv = re.match(r"^[\"'.,?\s]*(?:in\s*:?\s+)?([A-Z][^,(\d]{1,120}?)\s*(?:,|\(|\bvol\.|\d|$)", after, re.I)
            if mv and not re.match(r"(?:retrieved|available|accessed|online|http|www)", mv.group(1), re.I):
                venue = re.split(r"\s*(?:https?://|www\.)", mv.group(1))[0].strip(" .;:") or None
    return venue, vol.group(1) if vol else None, _page(page.group(1)) if page else None, False


_VENUE_STOP = frozenset("of the and on in for de der und la le des du at".split())  # single letters matter: Phys. Rev. A


def venue_tokens(v: str | None) -> list[str]:
    return [w for w in words(v or "") if w not in _VENUE_STOP]


def _abbrev_match(x: str, y: str) -> bool:
    s, l = sorted((x, y), key=len)
    if s == l or l.startswith(s):
        return True
    if s[0] != l[0]:
        return False
    it = iter(l)
    return all(c in it for c in s)


def venue_compatible(a: str | None, b: str | None) -> bool | None:
    """Abbreviation-aware: 'Proc. IEEE' == 'Proceedings of the IEEE'; 'Nature' != 'Nature Physics'."""
    ta, tb = venue_tokens(a), venue_tokens(b)
    if not ta or not tb:
        return None
    if len(ta) == len(tb):
        return all(_abbrev_match(x, y) for x, y in zip(ta, tb))
    for one, other in ((ta, tb), (tb, ta)):
        if len(one) == 1 and len(one[0]) >= 3 and one[0] == "".join(w[0] for w in other):
            return True
    return False


_PROC_RE = re.compile(r"\b(proc\.?|proceedings|conference|conf\.|workshop|symposium|symp\.|congress|meeting)\b", re.I)
_JOUR_RE = re.compile(r"\b(journal|j\.|trans\.|transactions|letters|lett\.|review|rev\.|magazine|annals|ann\.)", re.I)
_PREPRINT_RE = re.compile(r"\b(arxiv|biorxiv|medrxiv|ssrn|preprint|chemrxiv|psyarxiv|osf preprints|research square)\b", re.I)


def venue_class(text: str, venue: str | None) -> str | None:
    if _PREPRINT_RE.search(text):
        return "preprint"
    v = venue or ""
    if _PROC_RE.search(v):
        return "proceedings"
    if _JOUR_RE.search(v):
        return "journal"
    return None


# ---------------------------------------------------------------- markers and types

_REL_TITLE = [  # anchored at the start of a title
    ("erratum", r"^\W*(?:erratum|errata|corrigendum|corrigenda|author correction|publisher correction|correction)\b"),
    ("retraction", r"^\W*(?:retraction|retracted)\b"),
    ("reply", r"^\W*(?:reply|response|rebuttal|authors?'? (?:reply|response))\s+(?:to|on)\b"),
    ("comment", r"^\W*(?:comments?|commentary)\s+on\b"),
    ("addendum", r"^\W*addendum\b"),
]
_REL_BEFORE = [  # the words right before a (quoted) title: Comment on "X"
    ("erratum", r"\b(?:erratum|corrigendum|correction)(?:\s+(?:to|of))?\W*$"),
    ("retraction", r"\bretraction(?:\s+(?:note|of|to))?\W*$"),
    ("reply", r"\b(?:reply|response|rebuttal)\s+to\W*$"),
    ("comment", r"\b(?:comments?|commentary)\s+on\W*$"),
]


def relation_markers(title: str, before: str = "") -> frozenset:
    """Reply/Comment/Erratum/Retraction markers. A citation of 'Reply to X' is not X."""
    found = {n for n, rx in _REL_TITLE if re.search(rx, title or "", re.I)}
    found |= {n for n, rx in _REL_BEFORE if before and re.search(rx, before, re.I)}
    return frozenset(found)


_ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
        "ninth": 9, "tenth": 10, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}


def _num(tok: str) -> int | None:
    t = tok.lower().strip(".")
    if t.isdigit():
        return int(t)
    return _ROMAN.get(t) or _ORD.get(t)


def find_part(text: str) -> int | None:
    m = re.search(r"\bpart\s+([ivx]{1,4}|\d{1,2}|one|two|three|four|five)\b", text, re.I)
    return _num(m.group(1)) if m else None


def find_edition(text: str) -> int | None:
    m = re.search(r"\b(\d{1,2})\s*(?:st|nd|rd|th|e|\.)?\s*(?:ed\.|edn\.?|edition|aufl\.?|auflage|éd\.?|édition)", text, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+(?:ed\.|edition)", text, re.I)
    return _ORD[m.group(1).lower()] if m else None


_CHAPTER_RE = re.compile(r"\bIn\s*:?\s+(?!proc|proceedings|conference|advances|workshop|symposium)"
                         r"(?:.{0,200}?(?:\(eds?\.?\)|\beds?\.(?=\W)|\beditors?\b|edited by))", re.I)
_THESIS_RE = re.compile(r"\b(?:ph\.?\s?d\.?|doctoral|master'?s?|m\.?sc?\.?|bachelor'?s?)\s+(?:thesis|dissertation)|\bdissertation\b|\bthesis\b", re.I)
_REPORT_RE = re.compile(r"\btech(?:nical|\.)?\s+rep(?:ort|\.)|\bworking paper\b|\bwhite paper\b", re.I)
_DATASET_RE = re.compile(r"\[\s*data\s?set\s*\]|10\.5281/zenodo|10\.6084/m9\.figshare|10\.5061/dryad|10\.7910/dvn", re.I)
_SOFTWARE_RE = re.compile(r"\[\s*(?:computer\s+)?(?:software|program|code)\s*\]|\bcomputer (?:software|program)\b", re.I)
_PUBLISHER_RE = re.compile(r"\b(?:press|publishers?|publishing|verlag|springer|wiley|elsevier|routledge|"
                           r"palgrave|sage|mcgraw|prentice|addison|pearson|academic press|mit press)\b", re.I)


def ref_types(text: str, has_isbn: bool, vclass: str | None, has_vol_or_pages: bool) -> frozenset:
    """Types with strong evidence only (used for hard no-merge rules)."""
    ts = set()
    if _CHAPTER_RE.search(text):
        ts.add("chapter")
    if _DATASET_RE.search(text):
        ts.add("dataset")
    if _SOFTWARE_RE.search(text):
        ts.add("software")
    if _THESIS_RE.search(text):
        ts.add("thesis")
    if _REPORT_RE.search(text):
        ts.add("report")
    if "chapter" not in ts and vclass not in ("proceedings", "journal", "preprint") and (
            has_isbn or (_PUBLISHER_RE.search(text) and not has_vol_or_pages)):
        ts.add("book")
    if vclass in ("journal", "proceedings") and "chapter" not in ts and not ts & {"dataset", "software"}:
        ts.add("article")
    return frozenset(ts)


# ---------------------------------------------------------------- repeated author dash

REPEATED_AUTHOR_RE = re.compile(r"^\s*(?:[\u2014\u2013\u2012\u2015_-]{2,}|\u2014)\s*[.,]?\s*")


def author_block(text: str) -> str:
    """Leading author block of an entry (used to expand the ———. repeated-author dash)."""
    m = re.match(r"^(.*?)(?=\(?\s*(?:1[5-9]|20)\d\d[a-z]?\)?[.,]|\")", text)
    return (m.group(1) if m else text.split(". ")[0]).strip().rstrip(",")


# ---------------------------------------------------------------- one-stop parse

def parse_reference(raw: str) -> dict:
    """All fields for one reference entry (marker already removed)."""
    t = clean_text(raw)
    dois = find_dois(t)
    arxiv = find_arxiv(t)
    isbns = find_isbns(t)
    pm = PMID_RE.search(t)
    pmc = PMCID_RE.search(t)
    year, suffix, years = find_year(t)
    surname = first_surname(t)
    title, how = find_title(t)
    venue, vol, page, err_page = find_vvp(t, title)
    vclass = venue_class(t, venue)
    i = t.find(title) if title else -1
    markers = set(relation_markers(title or "", t[max(0, i - 30): i] if i > 0 else ""))
    if err_page:
        markers.add("erratum")
    url = URL_RE.search(t)
    rec = {
        "text": t,
        "doi": dois[0] if len(dois) == 1 else None,
        "dois": dois,
        "arxiv": arxiv,
        "isbns": isbns,
        "pmid": pm.group(1) if pm else None,
        "pmcid": pmc.group(1) if pmc else None,
        "year": year, "year_suffix": suffix, "years": years,
        "surname": surname,
        "title": title, "title_how": how, "titleless": title is None and bool(vol and page),
        "venue": venue, "volume": vol, "page": page,
        "venue_class": vclass,
        "types": sorted(ref_types(t, bool(isbns), vclass, bool(vol or page))),
        "part": find_part(title or ""), "edition": find_edition(t),
        "markers": sorted(markers),
        "url": url.group(0) if url else None,
    }
    rec["parseable"] = bool(dois or arxiv or isbns or rec["pmid"] or (title and (surname or year))
                            or (vol and page and venue) or (surname and year) or (url and (surname or title)))
    return rec

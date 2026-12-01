"""Resolve folder documents and reference entries into unique works (nodes) and citations (edges).

Precision first: hard no-merge rules, complete-linkage merging (no union-find chaining),
and every uncertain pair goes to the review queue instead of being guessed.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field

from rapidfuzz import fuzz
from rapidfuzz.distance import DamerauLevenshtein

import refparse as rp

AUTO = 95.0    # title containment score for an automatic link
REVIEW = 85.0  # lower edge of the review band
MAX_BLOCK = 4000  # shortcut: blocks larger than this are skipped and reported; raise it for huge corpora

POSITIVE = frozenset({"must", "auto", "neutral"})


def compatible(v: tuple) -> bool:
    """May these two entries sit in one cluster? Only evidence of difference forbids it: a hard rule,
    a low score, or a review verdict that names a contradiction. 'Similar but below the bar' does not."""
    if v[0] in POSITIVE:
        return True
    return v[0] == "review" and not v[2].get("contradictions") and not v[2].get("rule")


@dataclass(eq=False)
class Rec:
    key: str
    kind: str                 # "doc" (folder document) | "ref" (reference entry)
    text: str                 # cleaned entry text; for docs, the title
    doc: str | None = None    # doc key of the citing document (refs) or itself (docs)
    list_id: str | None = None
    title: str | None = None
    title_how: str | None = None
    main_title: str | None = None
    titleless: bool = False
    surname: str | None = None
    year: int | None = None
    years: tuple = ()
    doi: str | None = None
    dois: tuple = ()
    arxiv: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    isbns: frozenset = frozenset()
    venue: str | None = None
    volume: str | None = None
    page: str | None = None
    venue_class: str | None = None
    types: frozenset = frozenset()
    part: int | None = None
    edition: int | None = None
    markers: frozenset = frozenset()
    akeys: frozenset = frozenset()  # docs: every author name on page 1 (any of them may be cited first)
    skeys: frozenset = field(default=frozenset())
    comp: str = ""
    cmap: list = field(default_factory=list)
    tokens: frozenset = field(default=frozenset())

    def finish(self) -> "Rec":
        self.skeys = rp.surname_keys(self.surname)
        # identifiers are never part of a title; blank them so an inline 'arXiv:1901.08746 [cs]' cannot split one
        masked = _ID_NOISE.sub(lambda m: " " * len(m.group(0)), self.text)
        self.comp, self.cmap = rp.compact_map(masked)
        toks = set()
        for w in re.findall(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*", self.text):
            toks.update(rp.surname_keys(w))
            toks.update(rp.words(w))
        self.tokens = frozenset(toks)
        return self


_ID_NOISE = re.compile(r"(?:arxiv\s*[:.]?\s*)?(?:\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?"
                       r"(?:\s*\[[a-z\-]+(?:\.[A-Za-z]{2})?\])?|(?:doi:\s*|https?://\S*?)?10\.\d{4,9}/\S+|https?://\S+", re.I)


def ref_rec(key: str, doc_key: str, list_id: str, f: dict) -> Rec:
    return Rec(key=key, kind="ref", text=f["text"], doc=doc_key, list_id=list_id, title=f["title"],
               title_how=f["title_how"], titleless=f["titleless"], surname=f["surname"], year=f["year"],
               years=tuple(f["years"]), doi=f["doi"], dois=tuple(f["dois"]), arxiv=f["arxiv"], pmid=f["pmid"],
               pmcid=f["pmcid"], isbns=frozenset(f["isbns"]), venue=f["venue"], volume=f["volume"], page=f["page"],
               venue_class=f["venue_class"], types=frozenset(f["types"]), part=f["part"], edition=f["edition"],
               markers=frozenset(f["markers"])).finish()


def doc_rec(key: str, ident: dict) -> Rec:
    title = ident.get("title") or ""
    main = title.split(":")[0].strip() if ":" in title else None
    return Rec(key=key, kind="doc", text=title, doc=key, title=title or None, title_how="identity",
               main_title=main if main and len(rp.compact(main)) >= 15 else None,
               surname=ident.get("first_author"), year=ident.get("year"),
               years=tuple(sorted(set(ident.get("years") or []) | ({ident["year"]} if ident.get("year") else set()))),
               akeys=frozenset(ident.get("author_keys") or []) | rp.surname_keys(ident.get("first_author")),
               doi=ident.get("doi"),
               dois=tuple([ident["doi"]] if ident.get("doi") else []), arxiv=ident.get("arxiv"),
               venue=ident.get("venue"), volume=ident.get("volume"), page=ident.get("page"),
               part=rp.find_part(title), edition=None,
               markers=rp.relation_markers(title)).finish()


# ---------------------------------------------------------------- pair evidence

def _prefix_len(needle: str, hay: str) -> int:
    lo, hi = 0, len(needle)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if needle[:mid] in hay:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _boundary(text: str, a: int, b: int) -> tuple[bool, bool]:
    """(clean boundaries, hay continues with a subtitle) for a title found at text[a..b]."""
    s, e = a, b
    while s > 0 and text[s - 1].isalnum() and a - s < 3:
        s -= 1
    while e + 1 < len(text) and text[e + 1].isalnum() and e - b < 3:
        e += 1
    if (s > 0 and text[s - 1].isalnum()) or (e + 1 < len(text) and text[e + 1].isalnum()):
        return False, False
    before = text[:s].rstrip()
    if before and before[-1].isalpha():
        prev = re.search(r"(\w+)$", before).group(1)
        if prev.lower() != "al" and not (len(prev) == 1 and prev.isupper()):
            return False, False
    rest = text[e + 1:].lstrip()
    if not rest:
        return True, False
    c = rest[0]
    if c in ":" or rest.startswith(("- ", "-- ")):
        tail = rest[1:].lstrip("- ")
        return True, bool(re.match(r"[^\W\d_]", tail)) and not _VENUE_START.match(tail)
    if c.isalnum():
        return bool(_IN_VENUE.match(rest)), False
    return True, False


_IN_VENUE = re.compile(r"[Ii]n\s*:|[Ii]n\s+(?:[Pp]roc|[Tt]he\s+[Pp]roc|[Aa]dvances|[Jj]ournal|[Cc]onference|[Ww]orkshop|"
                       r"[Ss]ymposium|[A-Z]{2,}|[A-Z][a-z]+\s+[A-Z])")
_VENUE_START = re.compile(r"(?:in\b|proc|journal|trans|vol|pp|arxiv|\d)", re.I)


def _contain(needle: str, hay: Rec) -> dict | None:
    nc = rp.compact(needle)
    if len(nc) < 6 or not hay.comp:
        return None
    if len(nc) > len(hay.comp):
        return {"score": fuzz.ratio(nc, hay.comp), "boundary": True, "subtitle": False, "truncated": False,
                "span": (0, len(hay.text))}
    al = fuzz.partial_ratio_alignment(nc, hay.comp)
    a, b = hay.cmap[al.dest_start], hay.cmap[max(al.dest_end - 1, al.dest_start)]
    boundary, subtitle = _boundary(hay.text, a, b)
    truncated = False
    if al.score < AUTO:
        k = _prefix_len(nc, hay.comp)
        truncated = k >= max(20, 0.6 * len(nc))
    return {"score": round(al.score, 1), "boundary": boundary, "subtitle": subtitle, "truncated": truncated,
            "span": (a, b + 1)}


def title_evidence(a: Rec, b: Rec) -> dict | None:
    if a.title and b.title and rp.compact(a.title) == rp.compact(b.title):
        return {"score": 100.0, "boundary": True, "subtitle": False, "truncated": False, "exact": True,
                "main": False, "title": a.title}
    cands = []
    for x, y in ((a, b), (b, a)):
        if y.titleless or not y.comp:
            continue
        for t, main in ((x.title, False), (x.main_title, True)):
            if t:
                ev = _contain(t, y)
                if ev:
                    ev.update(exact=False, main=main, title=t)
                    cands.append(ev)
    if not cands:
        return None
    return max(cands, key=lambda e: (e["score"] >= AUTO and e["boundary"] and not e["subtitle"], e["score"],
                                     not e["main"], e["title"]))


def surname_evidence(a: Rec, b: Rec):
    """'strong' | 'weak' | None (unknown) | False (mismatch)."""
    doc, ref = (a, b) if a.kind == "doc" else (b, a)
    if doc.kind == "doc" and ref.kind == "ref" and doc.akeys:
        if ref.skeys:
            return "strong" if ref.skeys & doc.akeys else False
        return "weak" if doc.akeys & ref.tokens else None
    if a.skeys and b.skeys:
        if a.skeys & b.skeys:
            return "strong"
        if any(len(x) >= 6 and len(y) >= 6 and DamerauLevenshtein.distance(x, y) <= 1 for x in a.skeys for y in b.skeys):
            return "weak"
        if (a.kind == "ref" and b.skeys & a.tokens) or (b.kind == "ref" and a.skeys & b.tokens):
            return "weak"  # extraction picked another author, but the name is in the entry
        return False
    one, other = (a, b) if a.skeys else (b, a)
    if not one.skeys:
        return None
    if other.kind == "ref":
        return "strong" if one.skeys & other.tokens else False
    return None


def year_evidence(a: Rec, b: Rec) -> str | None:
    if not (a.year and b.year):
        return None
    d = abs(a.year - b.year)
    if a.kind == "doc" or b.kind == "doc":  # page-1 years are guesses: use every candidate
        xs = a.years if a.kind == "doc" and a.years else (a.year,)
        ys = b.years if b.kind == "doc" and b.years else (b.year,)
        d = min(abs(x - y) for x in xs for y in ys)
    if d <= 1:
        return "exact" if d == 0 else "near"
    if d == 2 or any(abs(x - y) <= 1 for x in a.years for y in b.years):
        return "far"
    return "conflict"


def hard_rule(a: Rec, b: Rec, yr: str | None) -> str | None:
    """Rules that forbid a merge outright (identifier rules are checked first, in compare)."""
    if a.list_id and a.list_id == b.list_id:
        return "same bibliography list"
    if yr == "conflict" and a.kind == b.kind == "ref":
        return "years differ by 3 or more"
    if a.part and b.part and a.part != b.part:
        return "different parts"
    if a.edition and b.edition and a.edition != b.edition:
        return "different editions"
    if (a.markers or b.markers) and not (a.markers & b.markers):
        return "reply/comment/erratum vs original"
    ta, tb = a.types, b.types
    if ("chapter" in ta and "book" in tb) or ("chapter" in tb and "book" in ta):
        return "book vs chapter"
    if ({"dataset", "software"} & ta and "article" in tb) or ({"dataset", "software"} & tb and "article" in ta):
        return "dataset/software vs article"
    if "book" in ta and "book" in tb and a.volume and b.volume and a.volume != b.volume:
        return "different volumes"
    return None


_ORDINALS = {"first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5", "sixth": "6", "seventh": "7",
             "eighth": "8", "ninth": "9", "tenth": "10", "1st": "1", "2nd": "2", "3rd": "3", "ii": "2", "iii": "3", "iv": "4"}


def _numbers(title: str) -> frozenset:
    out = set()
    for w in rp.words(title):
        if w.isdigit():
            out.add(str(int(w)))
        elif w in _ORDINALS or re.fullmatch(r"\d+(?:st|nd|rd|th)", w):
            out.add(_ORDINALS.get(w) or str(int(re.sub(r"\D", "", w))))
    return frozenset(out)


def _url(text: str) -> str | None:
    m = rp.URL_RE.search(text)
    return re.sub(r"^(?:https?://)?(?:www\.)?|[/.,;)]+$", "", m.group(0).lower()) if m else None


def _ids(r: Rec) -> dict:
    return {"doi": r.doi, "arxiv": r.arxiv, "pmid": r.pmid, "pmcid": r.pmcid}


def compare(a: Rec, b: Rec) -> tuple[str, float, dict]:
    """Verdict for one pair: must | auto | review | neutral | separate | cannot."""
    info: dict = {}
    if a.kind == "doc" and b.kind == "doc" and a.key == b.key:
        return "must", 2.0, {"rule": "same file"}
    if a.doi and b.doi and a.doi != b.doi and not (rp.is_preprint_doi(a.doi) or rp.is_preprint_doi(b.doi)):
        t = title_evidence(a, b)
        if t and t["score"] >= AUTO and surname_evidence(a, b) and year_evidence(a, b) in ("exact", "near"):
            info["possible_doi_typo"] = True
        return "cannot", 0.0, dict(info, rule="different DOIs")
    for k in ("arxiv", "pmid", "pmcid"):
        if _ids(a)[k] and _ids(b)[k] and _ids(a)[k] != _ids(b)[k]:
            t = title_evidence(a, b)
            if t and t["score"] >= AUTO and surname_evidence(a, b) and year_evidence(a, b) in ("exact", "near"):
                info["possible_doi_typo"] = True  # same-looking work, two identifiers: reported, never merged
            return "cannot", 0.0, dict(info, rule=f"different {k}")
    shared = [k for k in ("doi", "arxiv", "pmid", "pmcid") if _ids(a)[k] and _ids(a)[k] == _ids(b)[k]]
    if a.isbns & b.isbns and not ({"chapter"} & (a.types | b.types)):
        shared.append("isbn")
    yr = year_evidence(a, b)
    hard = hard_rule(a, b, yr)
    if shared:
        info["method"] = shared[0]
        if hard:
            return "review", 0.3, dict(info, rule=f"same {shared[0]} but {hard}")
        if a.title and b.title and fuzz.token_set_ratio(rp.fold(a.title), rp.fold(b.title)) < 50:
            t = title_evidence(a, b)  # a mis-parsed title is fine if either title still appears in the other entry
            if not t or t["score"] < REVIEW:
                return "review", 0.3, dict(info, rule=f"same {shared[0]} but titles differ")
        return "must", 1.5, dict(info, rule=f"same {shared[0]}")
    if hard == "same bibliography list":
        t = title_evidence(a, b)
        if t and t["score"] >= AUTO and t["boundary"] and not t["subtitle"] and surname_evidence(a, b) and \
                year_evidence(a, b) in ("exact", "near", None):
            return "review", 0.35, {"rule": "same bibliography lists it twice (duplicate entry, or preprint and published version)"}
    if hard:
        return "cannot", 0.0, {"rule": hard}

    sur = surname_evidence(a, b)
    contra = []
    if sur is False:
        contra.append("first author differs")
    if yr == "far":
        contra.append("year differs by 2")
    if yr == "conflict":
        contra.append("years differ by 3+")
    if {a.venue_class, b.venue_class} == {"proceedings", "journal"}:
        contra.append("conference vs journal")
    vol = (a.volume == b.volume) if a.volume and b.volume else None
    page = (a.page == b.page) if a.page and b.page else None
    ven = rp.venue_compatible(a.venue, b.venue)
    if vol is False:
        contra.append("volume differs")
    if page is False:
        contra.append("page differs")
    support = (sur in ("strong", "weak")) + (yr in ("exact", "near"))
    vvp_all = ven is True and vol is True and page is True
    info.update(surname=sur, year=yr, venue=ven, volume=vol, page=page, contradictions=contra)
    doc_pair = a.kind == "doc" and b.kind == "doc"

    t = title_evidence(a, b)
    if t is None:  # no comparable titles: venue-volume-page or nothing
        ua, ub = _url(a.text), _url(b.text)
        if ua and ub and ua != ub and not (a.doi or a.arxiv or b.doi or b.arxiv):
            contra.append("different URLs")
        if ven is False:
            return "separate", 0.0, dict(info, contradictions=contra + ["venue differs"])
        if vvp_all and yr in ("exact", "near") and not contra:
            return ("review" if doc_pair else "auto"), 0.97, dict(info, method="venue-volume-page")
        if sum(x is True for x in (ven, vol, page)) + (yr in ("exact", "near")) >= 3:
            return "review", 0.6, dict(info, method="venue-volume-page")
        return ("separate" if contra else "neutral"), 0.0, info
    info.update(title_score=t["score"], title_boundary=t["boundary"], title_main_only=t["main"])
    if a.title and b.title and _numbers(a.title) != _numbers(b.title) and _numbers(a.title) and _numbers(b.title):
        contra.append("different numbers in title")  # 'second' vs 'third' challenge, 2014 vs 2015 workshop
    s = t["score"]
    if s >= AUTO:
        if not t["boundary"]:
            contra.append("title continues (longer title)")
        if t["subtitle"]:
            contra.append("extra subtitle")
        generic = rp.is_generic_title(t["title"])
        informative = rp.is_informative_title(t["title"])
        if not contra and not doc_pair:
            if vvp_all and yr in ("exact", "near", None):
                return "auto", 0.99, dict(info, method="title+venue-volume-page")
            if not generic and not t["main"] and informative and support >= 1:
                return "auto", round(s / 100 + 0.002 * support, 4), dict(info, method="title")
            if not generic and t["exact"] and sur == "strong" and yr in ("exact", "near"):
                return "auto", 0.96, dict(info, method="exact short title")
            if t["main"] and sur == "strong" and yr == "exact":
                return "auto", 0.955, dict(info, method="main title (subtitle omitted)")
        if (support >= 1 or len(contra) <= 1) and not (generic and set(contra) - {"extra subtitle"}):
            return "review", round(s / 200, 3), dict(info, method="title")
        return "separate", 0.0, info
    if s >= REVIEW and support >= 1 and not contra:
        return "review", round(s / 200, 3), dict(info, method="title (fuzzy)")
    if t["truncated"] and support >= 1 and not contra:
        return "review", 0.4, dict(info, method="truncated title")
    return "separate", 0.0, info


# ---------------------------------------------------------------- blocking

def _block_keys(r: Rec) -> list[tuple]:
    keys = [("doi", d) for d in r.dois] + [("isbn", i) for i in sorted(r.isbns)]
    for k in ("arxiv", "pmid", "pmcid"):
        if _ids(r)[k]:
            keys.append((k, _ids(r)[k]))
    if r.year:
        for s in sorted(r.skeys):
            keys += [("sy", s, r.year), ("sy", s, r.year + 1)]
    for t in (r.title, r.main_title):
        cw = rp.content_words(t or "")
        if len(cw) >= 2:
            keys += [("t0", " ".join(cw[:3])), ("t1", " ".join(cw[-3:]))]
    if r.volume and r.page:
        keys.append(("vp", r.volume, r.page))
    return keys


def _grams(s: str, n: int = 5) -> set:
    return {s[i:i + n] for i in range(max(len(s) - n + 1, 0))}


def candidate_pairs(recs: list[Rec], warnings: list) -> list[tuple[str, str]]:
    buckets = defaultdict(list)
    for r in recs:
        for k in _block_keys(r):
            buckets[k].append(r.key)
    pairs = set()
    for k in sorted(buckets):
        keys = sorted(set(buckets[k]))
        if len(keys) > MAX_BLOCK:
            warnings.append(f"block {k} has {len(keys)} entries (> {MAX_BLOCK}); its pairs were not compared")
            continue
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                pairs.add((keys[i], keys[j]))
    # folder documents: find every entry that contains most of a document title (robust to bad title parsing)
    docs = [r for r in recs if r.kind == "doc" and r.title]
    index = defaultdict(set)
    dgrams = {}
    for d in docs:
        for t in filter(None, (d.title, d.main_title)):
            g = _grams(rp.compact(t))
            dgrams[(d.key, t)] = len(g)
            for x in g:
                index[x].add((d.key, t))
    if index:
        for r in recs:
            if r.kind != "ref":
                continue
            hits = defaultdict(int)
            for x in _grams(r.comp):
                for dt in index.get(x, ()):
                    hits[dt] += 1
            for (dk, t), n in hits.items():
                if n >= max(3, 0.5 * dgrams[(dk, t)]):
                    pairs.add(tuple(sorted((dk, r.key))))
    return sorted(pairs)


# ---------------------------------------------------------------- clustering

class Resolver:
    def __init__(self, recs: list[Rec], decisions: list[dict] | None = None):
        self.recs = {r.key: r for r in sorted(recs, key=lambda r: r.key)}
        self.parent = {k: k for k in self.recs}
        self.members = {k: [k] for k in self.recs}
        self.cache: dict = {}
        self.warnings: list[str] = []
        self.merge_log: list[dict] = []
        self.method: dict[str, dict] = {}
        self.review: dict = {}
        self.rejected_decisions: list[dict] = []
        # a decision is about two citation strings: it applies to every pair of entries with the same text
        self.sig = {k: (k if r.kind == "doc" else "t:" + r.comp) for k, r in self.recs.items()}
        self.same, self.diff, self.stale_decisions = {}, {}, []
        for d in decisions or []:
            if d.get("kind") not in ("same", "different"):
                continue
            if d.get("a") not in self.recs or d.get("b") not in self.recs:
                self.stale_decisions.append(d)
                continue
            sp = tuple(sorted((self.sig[d["a"]], self.sig[d["b"]])))
            (self.same if d["kind"] == "same" else self.diff)[sp] = d
            self._decided_pairs = getattr(self, "_decided_pairs", set()) | {tuple(sorted((d["a"], d["b"])))}

    def find(self, k: str) -> str:
        while self.parent[k] != k:
            self.parent[k] = self.parent[self.parent[k]]
            k = self.parent[k]
        return k

    def verdict(self, a: str, b: str) -> tuple[str, float, dict]:
        pair = (a, b) if a < b else (b, a)
        if pair not in self.cache:
            v = compare(self.recs[pair[0]], self.recs[pair[1]])
            sp = tuple(sorted((self.sig[pair[0]], self.sig[pair[1]])))
            if sp in self.diff:
                v = ("cannot", 0.0, {"rule": "decision: different", "by": self.diff[sp].get("by")})
            elif sp in self.same:
                if v[0] == "cannot" and v[2].get("rule", "").startswith("different "):
                    pass  # identifier rules outrank decisions
                else:
                    v = ("must", 1.8, {"rule": "decision: same", "method": "decision", "by": self.same[sp].get("by")})
            self.cache[pair] = v
        return self.cache[pair]

    def _decided_different(self, ga: str, gb: str) -> bool:
        sa = {self.sig[k] for k in self.members[ga]}
        sb = {self.sig[k] for k in self.members[gb]}
        return any(tuple(sorted((x, y))) in self.diff for x in sa for y in sb)

    def _first_bad(self, ga: str, gb: str, allowed: frozenset | None = None):
        for x in self.members[ga]:
            for y in self.members[gb]:
                v = self.verdict(x, y)
                if (v[0] not in allowed) if allowed else not compatible(v):
                    return x, y, v
        return None

    def _apply_musts(self, pairs: list, verdicts: dict, why: str) -> None:
        for p in sorted(pairs, key=lambda p: (-verdicts[p][1], p)):
            ga, gb = self.find(p[0]), self.find(p[1])
            if ga == gb:
                continue
            bad = self._first_bad(ga, gb, frozenset({"must", "auto", "neutral", "review", "separate"}))
            if bad:
                self._add_review(p[0], p[1], verdicts[p], f"{why}: {bad[2][2].get('rule')}")
            else:
                self._union(p[0], p[1], verdicts[p])

    def _union(self, a: str, b: str, v: tuple) -> None:
        ga, gb = self.find(a), self.find(b)
        keep, gone = sorted((ga, gb))
        self.parent[gone] = keep
        self.members[keep] = sorted(self.members[keep] + self.members.pop(gone))
        self.merge_log.append({"a": a, "b": b, "verdict": v[0], "score": v[1], "rule": v[2].get("rule") or v[2].get("method"),
                               "evidence": {k: v[2][k] for k in sorted(v[2]) if k not in ("rule",)}})
        for k in (a, b):
            self.method.setdefault(k, {"method": v[2].get("method") or v[2].get("rule"), "score": v[1],
                                       "decided_by": v[2].get("by")})

    def _add_review(self, a: str, b: str, v: tuple, reason: str) -> None:
        pair = (a, b) if a < b else (b, a)
        cur = self.review.get(pair)
        if cur is None or v[1] > cur["score"]:
            self.review[pair] = {"a": pair[0], "b": pair[1], "score": v[1], "reason": reason,
                                 "evidence": {k: v[2][k] for k in sorted(v[2])}}

    def run(self) -> None:
        recs = list(self.recs.values())
        pairs = candidate_pairs(recs, self.warnings)
        pairs = sorted(set(pairs) | getattr(self, "_decided_pairs", set()))
        verdicts = {p: self.verdict(*p) for p in pairs}
        # 1. identifier links, blocked only by hard rules (decided 'same' links come last, as overrides)
        musts = [p for p, v in verdicts.items() if v[0] == "must"]
        decided = [p for p in musts if verdicts[p][2].get("rule") == "decision: same"]
        self._apply_musts([p for p in musts if p not in set(decided)], verdicts, "identifier match blocked")
        # 2. ambiguity: an entry that auto-matches two works that must stay apart is not merged at all
        auto = [p for p, v in verdicts.items() if v[0] == "auto"]
        adj = defaultdict(set)
        for a, b in auto:
            adj[a].add(b)
            adj[b].add(a)
        ambiguous = set()
        for x in sorted(adj):
            nb = sorted(adj[x])
            for i, y in enumerate(nb):
                for z in nb[i + 1:]:
                    if self.find(y) != self.find(z) and not compatible(self.verdict(y, z)):
                        ambiguous.add(x)
                        break
                if x in ambiguous:
                    break
        for a, b in auto:
            if a in ambiguous or b in ambiguous:
                self._add_review(a, b, verdicts[(a, b)], "matches two works that conflict with each other")
        # 3. automatic links, best first, complete linkage
        for p in sorted((p for p in auto if p[0] not in ambiguous and p[1] not in ambiguous),
                        key=lambda p: (-verdicts[p][1], p)):
            ga, gb = self.find(p[0]), self.find(p[1])
            if ga == gb:
                continue
            bad = self._first_bad(ga, gb)
            if bad:
                self._add_review(p[0], p[1], verdicts[p], f"merge blocked by {bad[0]} vs {bad[1]}: "
                                 f"{bad[2][0]} ({bad[2][2].get('rule') or ', '.join(bad[2][2].get('contradictions', []))})")
            else:
                self._union(p[0], p[1], verdicts[p])
        # 3b. decisions: applied after the automatic merges, so a decided entry cannot block correct links
        self._apply_musts(decided, verdicts, "decision blocked by a hard rule")
        # 4. review band
        for p, v in verdicts.items():
            if v[0] == "review":
                self._add_review(p[0], p[1], v, v[2].get("rule") or "uncertain match")
        best: dict = {}  # one item per pair of works, keeping the strongest evidence
        decided_apart = set()
        for p, r in sorted(self.review.items()):
            g = tuple(sorted((self.find(p[0]), self.find(p[1]))))
            if g[0] == g[1] or g in decided_apart:
                continue
            if self.diff and self._decided_different(*g):  # a decision already says these works differ
                decided_apart.add(g)
                continue
            if g not in best or r["score"] > best[g][1]["score"]:
                best[g] = (p, r)
        self.review = dict(sorted(best.values()))
        self.doi_typos = sorted(p for p, v in verdicts.items() if v[2].get("possible_doi_typo"))

    def groups(self) -> list[list[str]]:
        return sorted((sorted(m) for m in self.members.values()), key=lambda m: m[0])


# ---------------------------------------------------------------- nodes

def _slug(s: str, n: int = 40) -> str:
    return re.sub(r"[^0-9a-z]+", "_", rp.fold(s)).strip("_")[:n]


def _h(s: str, n: int) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:n]


def _mode(values: list):
    vals = [v for v in values if v not in (None, "", [])]
    if not vals:
        return None
    counts = defaultdict(int)
    for v in vals:
        counts[v] += 1
    return min(counts, key=lambda v: (-counts[v], -len(str(v)), str(v)))


def node_id(members: list[Rec], taken: set) -> str:
    dois = sorted({r.doi for r in members if r.doi and not rp.is_preprint_doi(r.doi)})
    arx = sorted({r.arxiv for r in members if r.arxiv})
    pmids = sorted({r.pmid for r in members if r.pmid})
    isbns = sorted({i for r in members for i in r.isbns})
    docs = sorted(r.key for r in members if r.kind == "doc")
    if dois:
        base = f"doi_{_slug(dois[0])}_{_h(dois[0], 8)}"
    elif arx:
        base = f"arxiv_{_slug(arx[0])}"
    elif pmids:
        base = f"pmid_{pmids[0]}"
    elif isbns:
        base = f"isbn_{isbns[0]}"
    elif docs:
        base = "doc_" + docs[0].split(":", 1)[1]
    else:
        base = "ref_" + _h(min(r.key for r in members), 12)
    nid, i = base, 2
    while nid in taken:
        nid, i = f"{base}_{i}", i + 1
    taken.add(nid)
    return nid


def build_nodes(res: Resolver, idents: dict[str, dict]) -> tuple[dict, dict]:
    """(nodes by id, member key -> node id)."""
    nodes, of, taken = {}, {}, set()
    for keys in res.groups():
        ms = [res.recs[k] for k in keys]
        nid = node_id(ms, taken)
        docs = [r for r in ms if r.kind == "doc"]
        refs = [r for r in ms if r.kind == "ref"]
        rank = {"identity": 0, "quoted": 1, "after-year": 2, "segment": 3}
        titled = sorted((r for r in ms if r.title), key=lambda r: (rank.get(r.title_how, 9), r.key))
        if docs:  # the identity card wins; citations fill what the first page did not show
            ident = idents[docs[0].key]
            title = ident.get("title") or _mode([r.title for r in titled if r.kind == "ref"])
            year = _mode([r.year for r in refs]) or ident.get("year")  # how others cite it beats page-1 guesses
            first = _mode([r.surname for r in refs]) or ident.get("first_author")
        else:
            best_rank = rank.get(titled[0].title_how, 9) if titled else 9
            title = _mode([r.title for r in titled if rank.get(r.title_how, 9) == best_rank])
            year = _mode([r.year for r in refs])
            first = _mode([r.surname for r in refs])
        venue = _mode([r.venue for r in ms])
        vol = _mode([r.volume for r in ms])
        page = _mode([r.page for r in ms])
        label = title or f"{first or '?'} {year or ''}, {venue or ''} {vol or ''}".strip(" ,")
        typ = _mode([t for r in refs for t in sorted(r.types)]) or ("preprint" if any(r.venue_class == "preprint" for r in ms) else None)
        scores = [m["score"] for k in keys if (m := res.method.get(k))]
        nodes[nid] = {
            "id": nid, "label": label, "title": title, "first_author": first, "year": year, "venue": venue,
            "volume": vol, "first_page": page,
            "doi": sorted({r.doi for r in ms if r.doi}), "arxiv": sorted({r.arxiv for r in ms if r.arxiv}),
            "pmid": sorted({r.pmid for r in ms if r.pmid}), "isbn": sorted({i for r in ms for i in r.isbns}),
            "type": typ, "in_corpus": bool(docs),
            "files": sorted(p for d in docs for p in idents[d.key].get("paths", [])),
            "doc_keys": [d.key for d in docs],
            "identity_confidence": idents[docs[0].key].get("confidence") if docs else None,
            "aliases": sorted({r.text for r in refs}),
            "member_keys": keys,
            "confidence": round(min([1.0] + [min(s, 1.0) for s in scores]), 3),
        }
        for k in keys:
            of[k] = nid
    return nodes, of

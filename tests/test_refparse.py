"""Unit tests for every normal form and field extractor (one edge case per assertion group)."""
import pytest

import refparse as rp


# ---------------------------------------------------------------- text extraction residue

def test_ligatures_quotes_dashes_soft_hyphen():
    assert rp.clean_text("eﬃcient ﬁnance ﬂow") == "efficient finance flow"
    assert rp.clean_text("“Deep” ‘x’ a–b c—d e­f") == "\"Deep\" 'x' a-b c-d ef"


def test_latex_residue():
    assert rp.clean_text(r"M{\"u}ller and G{\'e}rard and \c{c}a and {\ss}e \& Co") == "Müller and Gérard and ça and ße & Co"
    assert rp.clean_text(r"\textit{Nature} {Deep} {L}earning") == "Nature Deep Learning"


def test_diacritic_folding_and_compact():
    assert rp.fold("Müller Østergård Łukasz Straße") == "muller ostergard lukasz strasse"
    assert rp.compact("Self-super-\nvised  learn ing!") == "selfsupervisedlearning"
    c, m = rp.compact_map("Ab-c")
    assert c == "abc" and m == [0, 1, 3]


@pytest.mark.parametrize("a,b", [("Müller", "Mueller"), ("Müller", "Muller"), ("van der Berg", "Berg"),
                                 ("De Groot", "DeGroot"), ("O'Brien", "OBrien"), ("Gödel", "Goedel")])
def test_surname_keys_match(a, b):
    assert rp.surname_keys(a) & rp.surname_keys(b)


def test_surname_keys_differ():
    assert not rp.surname_keys("Smith") & rp.surname_keys("Smyth")


# ---------------------------------------------------------------- identifiers

@pytest.mark.parametrize("raw", ["https://doi.org/10.1000/ABC.123.", "doi:10.1000/abc.123", "DOI: 10.1000/Abc.123,",
                                 "http://dx.doi.org/10.1000/abc.123;", "doi.org/10.1000%2Fabc.123"])
def test_doi_variants_normalize(raw):
    assert rp.find_dois(raw) == ["10.1000/abc.123"]


def test_doi_balanced_parentheses_and_sici():
    assert rp.find_dois("(see doi:10.1002/(SICI)1097-4571(199806)49:8<693::AID-ASI4>3.0.CO;2-0)") == \
        ["10.1002/(sici)1097-4571(199806)49:8<693::aid-asi4>3.0.co;2-0"]
    assert rp.normalize_doi("10.1000/abc)") == "10.1000/abc"


def test_preprint_dois():
    assert rp.is_preprint_doi("10.48550/arxiv.1706.03762")
    assert rp.is_preprint_doi("10.1101/2020.03.01.123456")
    assert not rp.is_preprint_doi("10.1101/gad.123.4.567")  # Genes & Development, a journal
    assert not rp.is_preprint_doi("10.1038/nature14539")


@pytest.mark.parametrize("text,aid", [("arXiv:1706.03762v5", "1706.03762"), ("arXiv preprint arXiv:1706.03762", "1706.03762"),
                                      ("CoRR abs/1512.03385", "1512.03385"), ("https://arxiv.org/abs/2101.00001v2", "2101.00001"),
                                      ("doi:10.48550/arXiv.2101.00001", "2101.00001"), ("arXiv:hep-th/9901001v2", "hep-th/9901001"),
                                      ("arXiv:math.GT/0309136", "math/0309136"), ("ArXiv e-prints, 1312.6114", "1312.6114")])
def test_arxiv_ids(text, aid):
    assert rp.find_arxiv(text) == aid


def test_arxiv_doi_is_not_kept_as_doi():
    assert rp.find_dois("doi:10.48550/arXiv.2101.00001") == []


def test_isbn10_to_13_and_checksum():
    assert rp.find_isbns("ISBN 0-306-40615-2") == ["9780306406157"]
    assert rp.find_isbns("ISBN-13: 978-0-306-40615-7") == ["9780306406157"]
    assert rp.find_isbns("ISBN 0-306-40615-3") == []  # bad checksum


def test_pmid_pmcid():
    d = rp.parse_reference("Smith J. Title of the thing here. Lancet. 2020;1:2. PMID: 32109013. PMCID: PMC7092803")
    assert d["pmid"] == "32109013" and d["pmcid"] == "7092803"


# ---------------------------------------------------------------- years

def test_year_parenthesised_and_suffix():
    assert rp.find_year("Smith, J. (2020a). Title about 1999 data. J. X, 3.")[:2] == (2020, "a")


def test_year_ignores_access_dates_and_ids():
    assert rp.find_year("WHO. (2020). Report. Retrieved from https://who.int/2021 (accessed 12 May 2023)")[0] == 2020
    assert rp.find_year("Vaswani A. Attention. arXiv:2101.00001, 2017.")[0] == 2017


def test_year_last_for_ieee_and_none_for_nd():
    assert rp.find_year('A. B, "Census 1990 revisited," J. X, vol. 3, 2004.')[0] == 2004
    assert rp.find_year("Smith, J. (n.d.). Untitled manuscript.")[0] is None


def test_year_author_date_without_parentheses():
    assert rp.find_year("Kuhn, Thomas S. 1962. The Structure of Revolutions in 1970s Science. Chicago Press.")[0] == 1962


# ---------------------------------------------------------------- authors, titles, venues

@pytest.mark.parametrize("text,surname", [
    ("He, K., Zhang, X. (2016). Deep residual learning.", "He"),
    ("K. He, X. Zhang, and J. Sun, \"Deep residual,\" 2016.", "He"),
    ("Smith JA, Jones B. Effects of aspirin. N Engl J Med. 2020;1:2.", "Smith"),
    ("Ashish Vaswani, Noam Shazeer. 2017. Attention Is All You Need.", "Vaswani"),
    ("van der Berg, J. & de la Cruz, M. (2018). Title.", "van der Berg"),
    ("G. 't Hooft, Nucl. Phys. B 35, 167 (1971).", "'t Hooft"),
    ("World Health Organization. (2020). Report.", "World Health Organization"),
    ("SMITH, J. (2001). Title in capitals.", "SMITH"),
    ("Samuel R. Bowman, Gabor Angeli, and Chris Manning. 2015. A corpus.", "Bowman"),
    ("Peter F Brown, Peter V Desouza. 1992. Class-based n-gram models.", "Brown"),
    ("Quoc Le and Tomas Mikolov. 2014. Distributed representations.", "Le"),
    ("Marie-Catherine De Marneffe, Mandy Simons. 2019. The CommitmentBank.", "De Marneffe"),
    ("Kuhn, Thomas S. 1962. The Structure.", "Kuhn"),
])
def test_first_surname(text, surname):
    assert rp.first_surname(rp.clean_text(text)) == surname


@pytest.mark.parametrize("text,title", [
    ('K. He, X. Zhang, "Deep residual learning for image recognition," in Proc. CVPR, 2016.', "Deep residual learning for image recognition"),
    ("He, K. (2016). Deep residual learning for image recognition. In Proceedings of CVPR (pp. 770-778).", "Deep residual learning for image recognition"),
    ("LeCun, Y., Bengio, Y. & Hinton, G. Deep learning. Nature 521, 436-444 (2015).", "Deep learning"),
    ("Smith JA, Jones B. Effects of aspirin on heart attacks in adults. N Engl J Med. 2020;382(8):727-733.", "Effects of aspirin on heart attacks in adults"),
    ("Kuhn, Thomas S. 1962. The Structure of Scientific Revolutions. Chicago: University of Chicago Press.", "The Structure of Scientific Revolutions"),
    ("Kuhn, Thomas S. The Structure of Scientific Revolutions. Chicago: University of Chicago Press, 1962.", "The Structure of Scientific Revolutions"),
    ("Doe, J. (2001). Deep vs. shallow nets in practice. J. X, 1, 2.", "Deep vs. shallow nets in practice"),
])
def test_find_title(text, title):
    assert rp.find_title(rp.clean_text(text))[0] == title


def test_titleless_physics_reference():
    d = rp.parse_reference("A. Einstein, B. Podolsky, and N. Rosen, Phys. Rev. 47, 777 (1935).")
    assert d["title"] is None and d["titleless"] and (d["venue"], d["volume"], d["page"], d["year"]) == ("Phys. Rev", "47", "777", 1935)


def test_vancouver_and_apa_volume_page():
    v = rp.parse_reference("Smith JA. Effects of aspirin on hearts. N Engl J Med. 2020;382(8):727-733.")
    assert (v["venue"], v["volume"], v["page"]) == ("N Engl J Med", "382", "727")
    a = rp.parse_reference("Doe, J. (2020). A title here today. J. Vis. Res., 5(2), 10-20.")
    assert (a["venue"], a["volume"], a["page"]) == ("J. Vis. Res.", "5", "10")


@pytest.mark.parametrize("a,b,ok", [("Proc. IEEE", "Proceedings of the IEEE", True),
                                    ("Phys. Rev. Lett.", "Physical Review Letters", True),
                                    ("Proc. Natl. Acad. Sci. U.S.A.", "Proceedings of the National Academy of Sciences of the United States of America", True),
                                    ("PNAS", "Proceedings of the National Academy of Sciences", True),
                                    ("J. Mach. Learn. Res.", "Journal of Machine Learning Research", True),
                                    ("Nature", "Nature Physics", False), ("Phys. Rev. B", "Phys. Rev. E", False)])
def test_venue_compatible(a, b, ok):
    assert rp.venue_compatible(a, b) is ok


# ---------------------------------------------------------------- markers and types

def test_relation_markers_only_at_title_start():
    assert rp.relation_markers("Immune response to vaccination") == frozenset()
    assert rp.relation_markers("Reply to Comment on X") == {"reply"}
    assert rp.relation_markers("Deep X", 'Comment on "') == {"comment"}
    assert "erratum" in rp.parse_reference("A. B, Phys. Rev. Lett. 99, 059901(E) (2007).")["markers"]


def test_part_and_edition():
    assert rp.find_part("Theory of things, Part II: applications") == 2
    assert rp.find_part("Part 1. Basics") == 1
    assert rp.find_edition("Wiley, 3rd ed.") == 3 and rp.find_edition("second edition") == 2
    assert rp.find_edition("2. Aufl. Springer") == 2


def test_types_chapter_book_dataset_thesis():
    ch = rp.parse_reference("Doe, A. (2010). A chapter. In: J. Smith (Ed.), The Handbook (pp. 1-20). Springer.")
    bk = rp.parse_reference("Smith, J. (2010). The Handbook. Springer. ISBN 978-0-306-40615-7")
    ds = rp.parse_reference("Smith, J. (2020). Benchmark images [Data set]. Zenodo. https://doi.org/10.5281/zenodo.1")
    th = rp.parse_reference("Lee, K. (2019). Graph things (Doctoral dissertation). MIT.")
    pr = rp.parse_reference("He, K. (2016). Deep residual learning. In Proceedings of the IEEE CVPR (pp. 770-778).")
    assert "chapter" in ch["types"] and "book" in bk["types"] and "dataset" in ds["types"] and "thesis" in th["types"]
    assert "chapter" not in pr["types"]


def test_generic_and_informative_titles():
    assert rp.is_generic_title("Editorial") and rp.is_generic_title("Introduction")
    assert not rp.is_informative_title("Deep learning")
    assert rp.is_informative_title("Deep residual learning for image recognition")


def test_repeated_author_dash():
    assert rp.REPEATED_AUTHOR_RE.match("———. 2005. Title.")
    assert rp.author_block("Kuhn, Thomas S. 1962. The Structure.") == "Kuhn, Thomas S."


def test_parseable_flag():
    assert not rp.parse_reference("ibid.")["parseable"]
    assert rp.parse_reference("Smith, J. (2020). A real title here. J. X, 1, 2.")["parseable"]

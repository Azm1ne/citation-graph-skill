"""Pair rules (must merge / must not merge) and clustering behaviour of the resolver."""
import random

import pytest

import refparse as rp
import resolve as rs


def R(text, key, lst=None, doc="doc:x"):
    return rs.ref_rec(key, doc, lst or ("list-" + key), rp.parse_reference(text))


def D(key, **ident):
    return rs.doc_rec(key, ident)


MUST_MERGE = [  # (name, a, b): the same work cited differently
    ("IEEE vs APA", 'K. He, X. Zhang, S. Ren, and J. Sun, "Deep residual learning for image recognition," in Proc. IEEE CVPR, 2016, pp. 770-778.',
     "He, K., Zhang, X., Ren, S., & Sun, J. (2016). Deep residual learning for image recognition. In Proceedings of the IEEE Conference on Computer Vision and Pattern Recognition (pp. 770-778)."),
    ("Nature vs Vancouver", "LeCun, Y., Bengio, Y. & Hinton, G. Deep learning. Nature 521, 436-444 (2015).",
     "LeCun Y, Bengio Y, Hinton G. Deep learning. Nature. 2015;521(7553):436-44."),
    ("abbreviated vs full venue", "Smith, J. (2019). Signal recovery from sparse random projections at scale. Proc. IEEE, 107(4), 700-712.",
     "J. Smith, \"Signal recovery from sparse random projections at scale,\" Proceedings of the IEEE, vol. 107, no. 4, pp. 700-712, 2019."),
    ("initials vs full names, name order", "Smith, John A. (2018). Robust estimation of sparse covariance structures. Ann. Stat., 46, 1-30.",
     "J. A. Smith, \"Robust estimation of sparse covariance structures,\" Annals of Statistics, vol. 46, pp. 1-30, 2018."),
    ("et al. truncation", "Garcia, M., Chen, L., Okafor, D., & Ito, K. (2021). Transfer learning for low-resource speech recognition. TASLP, 29, 1-12.",
     "Garcia M, et al. Transfer learning for low-resource speech recognition. TASLP. 2021;29:1-12."),
    ("capitalisation and punctuation", "Doe, J. (2017). Transfer Learning: A Survey Of Methods And Applications For Vision. J. AI Res., 3, 1-9.",
     "Doe J. Transfer learning - a survey of methods and applications for vision. J AI Res. 2017;3:1-9."),
    ("typo in title", "Smith, J. (2018). Convolutional neural networks for sentence classificaton. EMNLP.",
     "Smith J. Convolutional neural networks for sentence classification. In: EMNLP 2018."),
    ("title-less physics vs titled", "A. Einstein, B. Podolsky, and N. Rosen, Phys. Rev. 47, 777 (1935).",
     "Einstein, A., Podolsky, B., & Rosen, N. (1935). Can quantum-mechanical description of physical reality be considered complete? Physical Review, 47(10), 777."),
    ("year off by one", "Garcia, M. (2019). Online-first effects of widespread climate variability on crops. Nat. Clim., 3, 4.",
     'M. García, "Online-first effects of widespread climate variability on crops," Nat. Clim., vol. 3, 2020.'),
    ("diacritics Müller/Mueller", "Müller, H. (2019). A long informative title about thermal transport in graphene. Phys. B, 12, 45.",
     "Mueller H. A long informative title about thermal transport in graphene. Phys B. 2019;12:45."),
    ("DOI in one only", "Smith, J. (2020). Inference of gene regulatory networks from single-cell data. Nat. Methods, 17, 1-9. https://doi.org/10.1038/s41592-020-0001-1",
     "Smith J. Inference of gene regulatory networks from single-cell data. Nat Methods. 2020;17:1-9."),
    ("DOI variants", "Smith, J. (2020). Foo bar baz qux. J. Things, 1, 2. https://doi.org/10.1000/ABC.123.",
     'J. Smith, "Foo bar baz qux," J. Things, 2020, doi:10.1000/abc.123'),
    ("arXiv v1 vs v5", "Vaswani A, et al. Attention is all you need. arXiv:1706.03762v1, 2017.",
     "A. Vaswani et al., Attention Is All You Need, arXiv preprint arXiv:1706.03762v5 (2017)."),
    ("old-style arXiv", "Maldacena, J. (1997). The large N limit of superconformal field theories. arXiv:hep-th/9711200.",
     "J. Maldacena, Adv. Theor. Math. Phys. 2, 231 (1998), arXiv:hep-th/9711200v3."),
    ("preprint vs published", "Vaswani A, et al. Attention is all you need. arXiv:1706.03762, 2017.",
     "Vaswani, A., Shazeer, N., et al. (2017). Attention is all you need. In Advances in Neural Information Processing Systems (pp. 5998-6008)."),
    ("same work, two hosting URLs", "Alec Radford, Karthik Narasimhan, Tim Salimans, and Ilya Sutskever. Improving language understanding by generative pre-training. 2018. URL https://s3-us-west-2.amazonaws.com/openai-assets/x.pdf",
     "Radford, A., Narasimhan, K., Salimans, T., and Sutskever, I. Improving language understanding by generative pre-training. 2018. https://openai.com/blog/language-unsupervised"),
    ("ISBN-10 vs ISBN-13", "Kuhn, T. (1962). The structure of scientific revolutions. University of Chicago Press. ISBN 0-226-45808-3",
     "Kuhn TS. The Structure of Scientific Revolutions. Chicago: Univ. Chicago Press; 1962. ISBN 978-0-226-45808-3"),
]

MUST_NOT_MERGE = [  # (name, a, b, same list?)
    ("two different DOIs", "Smith, J. (2020). Foo bar baz qux long title here. J. Things. doi:10.1000/a1",
     "Smith, J. (2020). Foo bar baz qux long title here. J. Things. doi:10.1000/a2", False),
    ("Smith 2020a vs 2020b", "Smith, J. (2020a). Deep models of learning systems at scale. J. ML.",
     "Smith, J. (2020b). Deep models of learning systems at scale II. J. ML.", True),
    ("Part I vs Part II", "Smith, J. (2020). Theory of everything, Part I: foundations of physics. J. Phys.",
     "Smith, J. (2020). Theory of everything, Part II: applications of physics. J. Phys.", False),
    ("longer title", "Vaswani, A. (2017). Attention is all you need. NeurIPS.",
     "Subakan, C. (2017). Attention is all you need in speech separation. ICASSP.", False),
    ("generic title", "Smith, J. (2020). Editorial. Nature 580, 1 (2020).", "Smith, J. (2020). Editorial. Science 368, 7 (2020).", False),
    ("erratum vs original", "He, K. (2016). Erratum: Deep residual learning for image recognition. CVPR.",
     "He, K. (2016). Deep residual learning for image recognition. CVPR.", False),
    ("reply vs original", 'He, K. (2016). Reply to "Deep residual learning for image recognition". PRL.',
     "He, K. (2016). Deep residual learning for image recognition. CVPR.", False),
    ("book vs chapter", "Smith, J. (2010). Handbook of everything we know. Springer. ISBN 978-0-306-40615-7",
     "Doe, A. (2010). Some chapter on handbooks. In: J. Smith (Ed.), Handbook of everything we know (pp. 1-20). Springer.", False),
    ("dataset vs paper", "Smith, J. (2020). ImageNet-style benchmark for widespread object recognition [Data set]. Zenodo. https://doi.org/10.5281/zenodo.1",
     "Smith, J. (2020). ImageNet-style benchmark for widespread object recognition. J. Vis. Res., 5, 1-10.", False),
    ("software vs paper", "Lee, K. (2021). GraphKit: scalable graph analytics in Python [Computer software]. https://github.com/x/graphkit",
     "Lee, K. (2021). GraphKit: scalable graph analytics in Python. J. Open Source Softw., 6(60), 3000.", False),
    ("Nature vs Nature Physics", "A. Smith, Nature 521, 436 (2015).", "A. Smith, Nature Physics 521, 436 (2015).", False),
    ("Phys. Rev. B vs E", "A. Smith, Phys. Rev. B 75, 045123 (2007).", "A. Smith, Phys. Rev. E 75, 045123 (2007).", False),
    ("different editions", "Kuhn, T. (1970). The structure of scientific revolutions (2nd ed.). University of Chicago Press.",
     "Kuhn, T. (1970). The structure of scientific revolutions (3rd ed.). University of Chicago Press.", False),
    ("title-less web documents, different URLs", "B. P. Abbott et al., https://dcc.ligo.org/LIGO-P1500213/public/main",
     "B. P. Abbott et al., https://dcc.ligo.org/LIGO-P1500217/public/main", False),
    ("series: second vs third challenge", "Dagan, I. (2006). The second PASCAL recognising textual entailment challenge. RTE Workshop.",
     "Dagan, I. (2007). The third PASCAL recognising textual entailment challenge. RTE Workshop.", False),
    ("series: 2014 vs 2015 findings", "Bojar, O. (2014). Findings of the 2014 workshop on statistical machine translation. WMT.",
     "Bojar, O. (2015). Findings of the 2015 workshop on statistical machine translation. WMT.", False),
    ("same author+year, different works", "Smith, J. (2020). Learning to rank documents with neural networks. SIGIR.",
     "Smith, J. (2020). Neural question answering over knowledge bases. ACL.", False),
]


@pytest.mark.parametrize("name,a,b", MUST_MERGE)
def test_must_merge(name, a, b):
    v = rs.compare(R(a, "a"), R(b, "b"))
    assert v[0] in ("must", "auto"), (name, v)


@pytest.mark.parametrize("name,a,b,same_list", MUST_NOT_MERGE)
def test_must_not_merge(name, a, b, same_list):
    v = rs.compare(R(a, "a", "L" if same_list else None), R(b, "b", "L" if same_list else None))
    assert v[0] not in ("must", "auto", "neutral"), (name, v)


def test_symmetric():
    for _, a, b in MUST_MERGE[:6]:
        x, y = R(a, "a"), R(b, "b")
        assert rs.compare(x, y)[0] == rs.compare(y, x)[0]


def test_truncated_title_goes_to_review():
    v = rs.compare(R("Smith, J. (2019). Deep residual learning for image recognition at very large scale. CVPR.", "a"),
                   R("Smith J. Deep residual learning for image recognit. CVPR 2019.", "b"))
    assert v[0] == "review"


def test_folder_doc_matching_and_short_titles():
    doc = D("doc:1", title="Deep learning", first_author="LeCun", year=2015)
    assert rs.compare(doc, R("LeCun, Y., Bengio, Y. & Hinton, G. Deep learning. Nature 521, 436-444 (2015).", "r1"))[0] == "auto"
    assert rs.compare(doc, R("Goodfellow, I., Bengio, Y., & Courville, A. (2016). Deep learning. MIT Press.", "r2"))[0] not in ("auto", "must")
    assert rs.compare(doc, R("Smith, J. (2015). Deep learning for protein folding. Nature 1, 2 (2015).", "r3"))[0] not in ("auto", "must")


def test_folder_doc_subtitle_rules():
    full = D("doc:1", title="Graph partitioning for sparse networks: a survey of methods", first_author="Lee", year=2020)
    assert rs.compare(full, R("Lee, K. (2020). Graph partitioning for sparse networks. J. X, 1, 2.", "r"))[0] == "auto"
    tiny = D("doc:3", title="Graph things: a survey of methods", first_author="Lee", year=2020)
    assert rs.compare(tiny, R("Lee, K. (2020). Graph things. J. X, 1, 2.", "r3"))[0] == "review"  # short main title
    short = D("doc:2", title="Graph neural networks for citation analysis", first_author="Lee", year=2020)
    v = rs.compare(short, R("Lee, K. (2021). Graph neural networks for citation analysis: revisited. J. X, 1, 2.", "r2"))
    assert v[0] != "auto"


def test_two_folder_docs_never_auto_merge():
    a = D("doc:1", title="A long informative title about graph partitioning methods", first_author="Lee", year=2020)
    b = D("doc:2", title="A long informative title about graph partitioning methods", first_author="Lee", year=2020)
    assert rs.compare(a, b)[0] == "review"


def _run(recs, decisions=None):
    res = rs.Resolver(recs, decisions)
    res.run()
    return res


def test_no_transitive_chaining():
    a = R("Smith, J. (2020). Deep graph models for citation networks. In Proceedings of KDD (pp. 1-10).", "a")
    b = R("Smith J. Deep graph models for citation networks. 2020.", "b")
    c = R("Smith, J. (2021). Deep graph models for citation networks. Journal of Graph Research, 3, 1-20.", "c")
    res = _run([a, b, c])
    assert res.find("a") != res.find("c")
    assert res.review


def test_ambiguous_attachment_is_not_guessed():
    x = R("Kuhn, T. (1970). The structure of scientific revolutions (2nd ed.). University of Chicago Press.", "x")
    y = R("Kuhn, T. (1970). The structure of scientific revolutions (3rd ed.). University of Chicago Press.", "y")
    z = R("Kuhn, T. (1970). The structure of scientific revolutions. University of Chicago Press.", "z")
    res = _run([x, y, z])
    assert len({res.find("x"), res.find("y"), res.find("z")}) == 3
    assert any("conflict" in r["reason"] for r in res.review.values())


def test_duplicate_entry_in_one_list_goes_to_review():
    a = R("Smith, J. (2020). A title. J. X. doi:10.1000/dup", "a", "L")
    b = R("Smith, J. (2020). A title. J. X. doi:10.1000/dup", "b", "L")
    res = _run([a, b])
    assert res.find("a") != res.find("b") and res.review


def test_identifier_cluster_merges_many_styles():
    recs = [R(f"Author{i}, X. (2020). Variant title {i}. J. doi:10.1000/same", f"k{i}") for i in range(5)]
    recs[0] = R("He, K. (2020). Some title. doi:10.1000/SAME.", "k0")
    res = _run(recs)
    assert len({res.find(r.key) for r in recs}) <= 2  # all share the DOI; titles that disagree go to review


def test_decisions_override_but_not_identifier_rules():
    a = R("Smith, J. (2019). Deep residual learning for image recognition at very large scale. CVPR.", "a")
    b = R("Smith J. Deep residual learning for image recognit. CVPR 2019.", "b")
    res = _run([a, b], [{"kind": "same", "a": "a", "b": "b", "by": "model"}])
    assert res.find("a") == res.find("b")
    c = R("He, K. (2016). Deep residual learning for image recognition. CVPR.", "c")
    d = R("K. He, \"Deep residual learning for image recognition,\" in Proc. CVPR, 2016.", "d")
    res = _run([c, d], [{"kind": "different", "a": "c", "b": "d", "by": "user"}])
    assert res.find("c") != res.find("d")
    e = R("Smith, J. (2020). Foo bar baz qux long title here. J. Things. doi:10.1000/a1", "e")
    f = R("Smith, J. (2020). Foo bar baz qux long title here. J. Things. doi:10.1000/a2", "f")
    res = _run([e, f], [{"kind": "same", "a": "e", "b": "f", "by": "user"}])
    assert res.find("e") != res.find("f")  # two DOIs never merge, even by decision


def test_deterministic_regardless_of_input_order():
    texts = [m[1] for m in MUST_MERGE] + [m[2] for m in MUST_MERGE] + [m[1] for m in MUST_NOT_MERGE]
    recs = [R(t, f"k{i:03d}") for i, t in enumerate(texts)]
    first = _run(recs)
    for seed in range(3):
        shuffled = list(recs)
        random.Random(seed).shuffle(shuffled)
        again = _run([R(r.text, r.key) for r in shuffled])
        assert again.groups() == first.groups()
        assert [m["a"] + m["b"] for m in again.merge_log] == [m["a"] + m["b"] for m in first.merge_log]


def test_node_ids_unique_and_stable():
    recs = [R("Smith, J. (2020). A title. J. X. doi:10.1000/dup", "a", "L1"), R("Smith, J. (2020). A title. J. X. doi:10.1000/dup", "b", "L2")]
    res = _run(recs)
    nodes, of = rs.build_nodes(res, {})
    assert len(nodes) == 1 and next(iter(nodes)).startswith("doi_10_1000_dup_")


def test_different_decision_covers_the_whole_work():
    rte1a = R("Dagan, I., Glickman, O., Magnini, B. (2006). The PASCAL recognising textual entailment challenge. MLCW.", "a1")
    rte1b = R("Ido Dagan, Oren Glickman, and Bernardo Magnini. The PASCAL recognising textual entailment challenge. In Machine Learning Challenges, 2006.", "a2")
    rte3 = R("Giampiccolo, D., Magnini, B., Dagan, I. (2007). The third PASCAL recognizing textual entailment challenge. ACL-PASCAL.", "b1")
    res = _run([rte1a, rte1b, rte3], [{"kind": "different", "a": "a1", "b": "b1", "by": "model"}])
    assert res.find("a1") == res.find("a2") != res.find("b1")
    assert not res.review  # the sibling pair (a2, b1) is not asked again


def test_numbers_in_titles_normalised():
    assert rs._numbers("Squad: 100,000+ questions") == rs._numbers("Squad: 100,000þ questions") == rs._numbers("100, 000+")
    assert rs._numbers("The second challenge") == rs._numbers("The 2nd challenge") != rs._numbers("The third challenge")


def test_same_decision_does_not_break_existing_links():
    doc = D("doc:A", title="Graph neural networks for large-scale citation analysis", first_author="Smith", year=2024)
    full = R("Smith, A. (2024). Graph neural networks for large-scale citation analysis. arXiv:2401.01234.", "full")
    trunc = R("Smith, A. (2024). Graph neural networks for large-scale citation. arXiv preprint.", "trunc")
    res = _run([doc, full, trunc], [{"kind": "same", "a": "full", "b": "trunc", "by": "model"}])
    assert res.find("doc:A") == res.find("full") == res.find("trunc")

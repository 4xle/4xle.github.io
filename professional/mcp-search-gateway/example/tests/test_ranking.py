import pytest
from toolgate.backends import demo_backends
from toolgate.ranking import HybridIndex
from toolgate.text import HashingEmbedder, TfidfIndex, cosine, words


@pytest.fixture(scope="module")
def index() -> HybridIndex:
    tools = [spec for backend in demo_backends() for spec in backend.tools()]
    return HybridIndex(tools, HashingEmbedder())


def test_embedding_is_deterministic_and_unit_length():
    a = HashingEmbedder().embed("add two numbers")
    b = HashingEmbedder().embed("add two numbers")
    assert a == b
    assert sum(v * v for v in a) == pytest.approx(1.0)


def test_empty_text_embeds_to_zero_vector():
    assert not any(HashingEmbedder().embed("   "))


def test_concepts_make_paraphrases_close():
    embed = HashingEmbedder().embed
    assert cosine(embed("sum"), embed("add")) > cosine(embed("sum"), embed("delete"))


def test_words_strips_plurals_and_underscores():
    assert words("list_notes") == ["list", "note"]
    assert words("Notes ADD") == ["note", "add"]
    assert words("glass") == ["glass"]


def test_tfidf_prefers_rare_terms():
    tfidf = TfidfIndex(["alpha common", "beta common", "gamma common"])
    scores = tfidf.scores("beta")
    assert scores.index(max(scores)) == 1
    assert tfidf.scores("unknownword") == [0.0, 0.0, 0.0]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("sum two numbers", "calculator.add"),
        ("square root", "calculator.sqrt"),
        ("jot down a memo", "notes.create_note"),
        ("find my notes", "notes.search_notes"),
        ("book a new meeting", "calendar.create_event"),
    ],
)
def test_paraphrase_queries_find_the_right_tool(index, query, expected):
    names = [h.name for h in index.search(query, 3)]
    assert expected in names


def test_hits_are_sorted_and_bounded(index):
    hits = index.search("delete a ticket", 10)
    assert len(hits) == 10
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    assert all(0 < h.score <= 1 for h in hits)
    assert hits[0].name == "tickets.delete_ticket"


def test_blend_is_seventy_thirty(index):
    for hit in index.search("multiply", 5):
        assert hit.score == pytest.approx(
            0.7 * hit.semantic + 0.3 * hit.keyword, abs=2e-3
        )


def test_empty_query_returns_nothing(index):
    assert index.search("   ", 5) == []


def test_empty_catalogue_returns_nothing():
    assert HybridIndex([], HashingEmbedder()).search("anything", 5) == []


@pytest.mark.parametrize("weight", [-0.1, 1.1])
def test_weight_must_be_a_fraction(weight):
    with pytest.raises(ValueError):
        HybridIndex([], HashingEmbedder(), semantic_weight=weight)

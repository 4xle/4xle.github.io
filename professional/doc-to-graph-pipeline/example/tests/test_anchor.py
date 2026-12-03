from docgraph.anchor import anchor_quote

TEXT = "Intro line.\nBirch Ltd  supplies\n  Cedar Works. Tail."


def test_exact_match() -> None:
    span = anchor_quote("xx Alder Works owns Elm Ltd. yy", "Alder Works owns Elm Ltd")
    assert span is not None and span.method == "exact"
    assert (span.start, span.end) == (3, 27)


def test_whitespace_variant_maps_back_to_original_offsets() -> None:
    span = anchor_quote(TEXT, "Birch Ltd supplies Cedar Works")
    assert span is not None and span.method == "normalised"
    assert TEXT[span.start:span.end] == "Birch Ltd  supplies\n  Cedar Works"


def test_missing_quote_is_none_not_a_guess() -> None:
    assert anchor_quote(TEXT, "Birch Ltd owns Cedar Works") is None


def test_empty_quote_is_none() -> None:
    assert anchor_quote(TEXT, "   ") is None

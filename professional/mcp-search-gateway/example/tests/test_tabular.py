import json
import random

import pytest
from toolgate.tabular import TabularDecodeError, decode, encode, split_row

NOTES = [
    {"id": "note-001", "title": "Groceries", "tags": ["home"]},
    {"id": "note-002", "title": "Standup agenda", "tags": []},
    {"id": "note-003", "title": "Ideas, unsorted", "tags": ["work", "later"]},
]


def test_table_writes_header_once():
    text = encode(NOTES)
    assert text.splitlines() == [
        "[3]{id,title,tags}:",
        'note-001,Groceries,["home"]',
        "note-002,Standup agenda,[]",
        'note-003,"Ideas, unsorted",["work","later"]',
    ]
    assert decode(text) == NOTES


def test_table_is_smaller_than_json():
    assert len(encode(NOTES)) < len(json.dumps(NOTES, separators=(",", ":")))


def test_dict_with_nested_table_round_trips():
    data = {"total": 3, "next": None, "items": NOTES, "label": "page one"}
    text = encode(data)
    assert "items[3]{id,title,tags}:" in text
    assert decode(text) == data


@pytest.mark.parametrize(
    "value",
    [
        "01",
        "1e5",
        "-0",
        "true",
        "null",
        "",
        " padded ",
        "a,b",
        'say "hi"',
        "back\\slash",
        "two\nlines",
        "[not a list",
        "{brace",
        "café ☕",
        "x: y",
        0,
        -1.5,
        True,
        None,
        [1, "two"],
        {"k": "v"},
    ],
)
def test_awkward_cells_survive(value):
    rows = [{"v": value, "w": "plain"}, {"v": "plain", "w": value}]
    assert decode(encode(rows)) == rows
    assert decode(encode({"v": value})) == {"v": value}


def test_non_tabular_values_fall_back_to_json():
    for data in ([1, 2, 3], [{"a": 1}], [{"a": 1}, {"b": 2}], "text", 42, None, {}):
        assert decode(encode(data)) == data


def _random_value(rng: random.Random, depth: int = 0):
    kind = rng.randrange(7 if depth < 2 else 5)
    alphabet = 'ab ,"\\\n:[]{}-0123.étrue'
    if kind == 0:
        return "".join(rng.choice(alphabet) for _ in range(rng.randrange(6)))
    if kind == 1:
        return rng.randint(-1000, 1000)
    if kind == 2:
        return rng.choice([True, False, None])
    if kind == 3:
        return round(rng.uniform(-10, 10), 3)
    if kind == 4:
        return rng.choice(["true", "null", "12", "word", "two words"])
    if kind == 5:
        return [_random_value(rng, depth + 1) for _ in range(rng.randrange(3))]
    return {f"k{i}": _random_value(rng, depth + 1) for i in range(rng.randrange(3))}


def test_seeded_fuzz_round_trip():
    rng = random.Random(20251214)
    for _ in range(500):
        columns = [f"c{i}" for i in range(rng.randint(1, 4))]
        rows = [
            {c: _random_value(rng) for c in columns} for _ in range(rng.randint(2, 6))
        ]
        assert decode(encode(rows)) == rows
        record = {"meta": _random_value(rng), "rows": rows}
        assert decode(encode(record)) == record


def test_split_row_handles_json_cells():
    assert split_row('a,"b,c",[1,2],{"x":1},true,7') == [
        "a",
        "b,c",
        [1, 2],
        {"x": 1},
        True,
        7,
    ]


@pytest.mark.parametrize(
    "text",
    [
        "[2]{a,b}:\nx,y",  # header promises two rows
        "[1]{a,b}:\nx",  # too few cells
        '[1]{a}:\n"unterminated',  # bad JSON cell
        "[1]{a}:\nx,",  # trailing empty cell
        "total: 1\nnot a key line",
        "definitely not json",
    ],
)
def test_malformed_input_raises(text):
    with pytest.raises(TabularDecodeError):
        decode(text)

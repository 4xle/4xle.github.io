from datetime import date

import pytest

from monthly_index.months import Month, last_complete_month, month_range, trailing


def test_parse_and_format_round_trip() -> None:
    assert str(Month.parse("2016-01")) == "2016-01"
    assert Month.parse("2024-12").compact == "202412"


@pytest.mark.parametrize("text", ["2024-13", "2024-00", "24-01", "2024/01", "2024-1"])
def test_parse_rejects_bad_input(text: str) -> None:
    with pytest.raises(ValueError):
        Month.parse(text)


def test_shift_crosses_year_boundaries() -> None:
    assert Month(2024, 1).shift(-1) == Month(2023, 12)
    assert Month(2023, 12).shift(1) == Month(2024, 1)
    assert Month(2024, 3).shift(-27) == Month(2021, 12)


def test_last_complete_month_in_january_is_previous_december() -> None:
    assert last_complete_month(date(2025, 1, 1)) == Month(2024, 12)
    assert last_complete_month(date(2025, 1, 31)) == Month(2024, 12)


def test_trailing_twelve_is_chronological_and_wraps_year() -> None:
    months = trailing(Month(2024, 3), 12)
    assert months[0] == Month(2023, 4)
    assert months[-1] == Month(2024, 3)
    assert months == sorted(months)


def test_month_range_empty_when_reversed() -> None:
    assert month_range(Month(2024, 5), Month(2024, 4)) == []

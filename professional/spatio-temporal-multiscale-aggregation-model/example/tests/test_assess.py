import pytest

from monthly_index.assess import Status, assess_month, assess_trailing
from monthly_index.months import Month


def march_series(values: dict[int, float | None]) -> dict[Month, float | None]:
    return {Month(year, 3): value for year, value in values.items()}


def test_z_score_against_same_month_in_earlier_years() -> None:
    series = march_series({2016: 0.5, 2017: 0.6, 2018: 0.7, 2019: 0.4})
    result = assess_month(series, Month(2019, 3))
    assert result.status is Status.OK
    assert result.baseline_years == 3
    assert result.baseline_mean == pytest.approx(0.6)
    assert result.z == pytest.approx(-2.0)
    assert result.band == "well below normal"


def test_later_years_never_leak_into_the_baseline() -> None:
    early = march_series({2016: 0.5, 2017: 0.6, 2018: 0.7, 2019: 0.65})
    with_future = {**early, Month(2020, 3): 0.1, Month(2021, 3): 0.1}
    assert assess_month(early, Month(2019, 3)) == assess_month(
        with_future, Month(2019, 3)
    )


def test_other_calendar_months_are_ignored() -> None:
    series = march_series({2016: 0.5, 2017: 0.6, 2018: 0.7, 2019: 0.6})
    series[Month(2018, 7)] = 0.99
    assert assess_month(series, Month(2019, 3)).z == pytest.approx(0.0)


def test_insufficient_history_is_explicit() -> None:
    result = assess_month(
        march_series({2016: 0.5, 2017: 0.6, 2018: 0.6}), Month(2018, 3)
    )
    assert result.status is Status.INSUFFICIENT_HISTORY
    assert result.z is None


def test_missing_value_is_no_data_not_zero() -> None:
    result = assess_month(
        march_series({2016: 0.5, 2017: 0.6, 2018: 0.7, 2019: None}), Month(2019, 3)
    )
    assert result.status is Status.NO_DATA
    assert result.z is None


def test_flat_baseline_does_not_divide_by_zero() -> None:
    result = assess_month(
        march_series({2016: 0.5, 2017: 0.5, 2018: 0.5, 2019: 0.9}), Month(2019, 3)
    )
    assert result.status is Status.FLAT_BASELINE
    assert result.z is None


def test_extreme_values_are_clamped() -> None:
    result = assess_month(
        march_series({2016: 0.50, 2017: 0.51, 2018: 0.49, 2019: 0.0}), Month(2019, 3)
    )
    assert result.z == -4.0


def test_twelve_month_view_is_chronological_and_complete() -> None:
    series = {Month(2016, 1).shift(i): 0.5 for i in range(60)}
    view = assess_trailing(series, Month(2020, 2), 12)
    assert [a.month for a in view] == [Month(2019, 3).shift(i) for i in range(12)]

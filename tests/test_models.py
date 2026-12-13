from datetime import date

import pytest

from trip_finder.models import Passengers, SearchError, SearchQuery, normalize_iata, parse_date


def test_iata_is_normalized():
    assert normalize_iata(" gru ") == "GRU"


@pytest.mark.parametrize("code", ["GR", "GRUU", "G1U", ""])
def test_invalid_iata(code):
    with pytest.raises(SearchError):
        normalize_iata(code)


def test_query_rejects_same_origin_and_destination():
    with pytest.raises(SearchError):
        SearchQuery("GRU", "gru", date(2027, 1, 1))


def test_query_rejects_return_before_departure():
    with pytest.raises(SearchError):
        SearchQuery("GRU", "LIS", date(2027, 1, 10), date(2027, 1, 5))


@pytest.mark.parametrize(
    "kwargs", [{"adults": 0}, {"children": -1}, {"adults": 1, "infants": 2}, {"adults": 10}]
)
def test_invalid_passengers(kwargs):
    with pytest.raises(SearchError):
        Passengers(**kwargs)


def test_parse_date_formats():
    assert parse_date("2027-03-10") == date(2027, 3, 10)
    assert parse_date("10/03/2027") == date(2027, 3, 10)
    with pytest.raises(SearchError):
        parse_date("03-10-2027")

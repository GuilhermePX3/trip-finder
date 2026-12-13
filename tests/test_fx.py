import pytest

from trip_finder.fx import CurrencyConverter, parse_rates
from trip_finder.models import SearchError


def test_parse_rates_overrides_defaults():
    rates = parse_rates("usd=5.00, EUR=6")
    assert rates["USD"] == 5.0
    assert rates["EUR"] == 6.0
    assert rates["BRL"] == 1.0


@pytest.mark.parametrize("raw", ["USD", "USD=abc", "USD=0"])
def test_parse_rates_rejects_bad_values(raw):
    with pytest.raises(SearchError):
        parse_rates(raw)


def test_convert_between_currencies():
    conv = CurrencyConverter({"BRL": 1.0, "USD": 5.0, "EUR": 6.0})
    assert conv.convert(100, "USD", "BRL") == 500
    assert conv.convert(600, "BRL", "EUR") == 100
    assert conv.convert(10, "EUR", "USD") == pytest.approx(12)


def test_unknown_currency():
    with pytest.raises(SearchError, match="XYZ"):
        CurrencyConverter().convert(1, "XYZ", "BRL")

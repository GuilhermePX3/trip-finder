import pytest

from trip_finder.fx import CurrencyConverter
from trip_finder.miles import MilheiroTable, evaluate, parse_milheiro
from trip_finder.models import SearchError


def test_parse_milheiro():
    table = parse_milheiro("smiles=18, tap=45.5")
    assert table["smiles"] == 18
    assert table["tap"] == 45.5
    assert table["latam"] == 25.5  # Padrão mantido.
    with pytest.raises(SearchError):
        parse_milheiro("smiles")
    with pytest.raises(SearchError):
        parse_milheiro("smiles=0")


def test_evaluate_miles_win():
    v = evaluate(program="smiles", miles=20000, taxes=40, taxes_currency="BRL", cash_price=1000)
    assert v.milheiro_brl == 16
    assert v.effective_cost_brl == pytest.approx(20 * 16 + 40)
    assert v.savings_brl == pytest.approx(1000 - 360)
    assert v.value_per_milheiro_brl == pytest.approx((1000 - 40) / 20)
    assert v.ratio == pytest.approx(48 / 16)
    assert v.verdict == "milhas compensam"


def test_evaluate_cash_win():
    v = evaluate(program="latam", miles=60000, taxes=50, taxes_currency="BRL", cash_price=900)
    assert v.verdict == "dinheiro compensa"
    assert v.ratio < 1


def test_override_and_unknown_program():
    v = evaluate(program="aeroplan", miles=30000, taxes=None, taxes_currency=None, cash_price=3000)
    assert v.milheiro_brl is None
    assert v.effective_cost_brl is None
    assert v.value_per_milheiro_brl == pytest.approx(100)
    assert "TRIP_FINDER_MILHEIRO" in v.verdict
    assert v.taxes_known is False
    v = evaluate(
        program="aeroplan",
        miles=30000,
        taxes=None,
        taxes_currency=None,
        cash_price=3000,
        milheiro_brl=70,
    )
    assert v.ratio == pytest.approx(100 / 70)


def test_foreign_taxes_are_converted():
    fx = CurrencyConverter({"BRL": 1.0, "USD": 5.0})
    v = evaluate(
        program="smiles",
        miles=10000,
        taxes=100,
        taxes_currency="USD",
        cash_price=2000,
        converter=fx,
        milheiro=MilheiroTable({"smiles": 20}),
    )
    assert v.taxes_brl == 500
    assert v.effective_cost_brl == 700


def test_no_cash_price():
    v = evaluate(program="smiles", miles=10000, taxes=0, taxes_currency="BRL", cash_price=None)
    assert v.verdict == "sem preço em dinheiro para comparar"
    assert v.to_dict()["ratio"] is None


def test_invalid_inputs():
    with pytest.raises(SearchError):
        evaluate(program="smiles", miles=0, taxes=0, taxes_currency="BRL", cash_price=100)
    with pytest.raises(SearchError):
        evaluate(program="smiles", miles=100, taxes=-1, taxes_currency="BRL", cash_price=100)
    with pytest.raises(SearchError):
        evaluate(program="smiles", miles=100, taxes=0, taxes_currency="BRL", cash_price=0)

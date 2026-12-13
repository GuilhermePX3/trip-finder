import json

from trip_finder.cli import format_money, main


def test_format_money():
    assert format_money(1234.5, "BRL") == "R$ 1.234,50"
    assert format_money(None, "BRL") == "-"
    assert format_money(10, "USD") == "USD 10.00"


def test_search_json(capsys):
    code = main(
        [
            "search",
            "gru",
            "lis",
            "--depart",
            "2027-03-10",
            "--return",
            "24/03/2027",
            "--limit",
            "3",
            "--json",
        ]
    )
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["provider"] == "mock"
    assert len(data["offers"]) == 3
    prices = [o["price"] for o in data["offers"]]
    assert prices == sorted(prices)


def test_search_table(capsys):
    assert main(["search", "GRU", "REC", "--depart", "2027-03-10"]) == 0
    out = capsys.readouterr().out
    assert "R$" in out
    assert "simulados" in out


def test_second_call_uses_cache(capsys):
    args = ["search", "GRU", "REC", "--depart", "2027-03-10", "--json"]
    main(args)
    capsys.readouterr()
    main(args)
    assert json.loads(capsys.readouterr().out)["from_cache"] is True


def test_dates_and_compare_json(capsys):
    assert (
        main(
            [
                "dates",
                "GRU",
                "REC",
                "--from",
                "2027-03-01",
                "--to",
                "2027-03-05",
                "--trip-days",
                "3",
                "--json",
            ]
        )
        == 0
    )
    dates = json.loads(capsys.readouterr().out)["dates"]
    assert len(dates) == 5
    assert main(["compare", "GRU", "LIS,EZE", "--from", "2027-03-01", "--json"]) == 0
    dests = json.loads(capsys.readouterr().out)["destinations"]
    assert {d["destination"] for d in dests} == {"LIS", "EZE"}


def test_tables_for_dates_and_compare(capsys):
    assert main(["dates", "GRU", "REC", "--from", "2027-03-01", "--to", "2027-03-03"]) == 0
    assert main(["compare", "GRU", "LIS,EZE", "--from", "2027-03-01", "--trip-days", "7"]) == 0
    out = capsys.readouterr().out
    assert "Datas mais baratas" in out
    assert "Comparação de destinos" in out


def test_error_exit_code(capsys):
    assert main(["search", "GRU", "GRU", "--depart", "2027-03-10"]) == 2
    assert "diferentes" in capsys.readouterr().err


def test_duffel_without_token(capsys):
    assert main(["search", "GRU", "LIS", "--depart", "2027-03-10", "--provider", "duffel"]) == 2
    assert "DUFFEL_ACCESS_TOKEN" in capsys.readouterr().err


def test_cache_clear(capsys):
    main(["search", "GRU", "REC", "--depart", "2027-03-10", "--json"])
    capsys.readouterr()
    assert main(["cache", "clear"]) == 0
    assert "1 registro" in capsys.readouterr().out


def test_cache_clear_works_without_provider_token(monkeypatch, capsys):
    monkeypatch.setenv("TRIP_FINDER_PROVIDER", "duffel")
    assert main(["cache", "purge"]) == 0
    assert "0 registro" in capsys.readouterr().out


def test_providers_lists_both_kinds(capsys):
    assert main(["providers"]) == 0
    out = capsys.readouterr().out
    assert "serpapi" in out
    assert "seats_aero" in out


def test_miles_value_json(capsys):
    args = ["miles-value", "--miles", "30000", "--taxes", "45", "--cash", "1100"]
    assert main([*args, "--program", "azul", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["effective_cost_brl"] == 525
    assert data["verdict"] == "milhas compensam"


def test_miles_value_table_and_error(capsys):
    assert main(["miles-value", "--miles", "30000", "--cash", "1100"]) == 0
    assert "milhas compensam" in capsys.readouterr().out
    assert main(["miles-value", "--miles", "0", "--cash", "1100"]) == 2


def test_awards_json(capsys):
    args = ["awards", "GRU", "REC", "--from", "2027-03-01", "--to", "2027-03-10", "--json"]
    assert main(args) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["award_provider"] == "mock"
    assert data["awards"]
    assert "valuation" in data["awards"][0]


def test_awards_table(capsys):
    assert main(["awards", "GRU", "REC", "--from", "2027-03-01", "--to", "2027-03-10"]) == 0
    assert "R$/milheiro" in capsys.readouterr().out


def test_deals_json_and_table(capsys):
    args = ["deals", "GRU", "REC,SSA", "--from", "2027-03-01", "--to", "2027-03-10", "--miles"]
    assert main([*args, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {s["destination"] for s in data["cash"]} == {"REC", "SSA"}
    assert len(data["miles"]) == 2
    assert main(args) == 0
    assert capsys.readouterr().out


def test_awards_with_seats_aero_without_key(capsys):
    args = ["awards", "GRU", "REC", "--from", "2027-03-01", "--award-provider", "seats_aero"]
    assert main(args) == 2
    assert "SEATS_AERO_API_KEY" in capsys.readouterr().err

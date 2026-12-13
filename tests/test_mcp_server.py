"""Testes do servidor MCP pelo cliente do SDK, no mesmo processo."""

import anyio
import pytest
from mcp import Client

from trip_finder import mcp_server


@pytest.fixture(autouse=True)
def _mcp_service(service):
    mcp_server.set_service(service)
    yield
    mcp_server.set_service(None)


def _run(coro_fn):
    async def runner():
        async with Client(mcp_server.mcp) as client:
            return await coro_fn(client)

    return anyio.run(runner)


@pytest.fixture(autouse=True)
def _mcp_finder(service):
    from trip_finder.awards.mock import MockAwardProvider
    from trip_finder.deals import DealFinder

    from .conftest import TODAY

    mcp_server.set_finder(DealFinder(service, MockAwardProvider(today=TODAY)))
    yield
    mcp_server.set_finder(None)


def _call(name, args):
    return _run(lambda client: client.call_tool(name, args))


def test_tools_are_listed():
    result = _run(lambda client: client.list_tools())
    tools = {t.name: t for t in result.tools}
    assert set(tools) == {
        "search_flights",
        "cheapest_dates",
        "compare_destinations",
        "find_deals",
        "search_awards",
        "miles_value",
    }
    for tool in tools.values():
        assert tool.annotations.read_only_hint is True
    assert "origin" in tools["search_flights"].input_schema["properties"]


def test_search_flights_tool():
    result = _call(
        "search_flights",
        {"origin": "GRU", "destination": "LIS", "departure_date": "2027-03-10", "limit": 2},
    )
    assert not result.is_error
    data = result.structured_content
    assert data["provider"] == "mock"
    assert len(data["offers"]) == 2


def test_cheapest_dates_tool():
    result = _call(
        "cheapest_dates",
        {
            "origin": "GRU",
            "destination": "REC",
            "depart_from": "2027-03-01",
            "depart_to": "2027-03-07",
            "trip_days": 5,
            "limit": 3,
        },
    )
    data = result.structured_content
    assert data["dates_checked"] == 7
    assert len(data["dates"]) == 3


def test_compare_destinations_tool():
    result = _call(
        "compare_destinations",
        {"origin": "GRU", "destinations": ["LIS", "EZE"], "depart_from": "2027-03-01"},
    )
    data = result.structured_content
    assert [d["destination"] for d in data["destinations"]] == ["EZE", "LIS"]


def test_invalid_input_reaches_the_model_with_its_message():
    result = _call(
        "search_flights", {"origin": "GRU", "destination": "GRU", "departure_date": "2027-03-10"}
    )
    assert result.is_error
    assert "diferentes" in result.content[0].text


def test_find_deals_tool():
    result = _call(
        "find_deals",
        {
            "origin": "GRU",
            "destinations": ["REC", "SSA"],
            "depart_from": "2027-03-01",
            "depart_to": "2027-03-10",
            "include_miles": True,
        },
    )
    assert not result.is_error
    data = result.structured_content
    assert data["award_provider"] == "mock"
    assert len(data["cash"]) == 2
    assert len(data["miles"]) == 2


def test_search_awards_tool():
    result = _call(
        "search_awards",
        {"origin": "GRU", "destination": "REC", "depart_from": "2027-03-01", "limit": 2},
    )
    assert not result.is_error
    assert len(result.structured_content["awards"]) <= 2


def test_miles_value_tool():
    result = _call(
        "miles_value", {"miles": 30000, "cash_price": 1100, "taxes": 45, "program": "azul"}
    )
    assert result.structured_content["effective_cost_brl"] == 525


def test_miles_value_error_message():
    result = _call("miles_value", {"miles": 0, "cash_price": 1100})
    assert result.is_error

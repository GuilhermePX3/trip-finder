"""Teste de ponta a ponta: inicia o servidor por stdio, como o Claude Code faz."""

import os
import sys

import anyio
from mcp import Client, StdioServerParameters


def test_stdio_server_answers(tmp_path):
    env = {**os.environ, "TRIP_FINDER_CACHE_TTL": "0", "TRIP_FINDER_PROVIDER": "mock"}
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "trip_finder.mcp_server"], env=env, cwd=str(tmp_path)
    )

    async def run():
        async with Client(params) as client:
            tools = await client.list_tools()
            result = await client.call_tool(
                "search_flights",
                {"origin": "GRU", "destination": "LIS", "departure_date": "2027-03-10"},
            )
            return tools, result

    tools, result = anyio.run(run)
    assert len(tools.tools) == 3
    assert not result.is_error
    assert result.structured_content["offers"]

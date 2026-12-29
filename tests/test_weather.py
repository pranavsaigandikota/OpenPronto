"""The forecast that a web search about the weather gives, with a made-up weather service."""
import asyncio

import httpx
import pytest

from openpronto.tools import pc_tools, weather

TOWNS = {"austin": [{"name": "Austin", "admin1": "Minnesota", "country": "United States", "country_code": "US", "latitude": 1, "longitude": 1},
                    {"name": "Austin", "admin1": "Texas", "country": "United States", "country_code": "US", "latitude": 30, "longitude": -97}],
         "new york": [{"name": "New York", "admin1": "New York", "country": "United States", "country_code": "US", "latitude": 40, "longitude": -74}],
         "zurich": [{"name": "Z\u00fcrich", "admin1": "Zurich", "country": "Switzerland", "country_code": "CH", "latitude": 47, "longitude": 8}]}
ANSWER = {"current": {"temperature_2m": 56.8, "apparent_temperature": 49.6, "weather_code": 3, "wind_speed_10m": 4.6},
          "daily": {"time": ["2026-12-29", "2026-12-30", "2026-12-31"], "weather_code": [3, 61, 0], "temperature_2m_max": [58, 66, 72], "temperature_2m_min": [34, 41, 46],
                    "precipitation_probability_max": [1, 70, None]}}


def ask(query, asked=None):
    def server(request):
        if asked is not None:
            asked.append(request)
        name = request.url.params.get("name")
        return httpx.Response(200, json={"results": TOWNS.get(name.lower(), [])} if name else ANSWER)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(server)) as c:
            return await weather.forecast(c, query)
    return asyncio.run(go())


@pytest.mark.parametrize("query, place", [("weather Austin Texas today", "Austin Texas"), ("What's the weather in New York tomorrow?", "New York"), ("weather forecast Austin, TX 2026-12-29", "Austin, TX"),
                                          ("will it rain in Z\u00fcrich this weekend", "Z\u00fcrich"), ("weather today", ""), ("average weather in Rome in June", ""), ("sales forecast Austin", ""),
                                          ("Austin Texas news", "")])
def test_the_place_in_a_search(query, place):
    assert weather.place_in(query) == place


@pytest.mark.parametrize("query, where", [("weather Austin Texas", "Austin, Texas"), ("weather Austin, TX", "Austin, Texas"), ("weather Austin TX", "Austin, Texas"), ("weather New York, NY", "New York, United States"), ("weather New York", "New York, United States"), ("weather Zurich", "Z\u00fcrich, Zurich")])
def test_the_town_is_found(query, where):
    assert where in ask(query)


def test_the_forecast_reads_like_one():
    asked = []
    out = ask("weather in Austin Texas today", asked)
    assert "Now: 57\u00b0F (feels like 50\u00b0F), cloudy, wind 5 mph." in out and "Tomorrow (2026-12-30): 41 to 66\u00b0F, light rain, 70% chance" in out
    assert "Thursday (2026-12-31): 46 to 72\u00b0F, clear." in out and asked[-1].url.params["temperature_unit"] == "fahrenheit"
    assert "\u00b0C" in ask("weather Zurich") and not ask("weather Nowhereville") and not ask("weather Austin, Ohio") and not ask("weather app reviews")


def test_a_search_still_works_when_the_weather_service_is_down(monkeypatch):
    async def down(_c, _q):
        raise httpx.ConnectError("down")

    async def search(_c, _q):
        return ["https://weather.example"], "- A page"

    async def nothing(_c, _q):
        return [], ""
    monkeypatch.setattr(weather, "forecast", down)
    monkeypatch.setattr(pc_tools.howto, "_search", search)
    monkeypatch.setattr(pc_tools.howto, "wikipedia", nothing)
    monkeypatch.setattr(pc_tools, "_network_allowed", lambda: True)
    assert "weather.example" in pc_tools.web_search("weather Austin")

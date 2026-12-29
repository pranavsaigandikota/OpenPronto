"""The weather forecast for a web search that asks about it. A search engine only returns links to weather pages, not the weather.

Open-Meteo answers without an account. It gets the name of the place and nothing else.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date

import httpx

GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
SOURCE = "https://open-meteo.com/"

_ASKS = re.compile(r"\bweather\b|\b(?:rain|snow|sunny|umbrella)\b.*\b(?:today|tonight|tomorrow|weekend|week)\b", re.I)
_OTHER = re.compile(r"\b(?:climate|average|history|historical|record|january|february|march|april|may|june|july|august|september|october|november|december|(?:19|20)\d\d(?!-\d))\b", re.I)
_FILLER = re.compile(
    r"\b(?:what(?:'s| is)?|how(?:'s| is)?|will|it|is|be|the|a|an|local|current|live|my|me|give|show|get|check|weather|forecasts?|temperatures?|conditions?|report|rain|snow|sunny|umbrella|"
    r"today(?:'s)?|tonight|tomorrow(?:'s)?|now|right|this|next|weekend|week|hourly|daily|\d+[- ]days?|for|in|at|of|on|near|and|or|need|do|i|like|morning|afternoon|evening|"
    r"mon|tues|wednes|thurs|fri|satur|sun)(?:day)?\b|\b20\d\d-\d\d-\d\d\b|[?!.\"]", re.I)
_FAHRENHEIT = {"US", "LR", "BS", "BZ", "KY", "PW"}
_CODES = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "fog", 48: "freezing fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
          56: "freezing drizzle", 57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow",
          75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers", 82: "heavy showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms",
          96: "thunderstorms with hail", 99: "thunderstorms with hail"}
# Short forms that the service writes in full.
_SHORT = {"uk": "gb", "usa": "us", "uae": "ae"} | dict(p.split(":") for p in (
    "al:alabama ak:alaska az:arizona ar:arkansas ca:california co:colorado ct:connecticut de:delaware fl:florida ga:georgia hi:hawaii id:idaho il:illinois in:indiana ia:iowa ks:kansas "
    "ky:kentucky la:louisiana me:maine md:maryland ma:massachusetts mi:michigan mn:minnesota ms:mississippi mo:missouri mt:montana ne:nebraska nv:nevada oh:ohio ok:oklahoma or:oregon "
    "pa:pennsylvania tn:tennessee tx:texas ut:utah vt:vermont va:virginia wa:washington wi:wisconsin wy:wyoming on:ontario qc:quebec bc:british_columbia ab:alberta "
    "nh:new_hampshire nj:new_jersey nm:new_mexico ny:new_york nc:north_carolina nd:north_dakota ri:rhode_island sc:south_carolina sd:south_dakota wv:west_virginia").replace("_", "\u00a0").split(" "))


def place_in(query: str) -> str:
    """The place a search about the weather names, or "" when it is about something else or names none."""
    query = (query or "").replace("\u2019", "'")
    if not _ASKS.search(query) or _OTHER.search(query):
        return ""
    return re.sub(r"\s*,[\s,]*", ", ", re.sub(r"\s+", " ", _FILLER.sub(" ", query))).strip(" ,-")[:80]


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)).casefold()


async def _find(client: httpx.AsyncClient, place: str) -> dict | None:
    """The town. "Austin Texas" is not a name the service knows, so words at the end are tried as the state or country.

    None when no town fits all of it: the weather of another town with the same name would be worse than no answer.
    """
    words = place.replace(",", " , ").split()
    for end in range(len(words), 0, -1):
        name, rest = " ".join(w for w in words[:end] if w != ","), " ".join(_SHORT.get(_fold(w), _fold(w)) for w in words[end:] if w != ",").split()
        if not name or words[end - 1] == ",":
            continue
        r = await client.get(GEOCODE, params={"name": name, "count": 10, "language": "en"})
        r.raise_for_status()
        towns = [t for t in r.json().get("results") or [] if _fold(t.get("name", "")) == _fold(name)]
        for t in towns:
            where = _fold(" ".join(str(t.get(k) or "") for k in ("admin1", "admin2", "country", "country_code")))
            if all(w in where.split() or len(w) > 3 and w in where for w in rest):
                return t
    return None


async def forecast(client: httpx.AsyncClient, query: str) -> str:
    """Now and the next three days for the place named in ``query``, as text for the model. "" when there is nothing to say."""
    place = place_in(query)
    town = await _find(client, place) if place else None
    if not town:
        return ""
    us = town.get("country_code") in _FAHRENHEIT
    r = await client.get(FORECAST, params={
        "latitude": town["latitude"], "longitude": town["longitude"], "timezone": "auto", "forecast_days": 4,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        **({"temperature_unit": "fahrenheit", "wind_speed_unit": "mph"} if us else {})})
    r.raise_for_status()
    got = r.json()
    now, days, deg, wind = got["current"], got["daily"], "\u00b0F" if us else "\u00b0C", "mph" if us else "km/h"
    where = ", ".join(dict.fromkeys(x for x in (town.get("name"), town.get("admin1"), town.get("country")) if x))
    lines = [f"Weather in {where}, from Open-Meteo:",
             f"Now: {round(now['temperature_2m'])}{deg} (feels like {round(now['apparent_temperature'])}{deg}), {_CODES.get(now['weather_code'], 'mixed')}, wind {round(now['wind_speed_10m'])} {wind}."]
    for i, day in enumerate(days["time"]):
        name = "Today" if i == 0 else "Tomorrow" if i == 1 else date.fromisoformat(day).strftime("%A")
        rain = days["precipitation_probability_max"][i]
        lines.append(f"{name} ({day}): {round(days['temperature_2m_min'][i])} to {round(days['temperature_2m_max'][i])}{deg}, {_CODES.get(days['weather_code'][i], 'mixed')}"
                     + (f", {round(rain)}% chance of rain or snow." if rain is not None else "."))
    return "\n".join(lines)

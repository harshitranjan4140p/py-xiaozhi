"""Real current weather and forecast data from Open-Meteo."""

from __future__ import annotations

import json
from typing import Any

import aiohttp

from src.logging import get_logger

logger = get_logger()

_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

_WEATHER_CODES = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "depositing rime fog",
    51: "light drizzle",
    53: "moderate drizzle",
    55: "dense drizzle",
    56: "light freezing drizzle",
    57: "dense freezing drizzle",
    61: "slight rain",
    63: "moderate rain",
    65: "heavy rain",
    66: "light freezing rain",
    67: "heavy freezing rain",
    71: "slight snow",
    73: "moderate snow",
    75: "heavy snow",
    77: "snow grains",
    80: "slight rain showers",
    81: "moderate rain showers",
    82: "violent rain showers",
    85: "slight snow showers",
    86: "heavy snow showers",
    95: "thunderstorm",
    96: "thunderstorm with slight hail",
    99: "thunderstorm with heavy hail",
}


async def _get_json(url: str, params: dict[str, Any]) -> dict[str, Any]:
    timeout = aiohttp.ClientTimeout(total=12, connect=5, sock_read=7)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, params=params) as response:
            response.raise_for_status()
            return await response.json()


async def _resolve_city(city: str) -> dict[str, Any]:
    payload = await _get_json(
        _GEOCODING_URL,
        {"name": city, "count": 1, "language": "en", "format": "json"},
    )
    results = payload.get("results") or []
    if not results:
        raise ValueError(f"Could not find a location named {city!r}")
    return results[0]


def _location_name(location: dict[str, Any]) -> str:
    pieces = [
        location.get("name"),
        location.get("admin1"),
        location.get("country"),
    ]
    return ", ".join(dict.fromkeys(piece for piece in pieces if piece))


async def get_weather_payload(args: dict[str, Any]) -> str:
    city = (args.get("city") or "New Delhi").strip()
    location = await _resolve_city(city)
    payload = await _get_json(
        _FORECAST_URL,
        {
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "current": (
                "temperature_2m,apparent_temperature,relative_humidity_2m,"
                "precipitation,weather_code,wind_speed_10m,wind_direction_10m"
            ),
            "timezone": "auto",
        },
    )
    current = payload.get("current") or {}
    result = {
        "location": _location_name(location),
        "observed_at": current.get("time"),
        "timezone": payload.get("timezone"),
        "condition": _WEATHER_CODES.get(current.get("weather_code"), "unknown"),
        "temperature_c": current.get("temperature_2m"),
        "feels_like_c": current.get("apparent_temperature"),
        "humidity_percent": current.get("relative_humidity_2m"),
        "precipitation_mm": current.get("precipitation"),
        "wind_speed_kmh": current.get("wind_speed_10m"),
        "wind_direction_degrees": current.get("wind_direction_10m"),
        "source": "Open-Meteo",
    }
    logger.info("Current weather fetched for %s", result["location"])
    return json.dumps(result, ensure_ascii=False)


async def get_forecast_payload(args: dict[str, Any]) -> str:
    city = (args.get("city") or "New Delhi").strip()
    days = int(args.get("days", 3))
    location = await _resolve_city(city)
    payload = await _get_json(
        _FORECAST_URL,
        {
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "daily": (
                "weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max,sunrise,sunset"
            ),
            "forecast_days": days,
            "timezone": "auto",
        },
    )
    daily = payload.get("daily") or {}
    dates = daily.get("time") or []
    forecast = []
    for index, date in enumerate(dates[:days]):
        code = _at(daily, "weather_code", index)
        forecast.append(
            {
                "date": date,
                "condition": _WEATHER_CODES.get(code, "unknown"),
                "high_c": _at(daily, "temperature_2m_max", index),
                "low_c": _at(daily, "temperature_2m_min", index),
                "precipitation_probability_percent": _at(
                    daily, "precipitation_probability_max", index
                ),
                "sunrise": _at(daily, "sunrise", index),
                "sunset": _at(daily, "sunset", index),
            }
        )
    result = {
        "location": _location_name(location),
        "timezone": payload.get("timezone"),
        "forecast": forecast,
        "source": "Open-Meteo",
    }
    logger.info("%d-day forecast fetched for %s", days, result["location"])
    return json.dumps(result, ensure_ascii=False)


def _at(data: dict[str, Any], key: str, index: int) -> Any:
    values = data.get(key) or []
    return values[index] if index < len(values) else None

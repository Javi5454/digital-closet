import json
import logging
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import urlopen

from django.core.cache import cache

logger = logging.getLogger(__name__)
API_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_SECONDS = 60 * 60  # Cache for 1 hour


def get_weather(latitude, longitude):
    """Return today's forecast, or None if the service does not answer."""
    # One decimal is about 11 km: enough for the weather, and it does not reveal a home
    params = {
        "latitude": round(latitude, 1),
        "longitude": round(longitude, 1),
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "auto",
        "forecast_days": 1,
    }
    query = urlencode(params)
    weather = cache.get(query)

    if weather is None:
        try:
            with urlopen(f"{API_URL}?{query}", timeout=5) as response:
                daily = json.load(response)["daily"]
                weather = {
                    "temp_max": daily["temperature_2m_max"][0],
                    "temp_min": daily["temperature_2m_min"][0],
                    "rain_chance": daily["precipitation_probability_max"][0],
                }
        except (OSError, HTTPException, ValueError, KeyError, IndexError) as e:
            logger.warning("The weather service failed: %s", type(e).__name__)
            return None

        logger.info("The weather service answered")
        cache.set(query, weather, CACHE_SECONDS)
    return weather

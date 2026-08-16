"""Public APIs Tool Service providing free zero-auth live data lookups."""

from __future__ import annotations

import json
from typing import Any
import requests

from src.logging import get_logger

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class PublicApiService:
    """Provides free public API queries without requiring API keys."""

    def get_crypto_price_payload(self, args: dict[str, Any]) -> str:
        """Fetch live cryptocurrency pricing."""
        symbol = (args.get("symbol") or "bitcoin").strip().lower()
        # Common symbol mapping to CoinGecko IDs
        mapping = {
            "btc": "bitcoin",
            "eth": "ethereum",
            "sol": "solana",
            "doge": "dogecoin",
            "xrp": "ripple",
            "ada": "cardano",
            "bnb": "binancecoin",
        }
        coin_id = mapping.get(symbol, symbol)

        try:
            url = f"https://api.coingecko.com/api/v3/simple/price?ids={coin_id}&vs_currencies=usd,inr,eur&include_24hr_change=true"
            resp = requests.get(url, timeout=6.0, headers={"User-Agent": "RenAI/1.0"})
            if resp.status_code == 200:
                data = resp.json()
                if coin_id in data:
                    res = data[coin_id]
                    return _json({
                        "status": "success",
                        "crypto": coin_id.upper(),
                        "price_usd": res.get("usd"),
                        "price_inr": res.get("inr"),
                        "price_eur": res.get("eur"),
                        "change_24h_percent": round(res.get("usd_24h_change", 0.0), 2),
                    })
        except Exception as e:
            logger.debug("CoinGecko API failed, trying fallback: %s", e)

        # Fallback to CoinCap
        try:
            url = f"https://api.coincap.io/v2/assets/{coin_id}"
            resp = requests.get(url, timeout=6.0, headers={"User-Agent": "RenAI/1.0"})
            if resp.status_code == 200:
                d = resp.json().get("data", {})
                return _json({
                    "status": "success",
                    "crypto": d.get("symbol", coin_id).upper(),
                    "name": d.get("name"),
                    "price_usd": round(float(d.get("priceUsd", 0)), 2),
                    "change_24h_percent": round(float(d.get("changePercent24Hr", 0)), 2),
                })
        except Exception as ex:
            logger.warning("Crypto price query failed: %s", ex)

        return _json({
            "status": "error",
            "message": f"Could not retrieve live price for '{symbol}'. Check connection or coin name.",
        })

    def convert_currency_payload(self, args: dict[str, Any]) -> str:
        """Convert currency using real-time open exchange rates."""
        try:
            amount = float(args.get("amount", 1.0))
        except (ValueError, TypeError):
            amount = 1.0
        from_curr = (args.get("from_currency") or "USD").strip().upper()
        to_curr = (args.get("to_currency") or "INR").strip().upper()

        try:
            url = f"https://open.er-api.com/v6/latest/{from_curr}"
            resp = requests.get(url, timeout=6.0, headers={"User-Agent": "RenAI/1.0"})
            if resp.status_code == 200:
                data = resp.json()
                rates = data.get("rates", {})
                if to_curr in rates:
                    rate = rates[to_curr]
                    converted = round(amount * rate, 2)
                    return _json({
                        "status": "success",
                        "from": from_curr,
                        "to": to_curr,
                        "amount": amount,
                        "exchange_rate": rate,
                        "converted_amount": converted,
                        "updated_utc": data.get("time_last_update_utc"),
                    })
        except Exception as e:
            logger.warning("Currency conversion failed: %s", e)

        return _json({
            "status": "error",
            "message": f"Failed to convert {amount} {from_curr} to {to_curr}.",
        })

    def get_word_definition_payload(self, args: dict[str, Any]) -> str:
        """Fetch word definition, pronunciation, and examples from Free Dictionary API."""
        word = (args.get("word") or "").strip().lower()
        if not word:
            return _json({"status": "error", "message": "Word parameter is required."})

        try:
            url = f"https://api.dictionaryapi.dev/api/v2/entries/en/{word}"
            resp = requests.get(url, timeout=6.0, headers={"User-Agent": "RenAI/1.0"})
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list) and data:
                    entry = data[0]
                    phonetic = entry.get("phonetic", "")
                    meanings = []
                    for m in entry.get("meanings", [])[:3]:
                        part_of_speech = m.get("partOfSpeech", "")
                        defs = [d.get("definition") for d in m.get("definitions", [])[:2]]
                        synonyms = m.get("synonyms", [])[:5]
                        meanings.append({
                            "partOfSpeech": part_of_speech,
                            "definitions": defs,
                            "synonyms": synonyms,
                        })
                    return _json({
                        "status": "success",
                        "word": word,
                        "phonetic": phonetic,
                        "meanings": meanings,
                    })
        except Exception as e:
            logger.warning("Dictionary API failed: %s", e)

        return _json({
            "status": "error",
            "message": f"Definition not found for '{word}'.",
        })

    def get_tech_news_payload(self, args: dict[str, Any]) -> str:
        """Fetch top trending headlines from HackerNews."""
        limit = max(1, min(int(args.get("limit", 5)), 10))
        try:
            top_ids_url = "https://hacker-news.firebaseio.com/v0/topstories.json"
            resp = requests.get(top_ids_url, timeout=6.0, headers={"User-Agent": "RenAI/1.0"})
            if resp.status_code == 200:
                story_ids = resp.json()[:limit]
                stories = []
                for sid in story_ids:
                    item_url = f"https://hacker-news.firebaseio.com/v0/item/{sid}.json"
                    item_resp = requests.get(item_url, timeout=3.0)
                    if item_resp.status_code == 200:
                        s = item_resp.json()
                        stories.append({
                            "title": s.get("title"),
                            "url": s.get("url", f"https://news.ycombinator.com/item?id={sid}"),
                            "score": s.get("score"),
                            "by": s.get("by"),
                        })
                return _json({
                    "status": "success",
                    "source": "HackerNews Top Stories",
                    "count": len(stories),
                    "stories": stories,
                })
        except Exception as e:
            logger.warning("HackerNews API failed: %s", e)

        return _json({
            "status": "error",
            "message": "Failed to fetch tech headlines.",
        })

    def get_network_info_payload(self, _args: dict[str, Any] | None = None) -> str:
        """Fetch public IP, ISP, and network geolocation diagnostic."""
        try:
            url = "http://ip-api.com/json"
            resp = requests.get(url, timeout=5.0, headers={"User-Agent": "RenAI/1.0"})
            if resp.status_code == 200:
                data = resp.json()
                return _json({
                    "status": "success",
                    "public_ip": data.get("query"),
                    "city": data.get("city"),
                    "region": data.get("regionName"),
                    "country": data.get("country"),
                    "isp": data.get("isp"),
                    "timezone": data.get("timezone"),
                })
        except Exception as e:
            logger.warning("Network info API failed: %s", e)

        return _json({
            "status": "error",
            "message": "Failed to retrieve public network information.",
        })

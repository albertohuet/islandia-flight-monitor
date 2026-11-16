"""Fonte reserva: SerpApi (engine google_flights). Uma conta grátis."""
from __future__ import annotations

import requests

from .models import Combo, Offer

TRAVEL_CLASS = {"economy": 1, "premium-economy": 2, "business": 3, "first": 4}


def _offers_from_json(data: dict) -> list[Offer]:
    out = []
    for group in ("best_flights", "other_flights"):
        for it in data.get(group) or []:
            price = it.get("price")
            legs = it.get("flights") or []
            if price is None or not legs:
                continue
            airlines = []
            for leg in legs:
                a = leg.get("airline")
                if a and a not in airlines:
                    airlines.append(a)
            out.append(
                Offer(
                    preco_total=int(price),
                    companhias=airlines,
                    escalas_ida=max(len(legs) - 1, 0),
                    duracao_ida_min=it.get("total_duration"),
                )
            )
    return out


def search(c: Combo, api_key: str, classe: str = "economy", timeout: int = 60) -> list[Offer]:
    params = {
        "engine": "google_flights",
        "type": 1,
        "departure_id": c.origem,
        "arrival_id": c.destino,
        "outbound_date": c.ida.isoformat(),
        "return_date": c.volta.isoformat(),
        "adults": c.adultos,
        "travel_class": TRAVEL_CLASS.get(classe, 1),
        "currency": "BRL",
        "hl": "pt-BR",
        "gl": "br",
        "api_key": api_key,
    }
    r = requests.get("https://serpapi.com/search.json", params=params, timeout=timeout)
    data = r.json()
    if r.status_code != 200 or data.get("error"):
        raise RuntimeError(f"SerpApi: {data.get('error') or r.status_code}")
    return _offers_from_json(data)

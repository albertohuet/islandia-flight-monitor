"""Lê as descrições (aria-label) que o Google Flights põe em cada voo.

Exemplo real:
  "Preço total a partir de 11827 Reais brasileiros, ida e volta. Voo da Air Canada
   com 1 parada. ... Duração total: 32h.  Parada (1 de 1) ..."
"""
from __future__ import annotations

import re

from .models import Offer

_PRICE = re.compile(r"(?:Preço total a partir de|A partir de)\s+([\d.]+)\s+Reais", re.I)
_AIRLINES = re.compile(r"Voo (?:direto )?da (.+?)(?: com (\d+) paradas?| sem escalas|\.)", re.I)
_DIRECT = re.compile(r"\b(Voo direto|sem escalas|direto)\b", re.I)
_STOP = re.compile(
    r"Parada \(\d+ de \d+\) de\s*(?:(\d+)\s*h)?\s*(?:(\d+)\s*min)?\s+no aeroporto (.+?), em\s*([^.]+)\.", re.I
)
_DURATION = re.compile(r"Duração total:\s*(?:(\d+)\s*h)?\s*(?:(\d+)\s*min)?", re.I)


def _split_airlines(s: str) -> list[str]:
    parts = re.split(r",\s*|\s+e\s+", s.strip())
    return [p.strip() for p in parts if p.strip()]


def parse_label(label: str) -> Offer | None:
    m = _PRICE.search(label)
    if not m:
        return None
    preco = int(m.group(1).replace(".", ""))

    companhias: list[str] = []
    escalas = None
    a = _AIRLINES.search(label)
    if a:
        companhias = _split_airlines(a.group(1))
        if a.group(2):
            escalas = int(a.group(2))
    if escalas is None:
        stops = re.search(r"com (\d+) paradas?", label)
        if stops:
            escalas = int(stops.group(1))
        elif _DIRECT.search(label):
            escalas = 0
        else:
            escalas = len(re.findall(r"Parada \(\d+ de \d+\)", label)) or 0

    dur = None
    d = _DURATION.search(label)
    if d and (d.group(1) or d.group(2)):
        dur = int(d.group(1) or 0) * 60 + int(d.group(2) or 0)

    paradas = []
    for h, mi, aeroporto, cidade in _STOP.findall(label):
        paradas.append(((cidade or aeroporto).strip(), int(h or 0) * 60 + int(mi or 0)))

    executiva = bool(re.search(r"Classe executiva|Primeira classe", label, re.I))
    mista = "+" in label and bool(re.search(r"Econômica premium \+|\+ Econômica", label))
    return Offer(
        preco_total=preco,
        companhias=companhias,
        escalas_ida=escalas,
        duracao_ida_min=dur,
        cabine_mista=mista,
        executiva=executiva,
        paradas=paradas,
    )


def parse_labels(labels: list[str]) -> list[Offer]:
    seen = set()
    out = []
    for lab in labels:
        if lab in seen:
            continue
        seen.add(lab)
        o = parse_label(lab)
        if o:
            out.append(o)
    return out


def best_offer(offers: list[Offer], max_escalas: int, classe: str = "economy") -> Offer | None:
    """Mais barata que respeita max_escalas (na ida) e a classe."""
    ok = [o for o in offers if o.escalas_ida <= max_escalas]
    if classe == "economy":
        ok = [o for o in ok if not o.executiva]
    if not ok:
        return None
    best = min(ok, key=lambda o: (o.preco_total, o.duracao_ida_min or 10**6))
    if best.cabine_mista:
        best.obs = "cabine mista (parte em econômica premium)"
    return best

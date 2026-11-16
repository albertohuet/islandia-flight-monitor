"""Lê a aba Config e gera as combinações."""
from __future__ import annotations

from datetime import date, timedelta

from .models import Combo, Config


def _num(v) -> float | None:
    """Converte '12.500', '12500,50', 'R$ 9.000' ou número em float. Vazio -> None."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("R$", "").replace(" ", "")
    if not s:
        return None
    if "," in s:  # formato brasileiro: 12.500,50
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") >= 1 and len(s.split(".")[-1]) == 3:  # 12.500
        s = s.replace(".", "")
    return float(s)


def _list(v) -> list[str]:
    return [x.strip() for x in str(v).replace(";", ",").split(",") if x.strip()]


def _date(v) -> date:
    if isinstance(v, (int, float)):  # número de série do Sheets
        return date(1899, 12, 30) + timedelta(days=int(v))
    s = str(v).strip()
    if "/" in s:  # 13/09/2027
        d, m, y = s.split("/")
        return date(int(y), int(m), int(d))
    return date.fromisoformat(s)


def parse_config(rows: list[list]) -> Config:
    """rows = linhas da aba Config (Parâmetro, Valor, ...)."""
    kv = {}
    for r in rows:
        if r and str(r[0]).strip():
            kv[str(r[0]).strip()] = r[1] if len(r) > 1 else ""

    alvo = {}
    for k, v in kv.items():
        if k.startswith("preco_alvo_") and k.endswith("_adultos"):
            n = int(k.removeprefix("preco_alvo_").removesuffix("_adultos"))
            val = _num(v)
            if val:
                alvo[n] = val

    max_esc = _num(kv.get("max_escalas"))
    pct = _num(kv.get("alerta_abaixo_media_pct"))
    return Config(
        origens=[o.upper() for o in _list(kv["origens"])],
        destino=str(kv["destino"]).strip().upper(),
        ida_inicio=_date(kv["ida_inicio"]),
        ida_fim=_date(kv["ida_fim"]),
        duracoes=[int(x) for x in _list(kv["duracoes_dias"])],
        adultos=[int(x) for x in _list(kv["adultos"])],
        moeda=str(kv.get("moeda") or "BRL").strip().upper(),
        classe=str(kv.get("classe") or "economy").strip().lower(),
        max_escalas=int(max_esc) if max_esc is not None else 2,
        preco_alvo=alvo,
        alerta_media_pct=pct if pct is not None else 10.0,
    )


def gerar_combos(cfg: Config) -> list[Combo]:
    """Ordem igual à aba Combinações: origem, ida, duração, adultos."""
    combos = []
    for origem in cfg.origens:
        d = cfg.ida_inicio
        while d <= cfg.ida_fim:
            for dur in cfg.duracoes:
                for ad in cfg.adultos:
                    combos.append(Combo(origem, cfg.destino, d, d + timedelta(days=dur), ad))
            d += timedelta(days=1)
    return combos

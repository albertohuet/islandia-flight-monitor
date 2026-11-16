"""Decide os alertas e monta as mensagens (lógica pura, sem rede)."""
from __future__ import annotations

from html import escape

from .models import Result


def _brl(v: float) -> str:
    return "R$ " + f"{v:,.0f}".replace(",", ".")


def alertas(results: list[Result], minimos_antes: dict[tuple, float], alvo: dict[int, float]) -> list[str]:
    """Uma linha de texto por alerta.

    - Novo menor preço: só quando fica ABAIXO do mínimo anterior daquela combinação
      (na 1ª coleta de uma combinação não há mínimo anterior, então não alerta).
    - Preço-alvo: quando o total fica abaixo do alvo do cenário (se preenchido).
    """
    linhas = []
    for r in results:
        if r.preco is None:
            continue
        motivos = []
        antes = minimos_antes.get(r.combo.key)
        if antes is not None and r.preco < antes:
            motivos.append(f"novo menor preço (antes {_brl(antes)})")
        meta = alvo.get(r.combo.adultos)
        if meta and r.preco < meta:
            motivos.append(f"abaixo do alvo de {_brl(meta)}")
        if motivos:
            linhas.append(
                f"• <b>{escape(r.combo.label())}</b>: {_brl(r.preco)} "
                f"({_brl(r.preco / r.combo.adultos)}/pessoa) — {'; '.join(motivos)} "
                f'<a href="{escape(r.link)}">ver</a>'
            )
    return linhas


def resumo(results: list[Result], alerta_linhas: list[str], cenarios: list[int], stats: dict) -> str:
    partes = ["✈️ <b>Islândia — coleta de hoje</b>"]
    if alerta_linhas:
        partes.append("\n🔔 <b>Alertas</b>")
        partes.extend(alerta_linhas)
    for n in cenarios:
        validos = sorted((r for r in results if r.combo.adultos == n and r.preco is not None), key=lambda r: r.preco)
        partes.append(f"\n<b>Top 3 — {n} adultos</b>")
        if not validos:
            partes.append("sem preços nesta rodada")
            continue
        for i, r in enumerate(validos[:3], 1):
            comp = ", ".join(r.offer.companhias) or "?"
            partes.append(
                f"{i}. {r.combo.origem} {r.combo.ida:%d/%m}–{r.combo.volta:%d/%m}: "
                f"<b>{_brl(r.preco)}</b> ({_brl(r.preco / n)}/pessoa) · {escape(comp)} · "
                f"{r.offer.escalas_ida} esc. "
                f'<a href="{escape(r.link)}">ver</a>'
            )
    partes.append(
        f"\n{stats['ok']}/{stats['total']} buscas com preço"
        + (f" · {stats['serpapi']} via SerpApi" if stats.get("serpapi") else "")
        + (f" · ⚠️ Google bloqueou {stats['bloqueadas']}" if stats.get("bloqueadas") else "")
        + f" · {stats['minutos']:.0f} min"
    )
    return "\n".join(partes)

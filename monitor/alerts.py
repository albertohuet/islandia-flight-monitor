"""Decide os alertas e monta as mensagens (lógica pura, sem rede)."""
from __future__ import annotations

from html import escape

from .models import Result


def _brl(v: float) -> str:
    return "R$ " + f"{v:,.0f}".replace(",", ".")


def _dur(minutos: int | None) -> str:
    if not minutos:
        return "?"
    h, m = divmod(minutos, 60)
    return f"{h}h{m:02d}" if m else f"{h}h"


def trecho(o) -> str:
    """'32h · Air Canada · 1 escala: Montreal (16h50)'"""
    comp = ", ".join(o.companhias) or "?"
    if o.escalas_ida == 0:
        esc = "direto"
    else:
        det = ", ".join(f"{escape(c)} ({_dur(m)})" for c, m in o.paradas)
        esc = f"{o.escalas_ida} escala{'s' if o.escalas_ida > 1 else ''}" + (f": {det}" if det else "")
    return f"{_dur(o.duracao_ida_min)} · {escape(comp)} · {esc}"


def top(results: list[Result], cenarios: list[int], n: int = 3) -> list[Result]:
    """As n mais baratas de cada cenário (nº de adultos)."""
    out = []
    for ad in cenarios:
        validos = sorted((r for r in results if r.combo.adultos == ad and r.preco is not None),
                         key=lambda r: r.preco)
        out.extend(validos[:n])
    return out


MAX_ALERTAS = 8  # o resto fica na planilha (mensagem longa ninguém lê)
MIN_COLETAS_MEDIA = 7  # só confia na média com pelo menos 7 coletas


def vs_media(r: Result) -> str:
    """'8% abaixo da média 30d' ou '' se ainda há poucas coletas."""
    if r.preco is None or not r.media30 or r.n30 < MIN_COLETAS_MEDIA:
        return ""
    d = (r.preco - r.media30) / r.media30 * 100
    if abs(d) < 1:
        return "na média de 30 dias"
    return f"{abs(d):.0f}% {'abaixo' if d < 0 else 'acima'} da média de 30 dias"


def alertas(results: list[Result], minimos_antes: dict[tuple, float], alvo: dict[int, float],
            media_pct: float = 10.0) -> list[str]:
    """Uma linha de texto por alerta.

    - Novo menor preço: só quando fica ABAIXO do mínimo anterior daquela combinação
      (na 1ª coleta de uma combinação não há mínimo anterior, então não alerta).
    - Preço-alvo: quando o total fica abaixo do alvo do cenário (se preenchido).
    """
    linhas = []
    def queda(r):
        antes = minimos_antes.get(r.combo.key)
        return -((antes - r.preco) / antes) if antes and r.preco else 0
    for r in sorted((r for r in results if r.preco is not None), key=queda):
        motivos = []
        antes = minimos_antes.get(r.combo.key)
        if antes is not None and r.preco < antes:
            motivos.append(f"novo menor preço (antes {_brl(antes)})")
        meta = alvo.get(r.combo.adultos)
        if meta and r.preco < meta:
            motivos.append(f"abaixo do alvo de {_brl(meta)}")
        if (media_pct and r.media30 and r.n30 >= MIN_COLETAS_MEDIA
                and r.preco <= r.media30 * (1 - media_pct / 100)):
            motivos.append(vs_media(r))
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
        partes.extend(alerta_linhas[:MAX_ALERTAS])
        if len(alerta_linhas) > MAX_ALERTAS:
            partes.append(f"… e mais {len(alerta_linhas) - MAX_ALERTAS} na planilha")
    for n in cenarios:
        validos = [r for r in top(results, [n], 3)]
        partes.append(f"\n<b>Top 3 — {n} adultos</b>")
        if not validos:
            partes.append("sem preços nesta rodada")
            continue
        for i, r in enumerate(validos, 1):
            preco = r.preco_confirmado or r.preco
            partes.append(
                f"\n{i}. <b>{r.combo.origem} {r.combo.ida:%d/%m}–{r.combo.volta:%d/%m}</b> "
                f"({r.combo.dias} dias): <b>{_brl(preco)}</b> ({_brl(preco / n)}/pessoa)"
            )
            partes.append(f"🛫 Ida: {trecho(r.offer)}")
            if r.volta:
                partes.append(f"🛬 Volta: {trecho(r.volta)}")
            else:
                partes.append("🛬 Volta: detalhes indisponíveis hoje")
            ref = [f"Google: preço {r.nivel_google}"] if r.nivel_google else []
            vm = vs_media(r)
            if vm:
                ref.append(vm)
            elif r.n30:
                ref.append(f"média própria ainda em formação ({r.n30} coleta{'s' if r.n30 > 1 else ''})")
            if ref:
                partes.append("📊 " + " · ".join(ref))
            partes.append(f'<a href="{escape(r.link_volta or r.link)}">ver no Google Flights</a>')
    partes.append(
        f"\n{stats['ok']}/{stats['total']} buscas com preço"
        + (f" · {stats['serpapi']} via SerpApi" if stats.get("serpapi") else "")
        + (f" · ⚠️ Google bloqueou {stats['bloqueadas']}" if stats.get("bloqueadas") else "")
        + f" · {stats['minutos']:.0f} min"
    )
    if stats.get("sheet_id"):
        partes.append(f'📄 <a href="https://docs.google.com/spreadsheets/d/{stats["sheet_id"]}/edit">Planilha com todo o histórico</a>'
                      " · pergunte aqui: /precos")
    return "\n".join(partes)

"""Vigia (roda no GitHub, ~1 min/dia): se a coleta de hoje não apareceu na
planilha até a hora do vigia, avisa no Telegram. A coleta em si roda no Mac,
porque o Google barra os servidores do GitHub (testado 16 e 21/11/2026)."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from gspread.utils import ValueRenderOption

from . import sheet, telegram
from .retry import com_retry

TZ = ZoneInfo("America/Fortaleza")


def coletas_de_hoje(rows: list[list], hoje) -> tuple[int, int]:
    """(linhas de hoje, linhas de hoje com preço) a partir de Preços!A:H."""
    total = com_preco = 0
    for r in rows:
        if not r:
            continue
        d = sheet._serial_to_date(r[0])
        if d == hoje:
            total += 1
            if len(r) > 7 and isinstance(r[7], (int, float)):
                com_preco += 1
    return total, com_preco


def main() -> int:
    # O GitHub costuma atrasar o horário agendado em várias horas: recua 5h para
    # continuar olhando o dia certo mesmo se o vigia rodar depois da meia-noite.
    hoje = (datetime.now(TZ) - timedelta(hours=5)).date()
    sh = com_retry(sheet.open_sheet)
    rows = com_retry(sh.worksheet(sheet.ABA_PRECOS).get, "A2:H",
                     value_render_option=ValueRenderOption.unformatted)
    total, com_preco = coletas_de_hoje(rows, hoje)
    print(f"{hoje}: {total} linhas, {com_preco} com preço")
    if com_preco >= 50:
        return 0
    if total == 0:
        msg = ("⚠️ <b>Islândia: a coleta de hoje ainda não rodou.</b>\n"
               "Ela roda no Mac do Alberto (9h, 13h ou 19h, ou quando ele acorda). "
               "Abra o Mac com internet que a coleta sai em seguida.")
    else:
        msg = (f"⚠️ <b>Islândia: a coleta de hoje veio incompleta</b> "
               f"({com_preco} de {total} buscas com preço). Pode ser bloqueio do Google; amanhã tenta de novo.")
    telegram.send(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())

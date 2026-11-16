"""Leitura e escrita na planilha (gspread + conta de serviço)."""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta

import gspread
from gspread.utils import ValueInputOption, ValueRenderOption

from .models import Combo, Result

ABA_PRECOS = "Preços"
ABA_COMBOS = "Combinações"
ABA_CONFIG = "Config"
ABA_CONTROLE = "_Controle"

_FORM_MIN = (
    "=IF(COUNTIFS('Preços'!$B:$B;A{r};'Preços'!$D:$D;C{r};'Preços'!$E:$E;D{r};'Preços'!$G:$G;F{r})=0;\"\";"
    "MINIFS('Preços'!$H:$H;'Preços'!$B:$B;A{r};'Preços'!$D:$D;C{r};'Preços'!$E:$E;D{r};'Preços'!$G:$G;F{r}))"
)
_FORM_N = "=COUNTIFS('Preços'!$B:$B;A{r};'Preços'!$D:$D;C{r};'Preços'!$E:$E;D{r};'Preços'!$G:$G;F{r})"


def _serial_to_date(v) -> date | None:
    if isinstance(v, (int, float)):
        return date(1899, 12, 30) + timedelta(days=int(v))
    if isinstance(v, str) and v.strip():
        try:
            return date.fromisoformat(v.strip()[:10])
        except ValueError:
            return None
    return None


def open_sheet() -> gspread.Spreadsheet:
    """Credencial: GOOGLE_SERVICE_ACCOUNT_FILE (caminho do .json, uso no Mac)
    ou GOOGLE_SERVICE_ACCOUNT_JSON (conteúdo do .json, uso em CI)."""
    path = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
    if path:
        gc = gspread.service_account(filename=os.path.expanduser(path))
    else:
        gc = gspread.service_account_from_dict(json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"]))
    return gc.open_by_key(os.environ["SHEET_ID"])


def read_config_rows(sh) -> list[list]:
    return sh.worksheet(ABA_CONFIG).get(
        "A1:B60", value_render_option=ValueRenderOption.unformatted
    )


def read_minimos(sh) -> dict[tuple, float]:
    """Menor preço já gravado por combinação (origem, ida, volta, adultos)."""
    rows = sh.worksheet(ABA_PRECOS).get("B2:H", value_render_option=ValueRenderOption.unformatted)
    mins: dict[tuple, float] = {}
    for r in rows:
        r = list(r) + [""] * (7 - len(r))
        origem, _dest, ida, volta, _dias, adultos, preco = r[:7]
        if preco in ("", None) or not isinstance(preco, (int, float)):
            continue
        ida_d, volta_d = _serial_to_date(ida), _serial_to_date(volta)
        try:
            n = int(adultos)
        except (TypeError, ValueError):
            continue
        if not (origem and ida_d and volta_d):
            continue
        k = (str(origem).strip().upper(), ida_d, volta_d, n)
        mins[k] = min(mins.get(k, float("inf")), float(preco))
    return mins


def result_row(res: Result, coletado: datetime) -> list:
    c, o = res.combo, res.offer
    obs = "; ".join(x for x in [res.obs, o.obs if o else ""] if x)
    return [
        coletado.strftime("%Y-%m-%d %H:%M"),
        c.origem,
        c.destino,
        c.ida.isoformat(),
        c.volta.isoformat(),
        c.dias,
        c.adultos,
        o.preco_total if o else "",
        ", ".join(o.companhias) if o else "",
        o.escalas_ida if o else "",
        round(o.duracao_ida_min / 60, 1) if o and o.duracao_ida_min else "",
        res.fonte,
        res.link,
        obs,
    ]


def append_results(sh, results: list[Result], coletado: datetime) -> None:
    if not results:
        return
    rows = [result_row(r, coletado) for r in results]
    ws = sh.worksheet(ABA_PRECOS)
    resp = ws.append_rows(
        rows, value_input_option=ValueInputOption.user_entered, insert_data_option="INSERT_ROWS",
        table_range="A1",
    )
    rng = (resp or {}).get("updates", {}).get("updatedRange", "")
    m = re.search(r"![A-Z]+(\d+):[A-Z]+(\d+)", rng)
    if m:
        formatar_precos(ws, int(m.group(1)), int(m.group(2)))


def formatar_precos(ws, ini: int, fim: int) -> None:
    """Datas como data e preço como R$ (o valor gravado já é número/data)."""
    ws.batch_format([
        {"range": f"A{ini}:A{fim}", "format": {"numberFormat": {"type": "DATE_TIME", "pattern": "dd/mm/yyyy hh:mm"}}},
        {"range": f"D{ini}:E{fim}", "format": {"numberFormat": {"type": "DATE", "pattern": "ddd dd/mm/yyyy"}}},
        {"range": f"H{ini}:H{fim}", "format": {"numberFormat": {"type": "CURRENCY", "pattern": "\"R$\" #,##0"}}},
    ])


def combos_rows(combos: list[Combo]) -> list[list]:
    rows = []
    for i, c in enumerate(combos, start=2):
        rows.append([c.origem, c.destino, c.ida.isoformat(), c.volta.isoformat(), c.dias, c.adultos,
                     _FORM_MIN.format(r=i), _FORM_N.format(r=i)])
    return rows


def sync_combinacoes(sh, combos: list[Combo]) -> bool:
    """Regera a aba Combinações se a Config mudou. Devolve True se reescreveu."""
    ws = sh.worksheet(ABA_COMBOS)
    atual = ws.get("A2:F", value_render_option=ValueRenderOption.unformatted)
    atual_keys = []
    for r in atual:
        if len(r) < 6 or not r[0]:
            continue
        atual_keys.append((str(r[0]).upper(), _serial_to_date(r[2]), _serial_to_date(r[3]), int(r[5])))
    novo_keys = [c.key for c in combos]
    if atual_keys == novo_keys:
        return False
    ws.batch_clear([f"A2:H{max(ws.row_count, len(combos) + 1)}"])
    ws.update(combos_rows(combos), "A2", value_input_option=ValueInputOption.user_entered)
    return True


# ---- contador do SerpApi (aba oculta _Controle) ----

def _controle(sh):
    try:
        return sh.worksheet(ABA_CONTROLE)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(ABA_CONTROLE, rows=10, cols=3)
        ws.update([["mes", "buscas_serpapi"], ["", 0]], "A1")
        sh.batch_update({"requests": [{"updateSheetProperties": {
            "properties": {"sheetId": ws.id, "hidden": True}, "fields": "hidden"}}]})
        return ws


class SerpApiCounter:
    def __init__(self, sh, limite: int = 200):
        self.ws = _controle(sh)
        self.limite = limite
        row = (self.ws.get("A2:B2", value_render_option=ValueRenderOption.unformatted) or [[]])[0]
        row = list(row) + ["", 0][len(row):]
        mes, n = row[0], row[1]
        hoje = date.today().strftime("%Y-%m")
        self.mes = hoje
        self.usadas = int(n or 0) if str(mes) == hoje else 0

    @property
    def disponivel(self) -> bool:
        return self.usadas < self.limite

    def registrar(self) -> None:
        self.usadas += 1
        self.ws.update([[self.mes, self.usadas]], "A2", value_input_option=ValueInputOption.raw)

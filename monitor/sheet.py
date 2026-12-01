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
_FORM_MEDIA = (
    "=IFERROR(AVERAGEIFS('Preços'!$H:$H;'Preços'!$B:$B;A{r};'Preços'!$D:$D;C{r};'Preços'!$E:$E;D{r};"
    "'Preços'!$G:$G;F{r};'Preços'!$A:$A;\">=\"&(TODAY()-30));\"\")"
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
    # Sem isto, uma chamada pode esperar para sempre (25/11/2026: o Mac dormiu no
    # meio da rodada e ela ficou pendurada 5 dias, bloqueando as coletas seguintes).
    gc.set_timeout(60)
    return gc.open_by_key(os.environ["SHEET_ID"])


def read_config_rows(sh) -> list[list]:
    return sh.worksheet(ABA_CONFIG).get(
        "A1:B60", value_render_option=ValueRenderOption.unformatted
    )


def read_minimos(sh) -> dict[tuple, float]:
    return {k: v["min"] for k, v in read_historico(sh).items()}


def read_linhas(sh) -> list[list]:
    """Aba Preços inteira (A:O), valores crus."""
    return sh.worksheet(ABA_PRECOS).get("A2:O", value_render_option=ValueRenderOption.unformatted)


def read_historico(sh, dias: int = 30, hoje: date | None = None) -> dict[tuple, dict]:
    """Por combinação: {"min": menor preço já visto, "precos30": preços dos últimos `dias` dias}."""
    return historico_de_linhas(read_linhas(sh), dias, hoje)


def historico_de_linhas(rows: list[list], dias: int = 30, hoje: date | None = None,
                        antes_de: date | None = None) -> dict[tuple, dict]:
    hoje = hoje or date.today()
    corte = hoje - timedelta(days=dias)
    out: dict[tuple, dict] = {}
    for r in rows:
        r = list(r) + [""] * (8 - len(r))
        coletado, origem, _dest, ida, volta, _dias, adultos, preco = r[:8]
        if antes_de is not None:
            q = _serial_to_date(coletado)
            if q is None or q >= antes_de:
                continue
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
        h = out.setdefault(k, {"min": float("inf"), "precos30": []})
        h["min"] = min(h["min"], float(preco))
        quando = _serial_to_date(coletado)
        if quando and quando >= corte:
            h["precos30"].append(float(preco))
    return out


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
        res.nivel_google,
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
        try:  # só aparência: se falhar, não repete a gravação (evita linhas duplicadas)
            formatar_precos(ws, int(m.group(1)), int(m.group(2)))
        except Exception as e:
            print(f"[planilha] formatação não aplicada: {type(e).__name__}", flush=True)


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
                     _FORM_MIN.format(r=i), _FORM_N.format(r=i), _FORM_MEDIA.format(r=i)])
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
    ws.batch_clear([f"A2:I{max(ws.row_count, len(combos) + 1)}"])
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


def garantir_colunas(sh) -> None:
    """Colunas novas (16/11/2026): 'Nível (Google)' em Preços!O e 'Média 30 dias' em Combinações!I."""
    p = sh.worksheet(ABA_PRECOS)
    if (p.acell("O1").value or "") != "Nível (Google)":
        p.update([["Nível (Google)"]], "O1")
    c = sh.worksheet(ABA_COMBOS)
    if (c.acell("I1").value or "") != "Média 30 dias (R$)":
        n = len(c.col_values(1))
        c.update([["Média 30 dias (R$)"]] + [[_FORM_MEDIA.format(r=r)] for r in range(2, n + 1)],
                 "I1", value_input_option=ValueInputOption.user_entered)
        c.format(f"I2:I{n}", {"numberFormat": {"type": "CURRENCY", "pattern": "\"R$\" #,##0"}})


ABA_ULTIMA = "_Ultima"


def escrever_ultima(sh, results: list[Result], coletado: datetime, minimos: dict[tuple, float]) -> None:
    """Aba oculta só com a coleta mais recente (lida pelo bot do Telegram, que
    tem limite de processamento no plano grátis da Cloudflare). Colunas = aba
    Preços (A:O) + P 'menor já visto' (incluindo hoje)."""
    try:
        ws = sh.worksheet(ABA_ULTIMA)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(ABA_ULTIMA, rows=200, cols=16)
        sh.batch_update({"requests": [{"updateSheetProperties": {
            "properties": {"sheetId": ws.id, "hidden": True}, "fields": "hidden"}}]})
    linhas = []
    for r in results:
        if r.preco is None:
            continue
        row = result_row(r, coletado)
        antes = minimos.get(r.combo.key)
        row.append(min(antes, r.preco) if antes is not None else r.preco)
        linhas.append(row)
    if not linhas:
        return
    ws.clear()
    ws.update([["Coletado em", "Origem", "Destino", "Ida", "Volta", "Dias", "Adultos", "Preço total (R$)",
                "Companhia(s)", "Escalas (ida)", "Duração ida (h)", "Fonte", "Link", "Obs", "Nível (Google)",
                "Menor já visto (R$)"]] + linhas, "A1", value_input_option=ValueInputOption.user_entered)


def _key_da_linha(r) -> tuple | None:
    try:
        return (str(r[1]).strip().upper(), _serial_to_date(r[3]), _serial_to_date(r[4]), int(r[6]))
    except (TypeError, ValueError, IndexError):
        return None


def chaves_com_preco(rows: list[list], dia: date) -> set[tuple]:
    """Combinações que já têm preço gravado no dia (usado pelo Mac para só completar)."""
    out = set()
    for r in rows:
        r = list(r) + [""] * (15 - len(r))
        if _serial_to_date(r[0]) == dia and isinstance(r[7], (int, float)):
            k = _key_da_linha(r)
            if k:
                out.add(k)
    return out


def resultados_do_dia(rows: list[list], dia: date) -> list[Result]:
    """Reconstrói os resultados do dia a partir da planilha (lotes gravaram em paralelo).
    Se uma combinação aparecer mais de uma vez no dia, fica a mais barata."""
    from .models import Combo, Offer
    melhores: dict[tuple, list] = {}
    for r in rows:
        r = list(r) + [""] * (15 - len(r))
        if _serial_to_date(r[0]) != dia or not isinstance(r[7], (int, float)):
            continue
        k = _key_da_linha(r)
        if k and (k not in melhores or r[7] < melhores[k][7]):
            melhores[k] = r
    out = []
    for k, r in melhores.items():
        origem, ida, volta, adultos = k
        dur = r[10] if isinstance(r[10], (int, float)) else None
        offer = Offer(
            preco_total=int(r[7]),
            companhias=[c.strip() for c in str(r[8]).split(",") if c.strip()],
            escalas_ida=int(r[9]) if isinstance(r[9], (int, float)) else 0,
            duracao_ida_min=int(round(dur * 60)) if dur else None,
        )
        out.append(Result(Combo(origem, str(r[2]).strip() or "KEF", ida, volta, adultos), offer,
                          str(r[11]) or "google-flights", str(r[12]), nivel_google=str(r[14] or "")))
    return out


def resumo_ja_enviado(sh, dia: date) -> bool:
    return (_controle(sh).acell("C2").value or "") == dia.isoformat()


def marcar_resumo_enviado(sh, dia: date) -> None:
    _controle(sh).update([["resumo_enviado"], [dia.isoformat()]], "C1:C2")

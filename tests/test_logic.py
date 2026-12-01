import json
from datetime import date
from pathlib import Path

from monitor.alerts import alertas, resumo
from monitor.config import gerar_combos, parse_config
from monitor.models import Combo, Offer, Result
from monitor.parse import best_offer, parse_label, parse_labels
from monitor.sheet import combos_rows, result_row

CONFIG_ROWS = [
    ["Parâmetro", "Valor", "O que significa"],
    ["origens", "FOR,GRU"], ["destino", "KEF"],
    ["ida_inicio", "2027-09-13"], ["ida_fim", "2027-09-25"],
    ["duracoes_dias", "10,11"], ["adultos", "2,4"],
    ["moeda", "BRL"], ["classe", "economy"], ["max_escalas", 2],
    ["preco_alvo_2_adultos", ""], ["preco_alvo_4_adultos", "30.000"],
]
LABELS = json.loads((Path(__file__).parent / "fixtures/gru_kef_2027-09-13_2a.json").read_text())


def test_config_e_104_combos():
    cfg = parse_config(CONFIG_ROWS)
    assert cfg.origens == ["FOR", "GRU"] and cfg.adultos == [2, 4] and cfg.duracoes == [10, 11]
    assert cfg.preco_alvo == {4: 30000.0}
    combos = gerar_combos(cfg)
    assert len(combos) == 104
    # mesma ordem da aba Combinações: FOR 13/09 10d 2a, 4a, 11d 2a ...
    assert combos[0] == Combo("FOR", "KEF", date(2027, 9, 13), date(2027, 9, 23), 2)
    assert combos[1].adultos == 4 and combos[2].volta == date(2027, 9, 24)
    assert combos[-1] == Combo("GRU", "KEF", date(2027, 9, 25), date(2027, 10, 6), 4)


def test_config_datas_como_serial_do_sheets():
    rows = [r[:] for r in CONFIG_ROWS]
    rows[3] = ["ida_inicio", 46643]  # 13/09/2027 como número de série
    assert parse_config(rows).ida_inicio == date(2027, 9, 13)


def test_parse_label_real():
    o = parse_label(LABELS[0])
    assert o.preco_total == 11827 and o.companhias == ["Air Canada"]
    assert o.escalas_ida == 1 and o.duracao_ida_min == 32 * 60
    o2 = parse_label(LABELS[2])
    assert o2.companhias == ["Air France", "Icelandair"] and o2.duracao_ida_min == 17 * 60
    assert parse_label(LABELS[1]).duracao_ida_min == 31 * 60 + 25
    assert parse_label(LABELS[3]).cabine_mista
    assert parse_label(LABELS[4]).executiva


def test_parse_voo_direto():
    o = parse_label("Preço total a partir de 9.500 Reais brasileiros, ida e volta. Voo direto da Icelandair. Duração total: 10h 5 min. Selecionar voo")
    assert o.preco_total == 9500 and o.escalas_ida == 0 and o.companhias == ["Icelandair"]


def test_best_offer_respeita_escalas():
    offers = parse_labels(LABELS + LABELS)  # duplicados são ignorados
    assert len(offers) == 5
    assert best_offer(offers, 2).preco_total == 11827
    assert best_offer(offers, 1).preco_total == 11827
    assert best_offer(offers, 0) is None


def _res(preco, adultos=2, origem="GRU"):
    c = Combo(origem, "KEF", date(2027, 9, 13), date(2027, 9, 24), adultos)
    return Result(c, Offer(preco, ["Air Canada"], 1, 1920) if preco else None, "google-flights", "https://x")


def test_alertas_novo_minimo_e_alvo():
    r = _res(11000)
    # primeira coleta: sem mínimo anterior -> sem alerta
    assert alertas([r], {}, {}) == []
    # abaixo do mínimo anterior -> alerta
    assert "novo menor preço" in alertas([r], {r.combo.key: 12000}, {})[0]
    # igual ao mínimo -> não alerta
    assert alertas([r], {r.combo.key: 11000}, {}) == []
    # abaixo do alvo
    assert "abaixo do alvo" in alertas([r], {}, {2: 12000})[0]
    # sem preço nunca alerta
    assert alertas([_res(None)], {}, {2: 99999}) == []


def test_resumo_top3_por_cenario():
    rs = [_res(p) for p in (15000, 11000, 13000, 20000)] + [_res(30000, 4)]
    msg = resumo(rs, [], [2, 4], {"ok": 5, "total": 6, "serpapi": 0, "bloqueadas": 0, "minutos": 3})
    assert msg.index("R$ 11.000") < msg.index("R$ 13.000") < msg.index("R$ 15.000")
    assert "R$ 20.000" not in msg
    assert "R$ 5.500/pessoa" in msg and "R$ 7.500/pessoa" in msg


def test_linhas_da_planilha():
    from datetime import datetime
    row = result_row(_res(11827), datetime(2026, 11, 16, 9, 5))
    assert row[:8] == ["2026-11-16 09:05", "GRU", "KEF", "2027-09-13", "2027-09-24", 11, 2, 11827]
    assert row[9] == 1 and row[10] == 32.0 and len(row) == 15
    vazio = result_row(_res(None), datetime(2026, 11, 16, 9, 5))
    assert vazio[7] == "" and vazio[8] == ""
    f = combos_rows([_res(1).combo])[0]
    assert f[6].startswith("=IF(COUNTIFS('Preços'!$B:$B;A2;") and f[7].startswith("=COUNTIFS(")


VOLTA = json.loads((Path(__file__).parent / "fixtures/gru_kef_volta_2027-09-24_2a.json").read_text())


def test_paradas_com_cidade_e_tempo():
    o = parse_label(LABELS[1])
    assert o.paradas == [("Toronto", 13 * 60 + 50), ("Montreal", 69)]
    assert parse_label(LABELS[0]).paradas == [("Montreal", 16 * 60 + 50)]


def test_volta_real():
    v = best_offer(parse_labels(VOLTA), 2)
    assert v.preco_total == 11894 and v.duracao_ida_min == 27 * 60 + 35
    assert v.paradas == [("Montreal", 12 * 60 + 15)]


def test_resumo_mostra_ida_volta_e_escalas():
    from monitor.alerts import trecho
    r = _res(11777)
    r.offer = parse_label(LABELS[0])
    r.volta = best_offer(parse_labels(VOLTA), 2)
    r.preco_confirmado = r.volta.preco_total
    msg = resumo([r], [], [2], {"ok": 1, "total": 1, "minutos": 1})
    assert "R$ 11.894" in msg and "R$ 5.947/pessoa" in msg
    assert "Ida: 32h · Air Canada · 1 escala: Montreal (16h50)" in msg
    assert "Volta: 27h35 · Air Canada · 1 escala: Montreal (12h15)" in msg
    assert trecho(parse_label("Preço total a partir de 9500 Reais brasileiros, ida e volta. Voo direto da Icelandair. Duração total: 10h 5 min.")) == "10h05 · Icelandair · direto"


def test_nivel_google():
    from monitor.google_browser import nivel_google
    assert nivel_google("Informações de preço\nOs preços estão normais\nMonitorar") == "normal"
    assert nivel_google("Os preços estão baixos") == "baixo"
    assert nivel_google("Os preços estão altos agora") == "alto"
    assert nivel_google("nada aqui") == ""


def test_historico_30_dias():
    from monitor.sheet import historico_de_linhas
    hoje = date(2026, 12, 20)
    serial = lambda d: (d - date(1899, 12, 30)).days
    ida, volta = serial(date(2027, 9, 13)), serial(date(2027, 9, 24))
    rows = [
        [serial(date(2026, 11, 1)) + 0.4, "GRU", "KEF", ida, volta, 11, 2, 9000],   # antigo: só conta no mínimo
        [serial(date(2026, 12, 1)) + 0.4, "GRU", "KEF", ida, volta, 11, 2, 12000],
        [serial(date(2026, 12, 2)) + 0.4, "GRU", "KEF", ida, volta, 11, 2, 11000],
        [serial(date(2026, 12, 3)) + 0.4, "GRU", "KEF", ida, volta, 11, 2, ""],      # sem preço: ignora
    ]
    h = historico_de_linhas(rows, 30, hoje)[("GRU", date(2027, 9, 13), date(2027, 9, 24), 2)]
    assert h["min"] == 9000 and h["precos30"] == [12000, 11000]


def test_media_no_resumo_e_alerta():
    from monitor.alerts import vs_media
    r = _res(9000)
    r.media30, r.n30 = 10000, 3
    assert vs_media(r) == ""                       # poucas coletas: não compara
    assert alertas([r], {}, {}, 10) == []
    r.n30 = 10
    assert vs_media(r) == "10% abaixo da média de 30 dias"
    assert "10% abaixo da média" in alertas([r], {}, {}, 10)[0]
    assert alertas([r], {}, {}, 15) == []          # limite maior: não alerta
    r.nivel_google = "normal"
    msg = resumo([r], [], [2], {"ok": 1, "total": 1, "minutos": 1})
    assert "📊 Google: preço normal · 10% abaixo da média de 30 dias" in msg


def test_config_pct_media():
    rows = [r[:] for r in CONFIG_ROWS] + [["alerta_abaixo_media_pct", 15]]
    assert parse_config(rows).alerta_media_pct == 15
    assert parse_config(CONFIG_ROWS).alerta_media_pct == 10


def test_retry_conexao_caida():
    import requests
    from monitor.retry import com_retry
    chamadas = []
    def falha_duas_vezes():
        chamadas.append(1)
        if len(chamadas) < 3:
            raise requests.exceptions.ConnectionError("Connection reset by peer")
        return "ok"
    assert com_retry(falha_duas_vezes, esperas=(0,)) == "ok" and len(chamadas) == 3
    def erro_de_codigo():
        raise ValueError("bug")
    import pytest
    with pytest.raises(ValueError):
        com_retry(erro_de_codigo, esperas=(0,))


def test_vigia_conta_coletas_de_hoje():
    from monitor.vigia import coletas_de_hoje
    serial = lambda d: (d - date(1899, 12, 30)).days
    hoje = date(2026, 11, 21)
    rows = [[serial(hoje) + 0.4, "FOR", "KEF", 1, 1, 10, 2, 15000],
            [serial(hoje) + 0.5, "GRU", "KEF", 1, 1, 10, 2, ""],
            [serial(date(2026, 11, 20)) + 0.4, "GRU", "KEF", 1, 1, 10, 2, 12000], []]
    assert coletas_de_hoje(rows, hoje) == (2, 1)


def _linha(dia, origem, ida, volta, ad, preco, cia="Air Canada", dur=32.0, nivel="normal"):
    s = lambda d: (d - date(1899, 12, 30)).days
    return [s(dia) + 0.5, origem, "KEF", s(ida), s(volta), (volta - ida).days, ad, preco, cia, 1, dur,
            "google-flights", "https://x", "", nivel]


def test_resultados_do_dia_e_faltantes():
    from monitor.sheet import chaves_com_preco, historico_de_linhas, resultados_do_dia
    hoje, ontem = date(2026, 12, 1), date(2026, 11, 30)
    i, v = date(2027, 9, 13), date(2027, 9, 24)
    rows = [
        _linha(ontem, "GRU", i, v, 2, 11000),
        _linha(hoje, "GRU", i, v, 2, 11900),
        _linha(hoje, "GRU", i, v, 2, 11800, cia="United, Air Canada"),  # duplicada (GitHub + Mac): fica a menor
        _linha(hoje, "FOR", i, v, 4, "", cia=""),                         # sem preço: não conta
    ]
    res = resultados_do_dia(rows, hoje)
    assert len(res) == 1 and res[0].preco == 11800
    assert res[0].offer.companhias == ["United", "Air Canada"] and res[0].offer.duracao_ida_min == 32 * 60
    assert res[0].nivel_google == "normal"
    assert chaves_com_preco(rows, hoje) == {("GRU", i, v, 2)}
    h = historico_de_linhas(rows, 30, hoje, antes_de=hoje)
    assert h[("GRU", i, v, 2)]["min"] == 11000  # hoje não entra no "antes"


def test_lote_divide_sem_sobrar_nem_repetir():
    cfg = parse_config(CONFIG_ROWS)
    todos = gerar_combos(cfg)
    partes = [todos[k - 1::26] for k in range(1, 27)]
    juntos = [c for p in partes for c in p]
    assert sorted(juntos, key=lambda c: c.key) == sorted(todos, key=lambda c: c.key) and len(juntos) == 104


def test_alertas_limitados_e_ordenados_pela_queda():
    rs, minimos = [], {}
    for i in range(12):
        r = _res(10000)
        r.combo = Combo("GRU", "KEF", date(2027, 9, 1 + i), date(2027, 9, 11 + i), 2)
        minimos[r.combo.key] = 10000 + (i + 1) * 100  # quanto maior i, maior a queda
        rs.append(r)
    linhas = alertas(rs, minimos, {})
    assert len(linhas) == 12 and "12/09–22/09" in linhas[0]  # i=11: maior queda vem primeiro
    msg = resumo(rs, linhas, [2], {"ok": 12, "total": 12, "minutos": 1})
    assert msg.count("novo menor preço") == 8 and "… e mais 4 na planilha" in msg

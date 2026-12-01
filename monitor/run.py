"""Rodada diária: lê Config, busca cada combinação, grava na planilha, avisa no Telegram.

Uso:
  python -m monitor.run                       # rodada completa
  python -m monitor.run --ida 2027-09-13 --volta 2027-09-24   # só essas datas (teste)
  python -m monitor.run --limite 3 --dry-run  # não grava nem manda Telegram
"""
from __future__ import annotations

import argparse
import signal
import os
import random
import sys
import time
import traceback
from datetime import date, datetime
from zoneinfo import ZoneInfo

from . import alerts, serpapi_source, sheet, telegram
from .config import gerar_combos, parse_config
from .google_browser import Blocked, GoogleBrowser, NoResults, search_url
from .models import Result
from .parse import best_offer
from .retry import com_retry

TZ = ZoneInfo("America/Fortaleza")
LOTE = 10  # grava na planilha a cada 10 buscas (não perde tudo se a rodada cair)


def _curto(e: Exception) -> str:
    return f"{type(e).__name__}: {str(e).splitlines()[0][:120]}" if str(e) else type(e).__name__


def buscar(combo, cfg, browser, estado, serp_key, contador) -> Result:
    link = search_url(combo, cfg.classe)
    erros = []

    if not estado["bloqueado"]:
        n_tent = int(os.environ.get("MAX_TENTATIVAS", "2"))
        for tentativa in range(1, n_tent + 1):
            try:
                offers = browser.search(combo, cfg.classe)
                best = best_offer(offers, cfg.max_escalas, cfg.classe)
                if best is None:
                    return Result(combo, None, "google-flights", link, f"sem opção com até {cfg.max_escalas} escalas")
                return Result(combo, best, "google-flights", link, nivel_google=browser.ultimo_nivel)
            except NoResults as e:
                return Result(combo, None, "google-flights", link, f"sem opção ({e})")
            except Blocked as e:
                estado["bloqueado"] = True
                estado["bloqueadas"] += 1
                erros.append("Google bloqueou")
                break
            except Exception as e:
                erros.append(f"tentativa {tentativa}: {_curto(e)}")
                if tentativa < n_tent:
                    browser.novo_contexto()  # recomeça com cookies novos
                    time.sleep(random.uniform(2, 5))
    else:
        estado["bloqueadas"] += 1
        erros.append("Google bloqueado nesta rodada")

    # Reserva: SerpApi
    if not serp_key:
        return Result(combo, None, "google-flights", link, "; ".join(erros + ["SerpApi sem chave"]))
    if contador is not None and not contador.disponivel:
        return Result(combo, None, "google-flights", link, "; ".join(erros + ["limite mensal do SerpApi atingido"]))
    try:
        if contador is not None:
            contador.registrar()
        estado["serpapi"] += 1
        offers = serpapi_source.search(combo, serp_key, cfg.classe)
        best = best_offer(offers, cfg.max_escalas, cfg.classe)
        if best is None:
            return Result(combo, None, "serpapi", link, f"sem opção com até {cfg.max_escalas} escalas")
        return Result(combo, best, "serpapi", link, "; ".join(erros))
    except Exception as e:
        return Result(combo, None, "serpapi", link, "; ".join(erros + [f"SerpApi: {_curto(e)}"]))


def gravar(sh, pendentes, coletado):
    """Grava o lote; se a planilha falhar mesmo após as tentativas, devolve as
    linhas para tentar de novo no próximo lote (a rodada nunca para por isso)."""
    try:
        com_retry(sheet.append_results, sh, pendentes, coletado)
        return []
    except Exception as e:
        print(f"[planilha] não gravou {len(pendentes)} linhas agora ({_curto(e)}); tento no próximo lote", flush=True)
        return pendentes


LIMITE_RODADA_S = int(os.environ.get("LIMITE_RODADA_MIN", "90")) * 60


class RodadaLonga(BaseException):  # BaseException: não é engolida pelo 'except Exception' das buscas
    pass


def _estourou(signum, frame):
    raise RodadaLonga(f"rodada passou de {LIMITE_RODADA_S // 60} min")


def _detalhar(browser, results, cfg, pausa):
    """Voo de volta das 3 mais baratas de cada cenário (melhor esforço)."""
    for r in alerts.top(results, cfg.adultos, 3):
        if r.fonte != "google-flights":
            continue
        time.sleep(pausa())
        for tent in (1, 2):
            try:
                voltas, link, ida2 = browser.detalhar(r.combo, r.offer, cfg.max_escalas, cfg.classe)
                v = best_offer(voltas, cfg.max_escalas, cfg.classe)
                if v:
                    r.offer, r.volta, r.preco_confirmado, r.link_volta = ida2, v, v.preco_total, link
                print(f"[detalhe] {r.combo.label()}: total {r.preco_confirmado}", flush=True)
                break
            except Exception as e:
                print(f"[detalhe] {r.combo.label()} tentativa {tent}: {_curto(e)}", flush=True)
                browser.novo_contexto()


def coletar(sh, cfg, combos, args, coletado, grava, pausa) -> tuple[list[Result], dict, list]:
    serp_key = os.environ.get("SERPAPI_KEY", "").strip()
    contador = com_retry(sheet.SerpApiCounter, sh) if serp_key and grava else None
    estado = {"bloqueado": False, "bloqueadas": 0, "serpapi": 0}
    results: list[Result] = []
    pendentes: list[Result] = []
    with GoogleBrowser(headless=False if args.mostrar_navegador else None) as browser:
        for i, combo in enumerate(combos, 1):
            try:
                res = buscar(combo, cfg, browser, estado, serp_key, contador)
            except Exception as e:  # nunca derruba a rodada
                res = Result(combo, None, "erro", search_url(combo), _curto(e))
            results.append(res)
            pendentes.append(res)
            print(f"[{i}/{len(combos)}] {combo.label()}: "
                  f"{res.preco if res.preco is not None else '—'} {res.fonte} {res.obs}", flush=True)
            if len(pendentes) >= LOTE and grava:
                pendentes = gravar(sh, pendentes, coletado)
            if i < len(combos):
                time.sleep(pausa())
    if pendentes and grava:
        pendentes = gravar(sh, pendentes, coletado)
    return results, estado, pendentes


def finalizar(sh, cfg, dia, coletado, t0, args, grava, pausa, estado=None, pendentes=(), complemento=False) -> int:
    """Lê o que foi gravado hoje (por todos os lotes/Mac), detalha, alerta e manda o resumo."""
    linhas = com_retry(sheet.read_linhas, sh)
    results = sheet.resultados_do_dia(linhas, dia)
    historico = sheet.historico_de_linhas(linhas, 30, dia, antes_de=dia)
    minimos = {k: v["min"] for k, v in historico.items()}
    total = len(gerar_combos(cfg))
    if results:
        try:
            with GoogleBrowser() as browser:
                _detalhar(browser, results, cfg, pausa)
        except Exception as e:
            print(f"[detalhe] navegador indisponível: {_curto(e)}", flush=True)
    if grava:
        try:
            com_retry(sheet.escrever_ultima, sh, results, coletado, minimos)
        except Exception as e:
            print(f"[planilha] aba _Ultima não atualizada: {_curto(e)}", flush=True)
    for r in results:
        h = historico.get(r.combo.key)
        if h and h["precos30"]:
            r.media30, r.n30 = sum(h["precos30"]) / len(h["precos30"]), len(h["precos30"])
    estado = estado or {}
    stats = {"ok": len(results), "total": total, "serpapi": estado.get("serpapi", 0),
             "bloqueadas": estado.get("bloqueadas", 0), "minutos": (time.time() - t0) / 60,
             "sheet_id": os.environ.get("SHEET_ID", "")}
    linhas_alerta = alerts.alertas(results, minimos, cfg.preco_alvo, cfg.alerta_media_pct)
    msg = alerts.resumo(results, linhas_alerta, cfg.adultos, stats)
    if complemento:
        msg = "🔄 <b>Atualização de hoje</b> (entraram as buscas que faltavam)\n\n" + msg
    if not results:
        msg = "❌ <b>Islândia: nenhuma busca de hoje trouxe preço.</b> O Google pode estar bloqueando; tento de novo mais tarde.\n\n" + msg
    if pendentes:
        msg += f"\n⚠️ {len(pendentes)} linhas não foram gravadas na planilha (falha de conexão)."
    if args.dry_run:
        print("\n--- mensagem (dry-run) ---\n" + msg)
    else:
        print("\n--- mensagem enviada ---\n" + msg, flush=True)
        telegram.send(msg)
        if grava:
            com_retry(sheet.marcar_resumo_enviado, sh, dia)
    return 0 if results else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ida", help="só esta data de ida (AAAA-MM-DD)")
    ap.add_argument("--volta", help="só esta data de volta (AAAA-MM-DD)")
    ap.add_argument("--limite", type=int, help="no máximo N buscas")
    ap.add_argument("--lote", help="K/N: só a parte K de N (GitHub, vários servidores em paralelo); não manda resumo")
    ap.add_argument("--finalizar", action="store_true", help="não busca: lê o que foi gravado hoje e manda o resumo")
    ap.add_argument("--so-faltantes", action="store_true", help="só combinações sem preço hoje (Mac de reforço)")
    ap.add_argument("--dry-run", action="store_true", help="não grava na planilha nem manda Telegram")
    ap.add_argument("--sem-planilha", action="store_true", help="busca e manda Telegram, mas não grava (testes)")
    ap.add_argument("--sem-pausa", action="store_true", help="pausa curta (só para testes locais)")
    ap.add_argument("--mostrar-navegador", action="store_true")
    args = ap.parse_args(argv)

    t0 = time.time()
    grava = not (args.dry_run or args.sem_planilha)
    p_min, p_max = (1, 2) if args.sem_pausa else (float(os.environ.get("PAUSA_MIN", 6)), float(os.environ.get("PAUSA_MAX", 12)))
    pausa = lambda: random.uniform(p_min, p_max)
    signal.signal(signal.SIGALRM, _estourou)
    signal.alarm(LIMITE_RODADA_S)  # trava de segurança: a rodada nunca fica pendurada
    coletado = datetime.now(TZ)
    dia = coletado.date()
    avisar_erro = not args.dry_run and not args.lote
    try:
        sh = com_retry(sheet.open_sheet)
        cfg = parse_config(com_retry(sheet.read_config_rows, sh))

        if args.finalizar:
            if grava:
                com_retry(sheet.sync_combinacoes, sh, gerar_combos(cfg))
                com_retry(sheet.garantir_colunas, sh)
            ja = (not args.dry_run) and com_retry(sheet.resumo_ja_enviado, sh, dia)
            return finalizar(sh, cfg, dia, coletado, t0, args, grava, pausa, complemento=ja)

        combos = gerar_combos(cfg)
        if args.ida:
            combos = [c for c in combos if c.ida == date.fromisoformat(args.ida)]
        if args.volta:
            combos = [c for c in combos if c.volta == date.fromisoformat(args.volta)]
        if args.lote:
            k, n = (int(x) for x in args.lote.split("/"))
            combos = combos[k - 1::n]
        if args.so_faltantes:
            feitas = sheet.chaves_com_preco(com_retry(sheet.read_linhas, sh), dia)
            combos = [c for c in combos if c.key not in feitas]
        if args.limite:
            combos = combos[: args.limite]
        print(f"{len(combos)} buscas nesta rodada", flush=True)
        if not combos:
            return 0

        results, estado, pendentes = coletar(sh, cfg, combos, args, coletado, grava, pausa)
        ok = sum(1 for r in results if r.preco is not None)
        print(f"{ok}/{len(results)} com preço", flush=True)
        if args.lote:
            return 0  # o resumo sai na etapa --finalizar
        if args.so_faltantes and ok == 0:
            return 1
        ja = (not args.dry_run) and com_retry(sheet.resumo_ja_enviado, sh, dia)
        return finalizar(sh, cfg, dia, coletado, t0, args, grava, pausa, estado, pendentes,
                         complemento=bool(args.so_faltantes and ja))
    except RodadaLonga as e:
        print(f"[limite] {e}", flush=True)
        if avisar_erro:
            telegram.send(f"⚠️ <b>Islândia: a coleta foi interrompida</b> ({e}). Tento de novo mais tarde.")
        return 3
    except Exception as e:
        traceback.print_exc()
        if avisar_erro:
            telegram.send(f"❌ <b>Islândia: a rodada falhou</b>\n{_curto(e)}")
        return 2
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    sys.exit(main())

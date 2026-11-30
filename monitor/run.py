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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ida", help="só esta data de ida (AAAA-MM-DD)")
    ap.add_argument("--volta", help="só esta data de volta (AAAA-MM-DD)")
    ap.add_argument("--limite", type=int, help="no máximo N buscas")
    ap.add_argument("--dry-run", action="store_true", help="não grava na planilha nem manda Telegram")
    ap.add_argument("--sem-planilha", action="store_true", help="busca e manda Telegram, mas não grava (testes)")
    ap.add_argument("--sem-pausa", action="store_true", help="pausa curta (só para testes locais)")
    ap.add_argument("--mostrar-navegador", action="store_true")
    args = ap.parse_args(argv)

    t0 = time.time()
    grava = not (args.dry_run or args.sem_planilha)
    signal.signal(signal.SIGALRM, _estourou)
    signal.alarm(LIMITE_RODADA_S)  # trava de segurança: a rodada nunca fica pendurada
    coletado = datetime.now(TZ)
    try:
        sh = com_retry(sheet.open_sheet)
        cfg = parse_config(com_retry(sheet.read_config_rows, sh))
        combos = gerar_combos(cfg)
        filtrado = bool(args.ida or args.volta or args.limite)
        if args.ida:
            combos = [c for c in combos if c.ida == date.fromisoformat(args.ida)]
        if args.volta:
            combos = [c for c in combos if c.volta == date.fromisoformat(args.volta)]
        if args.limite:
            combos = combos[: args.limite]
        print(f"{len(combos)} buscas nesta rodada")

        if not filtrado and grava and com_retry(sheet.sync_combinacoes, sh, gerar_combos(cfg)):
            print("aba Combinações regerada (Config mudou)")

        if grava:
            com_retry(sheet.garantir_colunas, sh)
        historico = com_retry(sheet.read_historico, sh)
        minimos = {k: v["min"] for k, v in historico.items()}
        serp_key = os.environ.get("SERPAPI_KEY", "").strip()
        contador = com_retry(sheet.SerpApiCounter, sh) if serp_key and not args.dry_run else None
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
                    time.sleep(random.uniform(1, 2) if args.sem_pausa else random.uniform(6, 12))
            if pendentes and grava:
                pendentes = gravar(sh, pendentes, coletado)

            # Detalhes (voo de volta) só das 3 mais baratas de cada cenário
            if not estado["bloqueado"]:
                for r in alerts.top(results, cfg.adultos, 3):
                    if r.fonte != "google-flights":
                        continue
                    time.sleep(random.uniform(1, 2) if args.sem_pausa else random.uniform(6, 12))
                    try:
                        voltas, link, ida2 = browser.detalhar(r.combo, r.offer, cfg.max_escalas, cfg.classe)
                        v = best_offer(voltas, cfg.max_escalas, cfg.classe)
                        if v:
                            r.offer, r.volta, r.preco_confirmado, r.link_volta = ida2, v, v.preco_total, link
                        print(f"[detalhe] {r.combo.label()}: volta "
                              f"{v.duracao_ida_min if v else '—'} min, total {r.preco_confirmado}", flush=True)
                    except Exception as e:
                        print(f"[detalhe] {r.combo.label()}: {_curto(e)}", flush=True)

        if pendentes and grava:
            pendentes = gravar(sh, pendentes, coletado)
        if grava:
            try:
                com_retry(sheet.escrever_ultima, sh, results, coletado, minimos)
            except Exception as e:
                print(f"[planilha] aba _Ultima não atualizada: {_curto(e)}", flush=True)
        ok = sum(1 for r in results if r.preco is not None)
        stats = {"ok": ok, "total": len(results), "serpapi": estado["serpapi"],
                 "bloqueadas": estado["bloqueadas"], "minutos": (time.time() - t0) / 60,
                 "sheet_id": os.environ.get("SHEET_ID", "")}
        for r in results:  # nossa média dos últimos 30 dias (antes de hoje)
            h = historico.get(r.combo.key)
            if h and h["precos30"]:
                r.media30, r.n30 = sum(h["precos30"]) / len(h["precos30"]), len(h["precos30"])
        linhas = alerts.alertas(results, minimos, cfg.preco_alvo, cfg.alerta_media_pct)
        msg = alerts.resumo(results, linhas, cfg.adultos, stats)
        if ok == 0 and results:
            motivos = sorted({r.obs for r in results if r.obs})[:3]
            msg = ("❌ <b>Islândia: a rodada de hoje não conseguiu nenhum preço.</b>\n"
                   + "\n".join(f"• {m}" for m in motivos) + "\n\n" + msg)
        if pendentes:
            msg += f"\n⚠️ {len(pendentes)} linhas não foram gravadas na planilha (falha de conexão)."
        if args.dry_run:
            print("\n--- mensagem (dry-run) ---\n" + msg)
        else:
            print("\n--- mensagem enviada ---\n" + msg, flush=True)
            telegram.send(msg)
        return 0 if ok else 1
    except RodadaLonga as e:
        print(f"[limite] {e}", flush=True)
        if not args.dry_run:
            telegram.send(f"⚠️ <b>Islândia: a coleta de hoje foi interrompida</b> ({e}, provavelmente o Mac dormiu). "
                          "Ela tenta de novo mais tarde hoje.")
        return 3
    except Exception as e:
        traceback.print_exc()
        if not args.dry_run:
            telegram.send(f"❌ <b>Islândia: a rodada falhou</b>\n{_curto(e)}")
        return 2
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    sys.exit(main())

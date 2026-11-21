"""Diagnóstico: faz algumas buscas e só imprime (sem planilha, sem Telegram).

  python -m monitor.diagnostico --origens FOR,GRU --ida 2027-09-13 --volta 2027-09-24 --adultos 2,4
"""
from __future__ import annotations

import argparse
import os
import random
import time
from datetime import date, timedelta

from .google_browser import GoogleBrowser
from .models import Combo
from .parse import best_offer


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--origens", required=True)
    ap.add_argument("--destino", default="KEF")
    ap.add_argument("--ida", required=True)
    ap.add_argument("--volta", required=True)
    ap.add_argument("--adultos", required=True)
    a = ap.parse_args()
    idas = [date.fromisoformat(x) for x in a.ida.split(",")]
    durs = [int(x) for x in a.volta.split(",")] if "-" not in a.volta else None
    combos = []
    for d in idas:
        voltas = [d + timedelta(days=k) for k in durs] if durs else [date.fromisoformat(a.volta)]
        combos += [Combo(o.strip(), a.destino, d, v, int(n))
                   for o in a.origens.split(",") for v in voltas for n in a.adultos.split(",")]
    ok = 0
    with GoogleBrowser() as b:
        for i, c in enumerate(combos):
            t = time.time()
            n = int(os.environ.get("MAX_TENTATIVAS", "1"))
            for tent in range(1, n + 1):
                try:
                    best = best_offer(b.search(c), 2)
                    ok += 1
                    print(f"OK   {c.label()}: R$ {best.preco_total} {best.companhias} {best.escalas_ida} esc "
                          f"(tentativa {tent}, {time.time()-t:.0f}s)")
                    break
                except Exception as e:
                    print(f"ERRO {c.label()} tentativa {tent}: {type(e).__name__}: {e} ({time.time()-t:.0f}s)")
                    b.novo_contexto()
            if i < len(combos) - 1:
                time.sleep(random.uniform(6, 12))
    print(f"{ok}/{len(combos)} com preço")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

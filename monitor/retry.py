"""Tentar de novo quando a conexão cai (ex.: 'Connection reset by peer').

Em 17–21/11/2026 toda rodada morreu ao gravar o 1º lote na planilha: a conexão
com o Google ficava parada ~3 min durante as buscas e era derrubada.
"""
from __future__ import annotations

import time

import requests

try:
    from google.auth.exceptions import TransportError
except Exception:  # pragma: no cover
    TransportError = OSError

try:
    from gspread.exceptions import APIError
except Exception:  # pragma: no cover
    APIError = None


def _transitorio(e: Exception) -> bool:
    if isinstance(e, (requests.exceptions.ConnectionError, requests.exceptions.Timeout,
                      TransportError, ConnectionError, TimeoutError)):
        return True
    if APIError is not None and isinstance(e, APIError):
        code = getattr(getattr(e, "response", None), "status_code", 0) or 0
        return code == 429 or code >= 500
    return False


def com_retry(fn, *args, tentativas: int = 4, esperas=(5, 15, 30), **kwargs):
    for i in range(tentativas):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            if i == tentativas - 1 or not _transitorio(e):
                raise
            espera = esperas[min(i, len(esperas) - 1)]
            print(f"[retry] {type(e).__name__}: tentando de novo em {espera}s", flush=True)
            time.sleep(espera)

"""Envio de mensagens pelo bot do Telegram."""
from __future__ import annotations

import os
import re
from pathlib import Path

import requests

from .retry import com_retry

LIMIT = 4000  # Telegram aceita 4096 caracteres por mensagem


def _chunks(text: str) -> list[str]:
    out, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > LIMIT:
            out.append(cur)
            cur = ""
        cur += line + "\n"
    if cur.strip():
        out.append(cur)
    return out


def send(text: str) -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    # vários destinos separados por vírgula (pessoas e/ou grupos)
    chats = [c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(",") if c.strip()]
    if not token or not chats:
        print("[telegram] sem token/chat_id — mensagem não enviada:\n" + text)
        return False
    ok = True
    for chat in chats:
        for part in _chunks(text):
            r = com_retry(
                requests.post,
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat, "text": part, "parse_mode": "HTML", "disable_web_page_preview": True},
                timeout=30,
            )
            novo = (r.json().get("parameters") or {}).get("migrate_to_chat_id") if r.status_code == 400 else None
            if novo:  # grupo virou supergrupo: o endereço muda
                print(f"[telegram] grupo {chat} migrou para {novo}; atualizando .env")
                _troca_chat_id(chat, str(novo))
                chat = str(novo)
                r = requests.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": chat, "text": part, "parse_mode": "HTML", "disable_web_page_preview": True},
                    timeout=30,
                )
            if r.status_code != 200:
                print(f"[telegram] erro {r.status_code} para {chat}: {r.text[:200]}")
                ok = False
    return ok


def _troca_chat_id(antigo: str, novo: str) -> None:
    env = Path(__file__).resolve().parent.parent / ".env"
    if not env.exists():
        return
    txt = env.read_text()
    txt = re.sub(r"^(TELEGRAM_CHAT_ID=.*)$", lambda m: m.group(1).replace(antigo, novo), txt, flags=re.M)
    env.write_text(txt)

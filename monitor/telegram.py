"""Envio de mensagens pelo bot do Telegram."""
from __future__ import annotations

import os

import requests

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
            r = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat, "text": part, "parse_mode": "HTML", "disable_web_page_preview": True},
                timeout=30,
            )
            if r.status_code != 200:
                print(f"[telegram] erro {r.status_code} para {chat}: {r.text[:200]}")
                ok = False
    return ok

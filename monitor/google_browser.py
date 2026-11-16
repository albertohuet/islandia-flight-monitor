"""Fonte principal: abre o Google Flights num navegador invisível (Playwright)
e lê as descrições de cada voo depois que a lista carrega.

Por que navegador e não fast-flights: para datas distantes (set/2027) o Google
não manda os voos no HTML inicial, só numa segunda chamada feita pelo JavaScript
da página. O fast-flights lê só o HTML inicial e volta vazio. Testado em 16/11/2026.
"""
from __future__ import annotations

import os
import re
import sys
import time

from fast_flights import FlightQuery, Passengers, create_query

from .models import Combo, Offer
from .parse import parse_labels

LABEL_SELECTOR = '[aria-label^="Preço total a partir de"], [aria-label^="A partir de"]'
NO_RESULTS_RE = re.compile(r"Nenhum resultado|Não há voos|Nenhum voo encontrado", re.I)


class Blocked(Exception):
    """O Google mostrou a página anti-robô (/sorry)."""


class NoResults(Exception):
    """A busca carregou mas não há voos."""


def search_url(c: Combo, seat: str = "economy") -> str:
    q = create_query(
        flights=[
            FlightQuery(date=c.ida.isoformat(), from_airport=c.origem, to_airport=c.destino),
            FlightQuery(date=c.volta.isoformat(), from_airport=c.destino, to_airport=c.origem),
        ],
        trip="round-trip",
        seat=seat,
        passengers=Passengers(adults=c.adultos),
        language="pt-BR",
        currency="BRL",
    )
    return q.url() + "&gl=BR"


class GoogleBrowser:
    def __init__(self, headless: bool | None = None, timeout_s: int = 45):
        # BROWSER_VISIVEL=1 abre janela de verdade (no GitHub, dentro do xvfb)
        if headless is None:
            headless = os.environ.get("BROWSER_VISIVEL") != "1"
        self.headless = headless
        self.timeout_ms = timeout_s * 1000
        self._pw = None
        self._browser = None
        self._ctx = None

    def __enter__(self):
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        # channel="chromium" = modo invisível NOVO (Chromium completo). O modo
        # antigo (headless shell) é reconhecido pelo Google, que responde
        # "erro 13" e a lista nunca carrega. Testado em 16/11/2026.
        self._browser = self._pw.chromium.launch(
            headless=self.headless,
            channel="chromium",
            args=["--disable-blink-features=AutomationControlled"],
        )
        # Identidade de um Chrome comum (sem "HeadlessChrome").
        major = self._browser.version.split(".")[0]
        so = "Macintosh; Intel Mac OS X 10_15_7" if sys.platform == "darwin" else "X11; Linux x86_64"
        ua = f"Mozilla/5.0 ({so}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"
        self._ctx = self._browser.new_context(
            user_agent=ua,
            locale="pt-BR",
            timezone_id="America/Fortaleza",
            viewport={"width": 1280, "height": 900},
        )
        return self

    def __exit__(self, *exc):
        for obj in (self._ctx, self._browser):
            try:
                obj and obj.close()
            except Exception:
                pass
        if self._pw:
            self._pw.stop()

    def _handle_consent(self, page) -> None:
        if "consent." not in page.url:
            return
        for name in ("Rejeitar tudo", "Reject all", "Recusar tudo"):
            btn = page.get_by_role("button", name=name)
            if btn.count():
                btn.first.click()
                page.wait_for_load_state("domcontentloaded")
                return

    def search(self, c: Combo, seat: str = "economy") -> list[Offer]:
        page = self._ctx.new_page()
        try:
            page.goto(search_url(c, seat), wait_until="domcontentloaded", timeout=self.timeout_ms)
            self._handle_consent(page)
            if "/sorry/" in page.url:
                raise Blocked("Google mostrou a página anti-robô")

            deadline = time.time() + self.timeout_ms / 1000
            while time.time() < deadline:
                if "/sorry/" in page.url:
                    raise Blocked("Google mostrou a página anti-robô")
                if page.locator(LABEL_SELECTOR).count():
                    page.wait_for_timeout(1500)  # deixa a lista terminar de montar
                    break
                txt = page.inner_text("body")
                if NO_RESULTS_RE.search(txt) and "Carregando" not in txt:
                    raise NoResults("Google não encontrou voos")
                page.wait_for_timeout(1000)
            else:
                raise TimeoutError("lista de voos não carregou")

            labels = page.eval_on_selector_all(
                LABEL_SELECTOR, "els => els.map(e => e.getAttribute('aria-label'))"
            )
            offers = parse_labels(labels)
            if not offers:
                raise NoResults("página sem preços legíveis")
            return offers
        finally:
            page.close()

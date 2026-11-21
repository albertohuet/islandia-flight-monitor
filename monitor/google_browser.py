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
from .parse import parse_label, parse_labels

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


_NIVEL_RE = re.compile(r"Os preços estão\s+(baixos|normais|altos)", re.I)


def nivel_google(texto: str) -> str:
    """'baixo' | 'normal' | 'alto' | '' a partir do texto da página."""
    m = _NIVEL_RE.search(texto)
    return {"baixos": "baixo", "normais": "normal", "altos": "alto"}.get(m.group(1).lower(), "") if m else ""


class GoogleBrowser:
    def __init__(self, headless: bool | None = None, timeout_s: int | None = None):
        if timeout_s is None:
            timeout_s = int(os.environ.get("BUSCA_TIMEOUT", "45"))
        # BROWSER_VISIVEL=1 abre janela de verdade (no GitHub, dentro do xvfb)
        if headless is None:
            headless = os.environ.get("BROWSER_VISIVEL") != "1"
        self.headless = headless
        self.timeout_ms = timeout_s * 1000
        self._pw = None
        self._browser = None
        self._ctx = None
        self.ultimo_nivel = ""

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
        self.novo_contexto()
        return self

    def novo_contexto(self) -> None:
        """Navegador 'limpo' (cookies novos). Usado entre tentativas."""
        if self._ctx:
            try:
                self._ctx.close()
            except Exception:
                pass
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
            # Opinião do Google sobre o preço da rota ("Os preços estão baixos/normais/altos")
            self.ultimo_nivel = nivel_google(page.inner_text("body"))
            return offers
        finally:
            page.close()

    def detalhar(self, c: Combo, ida: Offer, max_escalas: int, seat: str = "economy"):
        """Abre a busca, escolhe o voo de ida `ida` e lê a lista de VOLTA.

        Devolve (offers_volta, link, ida_escolhida) — o link já abre na escolha da volta.
        O preço de cada volta é o TOTAL confirmado do par ida+volta.
        """
        page = self._ctx.new_page()
        try:
            page.goto(search_url(c, seat), wait_until="domcontentloaded", timeout=self.timeout_ms)
            self._handle_consent(page)
            page.wait_for_selector(LABEL_SELECTOR, timeout=self.timeout_ms)
            page.wait_for_timeout(1500)
            labels = page.eval_on_selector_all(
                LABEL_SELECTOR, "els => els.map(e => e.getAttribute('aria-label'))"
            )
            # Reencontra a mesma ida (companhia + duração + escalas; o preço pode
            # ter oscilado desde a 1ª busca). Se sumiu, usa a ida mais barata válida.
            parsed = [(i, parse_label(lab)) for i, lab in enumerate(labels)]
            parsed = [(i, o) for i, o in parsed if o and o.escalas_ida <= max_escalas and not o.executiva]
            if not parsed:
                raise NoResults("nenhuma ida válida na página")
            mesmos = [(i, o) for i, o in parsed if o.companhias == ida.companhias
                      and o.duracao_ida_min == ida.duracao_ida_min and o.escalas_ida == ida.escalas_ida]
            alvo, ida_escolhida = min(mesmos or parsed, key=lambda t: t[1].preco_total)
            url_antes = page.url
            # o card tem uma camada por cima que intercepta o clique do mouse
            page.evaluate(
                "([sel, i]) => document.querySelectorAll(sel)[i].click()", [LABEL_SELECTOR, alvo]
            )
            deadline = time.time() + self.timeout_ms / 1000
            while time.time() < deadline:
                page.wait_for_timeout(1000)
                if page.url != url_antes and "Voos de volta" in page.inner_text("body") \
                        and page.locator(LABEL_SELECTOR).count():
                    page.wait_for_timeout(1500)
                    break
            else:
                raise TimeoutError("lista de volta não carregou")
            labels = page.eval_on_selector_all(
                LABEL_SELECTOR, "els => els.map(e => e.getAttribute('aria-label'))"
            )
            return parse_labels(labels), page.url, ida_escolhida
        finally:
            page.close()

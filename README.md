# islandia-flight-monitor

Monitor diário de passagens Brasil → Islândia (KEF), set/2027.
A especificação completa e os dados ficam na planilha (aba README).

## Como funciona
1. Lê a aba **Config** (origens, datas, durações, nº de adultos, preços-alvo).
2. Para cada combinação abre o Google Flights num navegador invisível
   (Playwright, Chromium no modo headless novo) e lê a opção mais barata
   que respeite `max_escalas`. 2 e 4 adultos são buscas separadas.
3. Se o Google falhar 2 vezes ou bloquear, usa o **SerpApi** (reserva,
   limite interno de 200 buscas/mês contado na aba oculta `_Controle`).
4. Grava 1 linha por combinação na aba **Preços** e manda alertas + resumo
   no **Telegram**.

### Por que navegador e não só fast-flights
Para datas distantes o Google não manda os voos no HTML inicial (vêm numa
segunda chamada do JavaScript), então o fast-flights volta vazio. O modo
invisível *antigo* do Chromium é reconhecido pelo Google (responde "erro 13");
o modo *novo* (`channel="chromium"`) com identidade de Chrome comum funciona.
O fast-flights continua sendo usado só para montar o link da busca.

## Rodar localmente
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q tests
# precisa das variáveis GOOGLE_SERVICE_ACCOUNT_JSON, SHEET_ID (e opcionais SERPAPI_KEY, TELEGRAM_*)
.venv/bin/python -m monitor.run --ida 2027-09-13 --volta 2027-09-24 --dry-run
```

## Segredos (GitHub → Settings → Secrets → Actions)
`GOOGLE_SERVICE_ACCOUNT_JSON`, `SHEET_ID`, `SERPAPI_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
Nenhuma credencial no código, no repositório ou na planilha.

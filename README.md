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

## Onde roda: no Mac do Alberto (não no GitHub Actions)
Testado em 16/11/2026: dos servidores do GitHub o Google não entrega os voos
(0/4 invisível, 2/4 visível com xvfb). Da internet de casa: 8/8.
Por isso a rodada diária é um agendamento do macOS (LaunchAgent), às 9h.
Se o Mac estiver dormindo às 9h, roda quando ele acordar.

- Script: `run.sh` (carrega `.env`, roda 1×/dia, log em `logs/rodada-AAAA-MM-DD.log`)
- Agendador: `deploy/com.alberto.islandia-flight-monitor.plist` → copiado para `~/Library/LaunchAgents/`
- Chaves: `.env` e `service-account.json` só no Mac (fora do git, permissão 600)
- Rodar na hora: `./run.sh --forcar`
- Desligar: `launchctl bootout gui/$(id -u)/com.alberto.islandia-flight-monitor`
- O workflow `diagnostico.yml` (só busca, sem planilha) fica para testar de novo o GitHub no futuro.

## Rodar localmente (desenvolvimento)
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q tests
# precisa das variáveis GOOGLE_SERVICE_ACCOUNT_JSON, SHEET_ID (e opcionais SERPAPI_KEY, TELEGRAM_*)
.venv/bin/python -m monitor.run --ida 2027-09-13 --volta 2027-09-24 --dry-run
```

## Chaves
`GOOGLE_SERVICE_ACCOUNT_FILE` (ou `_JSON`), `SHEET_ID`, `SERPAPI_KEY` (opcional), `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
— no arquivo `.env` do Mac. Nenhuma credencial no código, no repositório ou na planilha.

## Bot que responde perguntas (Cloudflare Worker, grátis, sem Mac)
Pasta `bot/`. Webhook do Telegram → `https://islandia-bot.albertohuet.workers.dev` → lê a aba Preços
(conta de serviço, só leitura) e responde no grupo com os melhores preços da última coleta.
Entende: "melhores preços", "preços de Fortaleza", "4 adultos saindo de GRU", "ida 20/09", "top 5", "planilha", "/ajuda".
O bot é administrador do grupo (sem nenhum poder extra) para ler perguntas sem "/".
- Testes: `node bot/test/consulta.test.mjs`
- Publicar: `cd bot && npx wrangler@4 deploy` (segredos: TELEGRAM_BOT_TOKEN, GOOGLE_SA_JSON, SHEET_ID, WEBHOOK_SECRET)
- O resumo diário termina com o link da planilha.

## Vigia (GitHub Actions, 15h)
`.github/workflows/vigia.yml` avisa no grupo se a coleta do dia não apareceu na planilha.

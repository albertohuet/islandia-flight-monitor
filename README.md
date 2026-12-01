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

## Onde roda (desde 30/11/2026): GitHub todo dia + Mac como reforço
**GitHub Actions** (`.github/workflows/coleta.yml`, 8h de Fortaleza, repositório público = minutos grátis):
1. `lotes`: 26 servidores, 4 buscas cada (`--so-faltantes --lote K/26`). O Google recusa parte das buscas
   vindas do GitHub (testes: ~50% por passada), então…
2. `repescagem`: 13 servidores novos tentam só o que faltou (`--so-faltantes --lote K/13`).
3. `final`: `--finalizar` lê o que foi gravado hoje, busca ida+volta das 3 mais baratas, calcula alertas,
   atualiza a aba oculta `_Ultima` (lida pelo bot) e manda o resumo.
Teste sem gravar: rodar o workflow manualmente com "teste" marcado.

**Mac (reforço, opcional)**: LaunchAgent 11h/15h/19h roda `run.sh` → `--so-faltantes`: completa o que o
GitHub não conseguiu e manda uma "Atualização de hoje". Se o Mac estiver fechado, nada muda.
- Trava de 90 min por rodada, timeout de 60 s na planilha, rodada pendurada é encerrada, `caffeinate -i`.
- Desligar: `launchctl bootout gui/$(id -u)/com.alberto.islandia-flight-monitor`

**Vigia** (`vigia.yml`, 21h): avisa no grupo se o dia ficou com menos de 50 preços.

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

// Bot do Telegram (webhook): responde perguntas sobre os preços lendo a planilha.
import { entender, responder } from "./consulta.js";
import { lerPrecos } from "./google.js";

const BOT_USER = "islandia_passagens_alerta_bot";

async function enviar(env, chatId, texto, replyTo) {
  await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ chat_id: chatId, text: texto, parse_mode: "HTML",
      disable_web_page_preview: true, reply_to_message_id: replyTo, allow_sending_without_reply: true }),
  });
}

export default {
  async fetch(req, env, ctx) {
    if (req.method !== "POST") return new Response("ok");
    if (req.headers.get("x-telegram-bot-api-secret-token") !== env.WEBHOOK_SECRET) return new Response("no", { status: 403 });
    const upd = await req.json();
    const msg = upd.message || upd.edited_message;
    if (!msg?.text) return new Response("ok");
    const pedido = entender(msg.text, BOT_USER);
    if (!pedido) return new Response("ok");
    ctx.waitUntil((async () => {
      try {
        const linhas = pedido.tipo === "precos" ? await lerPrecos(env) : [];
        await enviar(env, msg.chat.id, responder(pedido, linhas, env.SHEET_ID), msg.message_id);
      } catch (e) {
        await enviar(env, msg.chat.id, "Não consegui consultar a planilha agora 😕 Tente de novo em instantes.", msg.message_id);
        console.log("erro", e.stack || e);
      }
    })());
    return new Response("ok");
  },
};

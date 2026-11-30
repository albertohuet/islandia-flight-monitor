// Lógica pura do bot: entender a pergunta e montar a resposta a partir das
// linhas da aba Preços (A:O, valores "crus" do Sheets). Sem rede aqui.

const EPOCH = Date.UTC(1899, 11, 30);
export const serialParaData = (s) => new Date(EPOCH + Math.floor(s) * 86400000);
const dm = (d) => `${String(d.getUTCDate()).padStart(2, "0")}/${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
export const brl = (v) => "R$ " + Math.round(v).toLocaleString("pt-BR");
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

const GATILHOS = /pre[çc]o|barat|melhor|quanto|op[çc][õo]es|voo|passage|adultos|saindo|planilha|\/precos|\/melhores|\/start|\/ajuda|\/planilha|\/help/i;

export function entender(texto, botUser = "") {
  const t = (texto || "").toLowerCase();
  const mencionado = botUser && t.includes("@" + botUser.toLowerCase());
  if (!GATILHOS.test(t) && !mencionado) return null; // conversa normal do grupo: ignora
  if (/\/ajuda|\/help|\/start/.test(t)) return { tipo: "ajuda" };
  if (/\/planilha|planilha/.test(t)) return { tipo: "planilha" };
  const f = { tipo: "precos", origem: null, adultos: null, ida: null, n: 3 };
  if (/\bfor\b|fortaleza/.test(t)) f.origem = "FOR";
  if (/\bgru\b|s[ãa]o paulo|\bsp\b|guarulhos/.test(t)) f.origem = f.origem ? null : "GRU";
  if (/\b4\b|quatro|amigos|4 adultos/.test(t)) f.adultos = 4;
  else if (/\b2\b|dois|casal|2 adultos/.test(t)) f.adultos = 2;
  const d = t.match(/\b(\d{1,2})\/(0?9|10)\b/);
  if (d) f.ida = `${d[1].padStart(2, "0")}/${d[2].padStart(2, "0")}`;
  const n = t.match(/top\s*(\d{1,2})|(\d{1,2})\s*(?:melhores|op[çc][õo]es)/);
  if (n) f.n = Math.min(10, Math.max(1, parseInt(n[1] || n[2], 10)));
  return f;
}

// linhas: [coletado, origem, destino, ida, volta, dias, adultos, preço, companhias, escalas, duração, fonte, link, obs, nível]
export function ultimaColeta(linhas) {
  let max = 0;
  for (const r of linhas) if (typeof r[0] === "number" && typeof r[7] === "number") max = Math.max(max, Math.floor(r[0]));
  return max;
}

export function responder(f, linhas, sheetId) {
  const linkPlanilha = `https://docs.google.com/spreadsheets/d/${sheetId}/edit`;
  if (f.tipo === "ajuda")
    return "✈️ <b>Monitor Islândia 2027</b>\nPergunte por exemplo:\n• <i>melhores preços</i>\n• <i>preços de Fortaleza</i>\n• <i>4 adultos saindo de GRU</i>\n• <i>preço ida 20/09</i>\n• <i>top 5</i>\n• <i>planilha</i>";
  if (f.tipo === "planilha") return `📄 <a href="${linkPlanilha}">Planilha com todo o histórico</a>`;

  const dia = ultimaColeta(linhas);
  if (!dia) return "Ainda não há preços na planilha.";
  // coluna P (r[15]) = menor já visto (vem pronta da aba _Ultima); sem ela, calcula das linhas
  const minimo = new Map();
  for (const r of linhas) {
    if (typeof r[7] !== "number") continue;
    const k = `${r[1]}|${r[3]}|${r[4]}|${r[6]}`;
    const m = typeof r[15] === "number" ? r[15] : r[7];
    minimo.set(k, Math.min(minimo.get(k) ?? Infinity, m));
  }
  let hoje = linhas.filter((r) => typeof r[0] === "number" && Math.floor(r[0]) === dia && typeof r[7] === "number");
  if (f.origem) hoje = hoje.filter((r) => r[1] === f.origem);
  if (f.ida) hoje = hoje.filter((r) => dm(serialParaData(r[3])) === f.ida);
  const cenarios = f.adultos ? [f.adultos] : [...new Set(hoje.map((r) => r[6]))].sort();

  const partes = [`✈️ <b>Melhores preços</b> (coleta de ${dm(serialParaData(dia))})` +
    (f.origem ? ` · saindo de ${f.origem}` : "") + (f.ida ? ` · ida ${f.ida}` : "")];
  for (const ad of cenarios) {
    const top = hoje.filter((r) => r[6] === ad).sort((a, b) => a[7] - b[7]).slice(0, f.n);
    partes.push(`\n<b>${ad} adultos</b>`);
    if (!top.length) { partes.push("nenhuma opção com esse filtro"); continue; }
    top.forEach((r, i) => {
      const ida = serialParaData(r[3]), volta = serialParaData(r[4]);
      const min = minimo.get(`${r[1]}|${r[3]}|${r[4]}|${r[6]}`);
      const extras = [];
      if (r[14]) extras.push(`Google: ${r[14]}`);
      if (min && min < r[7]) extras.push(`já esteve ${brl(min)}`);
      else extras.push("menor já visto");
      const esc_ = r[9] === 0 ? "direto" : `${r[9]} esc.`;
      const dur = typeof r[10] === "number" ? ` · ida ${String(r[10]).replace(".", ",")}h` : "";
      partes.push(
        `${i + 1}. ${r[1]} ${dm(ida)}–${dm(volta)} (${r[5]}d): <b>${brl(r[7])}</b> (${brl(r[7] / ad)}/pessoa)\n` +
        `   ${esc(r[8])} · ${esc_}${dur} · ${extras.join(" · ")} · <a href="${esc(r[12])}">ver</a>`
      );
    });
  }
  partes.push(`\n📄 <a href="${linkPlanilha}">Planilha completa</a>`);
  return partes.join("\n");
}

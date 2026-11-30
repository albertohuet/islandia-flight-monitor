import assert from "node:assert/strict";
import { entender, responder, ultimaColeta } from "../src/consulta.js";
const S = (y, m, d) => (Date.UTC(y, m - 1, d) - Date.UTC(1899, 11, 30)) / 86400000;
const L = (dia, o, ida, volta, ad, preco, extra = {}) =>
  [S(2026, 11, dia) + 0.4, o, "KEF", S(2027, 9, ida), S(2027, volta > 20 ? 9 : 10, volta), 11, ad, preco,
   extra.cia ?? "Air Canada", 1, 32, "google-flights", "https://x", "", extra.nivel ?? "normal"];

// entender
assert.equal(entender("bom dia pessoal"), null);
assert.deepEqual(entender("melhores preços?"), { tipo: "precos", origem: null, adultos: null, ida: null, n: 3 });
assert.equal(entender("preços de Fortaleza").origem, "FOR");
assert.equal(entender("4 adultos saindo de GRU").adultos, 4);
assert.equal(entender("4 adultos saindo de GRU").origem, "GRU");
assert.equal(entender("preço ida 20/09").ida, "20/09");
assert.equal(entender("top 5 preços").n, 5);
assert.equal(entender("/ajuda").tipo, "ajuda");
assert.equal(entender("manda a planilha").tipo, "planilha");
assert.equal(entender("@islandia_passagens_alerta_bot oi", "islandia_passagens_alerta_bot").tipo, "precos");

// responder: usa só a última coleta e mostra o menor já visto
const linhas = [
  L(20, "GRU", 13, 24, 2, 11000), L(21, "GRU", 13, 24, 2, 11800),
  L(21, "FOR", 13, 24, 2, 14600, { nivel: "baixo" }), L(21, "GRU", 20, 30, 4, 23000), L(21, "GRU", 15, 25, 2, ""),
];
assert.equal(ultimaColeta(linhas), Math.floor(S(2026, 11, 21)));
const r = responder(entender("melhores preços"), linhas, "SID");
assert.match(r, /coleta de 21\/11/);
assert.match(r, /GRU 13\/09–24\/09 \(11d\): <b>R\$ 11\.800<\/b> \(R\$ 5\.900\/pessoa\)/);
assert.match(r, /já esteve R\$ 11\.000/);
assert.match(r, /Google: baixo · menor já visto/);
assert.match(r, /<b>4 adultos<\/b>\n1\. GRU 20\/09/);
assert.ok(r.indexOf("11.800") < r.indexOf("14.600"));
const rf = responder(entender("preços de fortaleza"), linhas, "SID");
assert.ok(!rf.includes("11.800") && rf.includes("14.600"));
console.log("ok: todos os testes do bot passaram");

// aba _Ultima: coluna P traz o menor já visto
const ult = [[...L(21, "GRU", 13, 24, 2, 11800), 10900]];
assert.match(responder(entender("melhores preços"), ult, "SID"), /já esteve R\$ 10\.900/);
console.log("ok: coluna 'menor já visto' da aba _Ultima");

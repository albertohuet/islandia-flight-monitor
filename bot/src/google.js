// Lê a planilha com a conta de serviço (JWT RS256 via WebCrypto).
const b64url = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const b64urlStr = (s) => b64url(new TextEncoder().encode(s));

let cache = { token: null, ate: 0 }; // reaproveita o login (assinatura RSA é o que mais gasta CPU)

async function token(sa) {
  if (cache.token && Date.now() < cache.ate) return cache.token;
  const pem = sa.private_key.replace(/-----[^-]+-----/g, "").replace(/\s+/g, "");
  const der = Uint8Array.from(atob(pem), (c) => c.charCodeAt(0));
  const key = await crypto.subtle.importKey("pkcs8", der, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["sign"]);
  const agora = Math.floor(Date.now() / 1000);
  const corpo = `${b64urlStr(JSON.stringify({ alg: "RS256", typ: "JWT" }))}.${b64urlStr(JSON.stringify({
    iss: sa.client_email, scope: "https://www.googleapis.com/auth/spreadsheets.readonly",
    aud: "https://oauth2.googleapis.com/token", iat: agora, exp: agora + 3600 }))}`;
  const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(corpo));
  const r = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" },
    body: `grant_type=urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Ajwt-bearer&assertion=${corpo}.${b64url(sig)}`,
  });
  const j = await r.json();
  if (!j.access_token) throw new Error("token Google: " + JSON.stringify(j).slice(0, 200));
  cache = { token: j.access_token, ate: Date.now() + 50 * 60 * 1000 };
  return j.access_token;
}

export async function lerPrecos(env) {
  const sa = JSON.parse(env.GOOGLE_SA_JSON);
  const t = await token(sa);
  const url = `https://sheets.googleapis.com/v4/spreadsheets/${env.SHEET_ID}/values/${encodeURIComponent("'_Ultima'!A2:P")}` +
    "?valueRenderOption=UNFORMATTED_VALUE&dateTimeRenderOption=SERIAL_NUMBER";
  const r = await fetch(url, { headers: { authorization: `Bearer ${t}` } });
  if (!r.ok) throw new Error(`Sheets ${r.status}`);
  return (await r.json()).values || [];
}

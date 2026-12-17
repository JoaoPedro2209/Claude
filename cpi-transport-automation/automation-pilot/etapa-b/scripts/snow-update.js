/*
 * snow-update.js — grava o andamento no chamado do ServiceNow.
 * Roda no comando scripts-sapcp:ExecuteNodeJsScript:1 do Automation Pilot (Node 18+, sem pacotes).
 *
 * 1. Monta e assina um JWT RS256 (chave privada vinda do stdin, que é sensível no Automation Pilot).
 * 2. Troca o JWT por um access token no /oauth_token.do (grant jwt-bearer).
 * 3. Faz o PATCH no chamado e CONFERE a resposta: o ServiceNow responde 200 mesmo quando ignora
 *    um campo (coluna inexistente ou sem permissão de escrita).
 *
 * Entrada
 *   stdin (sensível): linha 1 = client secret; linha 2 = chave privada PEM em base64 (uma linha só)
 *   environment: SNOW_URL, SNOW_TABLE, SNOW_CLIENT_ID, SNOW_JWT_KID, SNOW_JWT_SUB,
 *                SYS_ID, STATUS (opcional), FIELDS (JSON, opcional), NOTE (opcional)
 * Saída (última linha do stdout, JSON): {"ok":true} ou {"ok":false,"transient":bool,"message":"..."}
 * Código de saída: 0 = gravou; 75 = erro passageiro (o catálogo tenta de novo); 1 = erro definitivo.
 */
"use strict";
const crypto = require("crypto");

function out(obj, code) {
  console.log(JSON.stringify(obj));
  process.exit(code);
}
function b64url(buf) {
  return Buffer.from(buf).toString("base64").replace(/=+$/, "").replace(/\+/g, "-").replace(/\//g, "_");
}
function readStdin() {
  return new Promise((resolve) => {
    let data = "";
    process.stdin.setEncoding("utf8");
    process.stdin.on("data", (c) => (data += c));
    process.stdin.on("end", () => resolve(data));
    if (process.stdin.isTTY) resolve("");
  });
}
function utcNow() {
  return new Date().toISOString().replace("T", " ").substring(0, 19);
}
const TRANSIENT = [408, 425, 429, 500, 502, 503, 504];

async function call(url, opts) {
  try {
    const r = await fetch(url, Object.assign({ signal: AbortSignal.timeout(60000) }, opts));
    return { status: r.status, text: await r.text() };
  } catch (e) {
    return { status: -1, text: String(e && e.message ? e.message : e) };
  }
}

(async () => {
  const env = process.env;
  const [secret, keyB64] = (await readStdin()).split("\n").map((s) => s.trim());
  for (const k of ["SNOW_URL", "SNOW_TABLE", "SNOW_CLIENT_ID", "SNOW_JWT_KID", "SNOW_JWT_SUB", "SYS_ID"]) {
    if (!env[k]) out({ ok: false, transient: false, message: "[TRP-CONFIG] variável " + k + " vazia" }, 1);
  }
  if (!secret || !keyB64) out({ ok: false, transient: false, message: "[TRP-CONFIG] client secret ou chave privada não chegaram no stdin" }, 1);

  // 1. JWT
  let jwt;
  try {
    const now = Math.floor(Date.now() / 1000);
    const header = { alg: "RS256", typ: "JWT", kid: env.SNOW_JWT_KID };
    const claims = { iss: env.SNOW_CLIENT_ID, aud: env.SNOW_CLIENT_ID, sub: env.SNOW_JWT_SUB,
                     iat: now, nbf: now - 30, exp: now + 300, jti: crypto.randomUUID() };
    const signingInput = b64url(JSON.stringify(header)) + "." + b64url(JSON.stringify(claims));
    const pem = Buffer.from(keyB64, "base64").toString("utf8");
    const sig = crypto.createSign("RSA-SHA256").update(signingInput).sign(pem);
    jwt = signingInput + "." + b64url(sig);
  } catch (e) {
    out({ ok: false, transient: false, message: "Não consegui assinar o JWT (chave privada inválida?): " + e.message }, 1);
  }

  // 2. token
  const base = env.SNOW_URL.replace(/\/+$/, "");
  const form = new URLSearchParams({ grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                     client_id: env.SNOW_CLIENT_ID, client_secret: secret, assertion: jwt });
  const t = await call(base + "/oauth_token.do", { method: "POST", body: form.toString(),
    headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" } });
  let token = null;
  try { token = JSON.parse(t.text).access_token; } catch (e) { /* tratado abaixo */ }
  if (t.status !== 200 || !token) {
    const transient = t.status === -1 || TRANSIENT.includes(t.status);
    out({ ok: false, transient, message: "Token do ServiceNow recusado: HTTP " + t.status + " " + t.text.substring(0, 200) }, transient ? 75 : 1);
  }

  // 3. PATCH
  let fields = {};
  try { fields = env.FIELDS ? JSON.parse(env.FIELDS) : {}; } catch (e) {
    out({ ok: false, transient: false, message: "FIELDS não é JSON: " + e.message }, 1);
  }
  if (env.STATUS) {
    fields.u_cpi_transport_status = env.STATUS;
    fields.u_cpi_stage_since = utcNow();
    fields.u_cpi_retries = "0";
  }
  if (env.NOTE) {
    fields.u_cpi_message = env.NOTE.substring(0, 1000);
    fields.work_notes = "[Transporte CPI] " + env.NOTE;
  }
  const url = base + "/api/now/table/" + env.SNOW_TABLE + "/" + env.SYS_ID +
              "?sysparm_display_value=false&sysparm_exclude_reference_link=true";
  const p = await call(url, { method: "PATCH", body: JSON.stringify(fields),
    headers: { Authorization: "Bearer " + token, "Content-Type": "application/json", Accept: "application/json" } });
  if (p.status !== 200) {
    const transient = p.status === -1 || TRANSIENT.includes(p.status);
    out({ ok: false, transient, message: "Gravação no chamado falhou: HTTP " + p.status + " " + p.text.substring(0, 200) }, transient ? 75 : 1);
  }
  let result = {};
  try { result = JSON.parse(p.text).result || {}; } catch (e) { /* sem conferência */ }
  const notSaved = [];
  for (const [f, v] of Object.entries(fields)) {
    if (f === "work_notes" || !String(v).trim()) continue;
    const got = String(result[f] && result[f].value !== undefined ? result[f].value : (result[f] ?? "")).trim();
    const ok = f === "u_cpi_transport_status" ? got === String(v) : got !== "";
    if (!ok) notSaved.push(f);
  }
  if (notSaved.length) {
    out({ ok: false, transient: false, message: "[TRP-GRAVACAO] O ServiceNow respondeu 200 mas não gravou: " + notSaved.join(", ") }, 1);
  }
  out({ ok: true }, 0);
})();

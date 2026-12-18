/*
 * build-export.js (versão manual, sem ServiceNow) — valida os dados informados na execução,
 * acha o pacote e o iFlow na resposta de GET /v1/contentResources do Content Agent, confere a
 * versão em DEV e monta o corpo do POST /v1/contentResources/export (só o iFlow informado).
 * Roda no comando scripts-sapcp:ExecuteNodeJsScript:1 do Automation Pilot.
 *
 * environment: RESOURCES (só o pacote pedido, já filtrado no catálogo), PKG_SUMMARY ([id, nome, tipo] de
 *              todos os pacotes, para o diagnóstico), TOP_KEYS (campos da resposta), DESCRIPTION, PACKAGE_ID, ARTIFACT_ID, VERSION,
 *              SOURCE_NODE, TRANSPORT_USER (opcional), CHECK_VERSION ("true"/"false")
 * Saída (última linha, JSON): {"ok":true,"body":"<corpo do export>","devVersion":"..."}
 *                           ou {"ok":false,"message":"..."}  — sempre com código 0;
 * quem decide se falha é a validação do executor no catálogo.
 */
"use strict";
const e = process.env;
const done = (o) => { console.log(JSON.stringify(o)); process.exit(0); };
const fail = (m) => done({ ok: false, message: m });

const ID = /^[A-Za-z0-9_.\-]{1,120}$/;
// o iFlow pode vir pelo ID técnico ou pelo nome de tela (com espaços, acentos)
if (!/^[^\u0000-\u001f"]{1,200}$/.test(e.ARTIFACT_ID || "") || !String(e.ARTIFACT_ID).trim()) fail("Campos inválidos: iFlow '" + (e.ARTIFACT_ID || "") + "'");
// o pacote pode vir pelo nome (com espaços); só barra vazio, longo demais ou caractere de controle
if (!/^[^\u0000-\u001f"]{1,200}$/.test(e.PACKAGE_ID || "") || !String(e.PACKAGE_ID).trim()) fail("Campos inválidos: ID do pacote '" + (e.PACKAGE_ID || "") + "'");
if (!/^(\d+(\.\d+){1,3}|active)$/.test(e.VERSION || "")) fail("Campos inválidos: Versão '" + (e.VERSION || "") + "'");
const DESC = String(e.DESCRIPTION || "").trim() || "Automation Pilot";
if (!e.SOURCE_NODE) fail("[TRP-CONFIG] sourceNode vazio no input do catálogo");

let list = [];
try {
  const b = JSON.parse(e.RESOURCES || "{}");
  list = Array.isArray(b) ? b : (b.contentResources || b.value || b.results || []);
} catch (err) { fail("Resposta do Content Agent não é JSON: " + String(e.RESOURCES || "").substring(0, 150)); }

// ID técnico ou nome. O tipo não barra: o tenant real devolve subType "package" (não "IntegrationPackage"),
// então só serve para desempatar se o mesmo ID vier em mais de um tipo de conteúdo.
const norm = (v) => String(v || "").toLowerCase().replace(/[\s_-]/g, "");
const hits = list.filter((r) => String(r.id) === e.PACKAGE_ID || String(r.name) === e.PACKAGE_ID);
const res = hits.find((r) => norm(r.type) === "cloudintegration") || hits.find((r) => String(r.id) === e.PACKAGE_ID) || hits[0];
if (!res) {
  // Diz o que o Content Agent devolveu, para não precisar abrir o output do passo anterior
  let summary = [], keys = [];
  try { summary = JSON.parse(e.PKG_SUMMARY || "[]"); } catch (err) { /* sem resumo */ }
  try { keys = JSON.parse(e.TOP_KEYS || "[]"); } catch (err) { /* sem campos */ }
  const wanted = String(e.PACKAGE_ID).toLowerCase();
  const near = summary.filter((p) => (p || []).some((v) => String(v || "").toLowerCase().includes(wanted)));
  const show = (near.length ? near : summary).slice(0, 12)
    .map((p) => (p || []).filter((v) => v !== null && v !== undefined && v !== "").join(" / ")).join("; ");
  fail("O pacote " + e.PACKAGE_ID + " não aparece no Content Agent de DEV. " +
       "A resposta tem os campos [" + keys.join(", ") + "] e " + summary.length + " pacote(s)" +
       (summary.length ? (near.length ? ". Parecidos (id / nome / tipo): " : ". Primeiros (id / nome / tipo): ") + show : "") +
       ". Use o ID técnico (o que aparece na URL do pacote no CPI). Se a lista vier vazia, o tipo Cloud Integration não está ativo no Content Agent de DEV.");
}
// No tenant real o id do componente é um GUID do Content Agent; o ID do iFlow no CPI vem no nome.
// Procura pelo id e, se não achar, pelo nome (ou outro campo de identificação que vier).
const comps = res.components || [];
// Depois tenta de novo sem diferenciar maiúsculas, acentos e espaços repetidos.
const loose = (v) => String(v == null ? "" : v).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
const KEYS = ["id", "name", "technicalName", "artifactId", "title"];
const comp = comps.find((c) => String(c.id) === e.ARTIFACT_ID) ||
  comps.find((c) => String(c.name) === e.ARTIFACT_ID) ||
  comps.find((c) => KEYS.some((k) => c[k] !== undefined && String(c[k]) === e.ARTIFACT_ID)) ||
  comps.find((c) => KEYS.some((k) => c[k] !== undefined && loose(c[k]) === loose(e.ARTIFACT_ID)));
if (!comp) {
  const have = comps.slice(0, 12).map((c) => [c.id, c.name, c.type, c.version].filter((v) => v !== undefined && v !== null && v !== "").join(" / ")).join("; ");
  fail("O iFlow " + e.ARTIFACT_ID + " não aparece dentro do pacote " + e.PACKAGE_ID + " no Content Agent de DEV. " +
       "O pacote veio com " + comps.length + " componente(s) (id / nome / tipo / versão)" + (have ? ": " + have : "") + ".");
}
const exportable = comp.exportable ?? comp.isExportable;
if (exportable !== undefined && String(exportable).toLowerCase() === "false") fail("O Content Agent marca o iFlow " + e.ARTIFACT_ID + " como não exportável.");
const devVersion = (String(comp.version || "").match(/^(\d+(?:\.\d+)*)/) || [, ""])[1];
if ((e.CHECK_VERSION || "true") !== "false" && e.VERSION !== "active" && devVersion && devVersion !== e.VERSION) {
  fail("O iFlow " + e.ARTIFACT_ID + " está na versão " + comp.version + " em DEV, mas a execução pede " + e.VERSION +
       ". Salve a versão " + e.VERSION + " em DEV (Save as version) ou abra o chamado com a versão certa.");
}
const body = {
  // Campos que a tela do Content Agent manda e o esquema do api.sap.com não documenta (capturado no F12 em 18/12).
  // Sem o "id" do topo o Content Agent responde 400 "id: should not be empty.". A tela usa um número curto.
  id: String(100000 + (Date.now() % 900000)),
  version: "1.0.0",
  exportMediaType: "MTAR",
  transportDestination: "TransportManagementService",
  isModifiable: false,
  mtaDescriptorSpecific: { parameters: {}, resources: [] },
  exportMode: "TransportManagementService",
  requestor: "Automation Pilot - transporte manual CPI",   // só letras, espaços, _ e - (o Content Agent recusa o resto)
  sourceNode: e.SOURCE_NODE,
  description: (DESC + " - " + e.ARTIFACT_ID + " " + e.VERSION).substring(0, 250),
  // type e subType exatamente como a listagem devolve ("Cloud Integration", "package"): o tenant real recusa
  // "CloudIntegration" com 400 "Content type CloudIntegration not supported." A tela manda o mesmo rótulo
  // também em contentType.
  contentResources: [{
    resourceID: res.resourceID, name: res.name || res.id, type: res.type || "Cloud Integration",
    contentType: res.type || "Cloud Integration", subType: res.subType || "package",
    id: res.id, version: res.version,
    components: [{ id: comp.id, name: comp.name || comp.id, type: comp.type || "iflow", version: comp.version || e.VERSION, isExportable: true }],
  }],
};
// Variantes para isolar o "id: should not be empty" do tenant real:
// NAME = ID do iFlow no CPI no lugar do GUID; PACKAGE = pacote inteiro, sem a lista de componentes
const variant = String(e.EXPORT_VARIANT || "GUID").toUpperCase();
if (variant === "NAME") body.contentResources[0].components[0].id = e.ARTIFACT_ID;
if (variant === "PACKAGE") delete body.contentResources[0].components;
if (e.TRANSPORT_USER) body.transportUser = e.TRANSPORT_USER;
done({ ok: true, body: JSON.stringify(body), devVersion, packageTechId: res.id, iflowName: comp.name || comp.id });

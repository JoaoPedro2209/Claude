/*
 * Acha no CPI de QAS o ID técnico do iFlow informado (ID técnico ou nome de tela) dentro do pacote.
 * O deploy e a consulta de runtime só aceitam o ID técnico.
 * environment: ARTIFACTS ([[Id, Name, Version], ...] de IntegrationPackages('<id>')/IntegrationDesigntimeArtifacts),
 *              WANTED (artifactId da execução), PACKAGE (ID do pacote, só para a mensagem)
 * Última linha: {"ok": true, "id": "...", "name": "...", "version": "..."} ou {"ok": false, "message": "..."}
 */
const e = process.env;
const done = (o) => { console.log(JSON.stringify(o)); process.exit(0); };
const norm = (v) => String(v == null ? "" : v).normalize("NFD").replace(/[\u0300-\u036f]/g, "")
  .toLowerCase().replace(/\s+/g, " ").trim();
let list = [];
try { list = JSON.parse(e.ARTIFACTS || "[]") || []; } catch (err) { /* lista vazia */ }
const wanted = String(e.WANTED || "");
const exact = list.filter((a) => a[0] === wanted || a[1] === wanted);
const loose = exact.length ? exact : list.filter((a) => norm(a[0]) === norm(wanted) || norm(a[1]) === norm(wanted));
if (loose.length === 1) done({ ok: true, id: loose[0][0], name: loose[0][1], version: loose[0][2] });
const show = (arr) => arr.slice(0, 12).map((a) => a[0] + " / " + a[1] + " / " + a[2]).join("; ");
if (loose.length > 1) done({ ok: false, message: "Mais de um iFlow com o nome '" + wanted + "' no pacote " + e.PACKAGE + ": " + show(loose) + ". Use o ID técnico." });
done({ ok: false, message: "O iFlow '" + wanted + "' não existe no pacote " + e.PACKAGE + " do CPI de QAS. Artefatos do pacote (id / nome / versão): " +
  (show(list) || "nenhum") + "." });

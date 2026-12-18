/*
 * Acha no CPI de QAS o ID técnico do pacote informado (ID técnico ou nome de tela).
 * environment: PACKAGES ([[Id, Name], ...] de GET /api/v1/IntegrationPackages do QAS), WANTED (packageId da execução)
 * Última linha: {"ok": true, "id": "..."} ou {"ok": false, "message": "..."}
 */
const e = process.env;
const done = (o) => { console.log(JSON.stringify(o)); process.exit(0); };
const norm = (v) => String(v == null ? "" : v).normalize("NFD").replace(/[\u0300-\u036f]/g, "")
  .toLowerCase().replace(/\s+/g, " ").trim();
let list = [];
try { list = JSON.parse(e.PACKAGES || "[]") || []; } catch (err) { /* lista vazia */ }
const wanted = String(e.WANTED || "");
const exact = list.filter((p) => p[0] === wanted || p[1] === wanted);
const loose = exact.length ? exact : list.filter((p) => norm(p[0]) === norm(wanted) || norm(p[1]) === norm(wanted));
if (loose.length === 1) done({ ok: true, id: loose[0][0], name: loose[0][1] });
const show = (arr) => arr.slice(0, 10).map((p) => p[0] + " / " + p[1]).join("; ");
if (loose.length > 1) done({ ok: false, message: "Mais de um pacote em QAS com o nome '" + wanted + "': " + show(loose) + ". Use o ID técnico." });
const near = list.filter((p) => norm(p[0]).includes(norm(wanted)) || norm(p[1]).includes(norm(wanted)));
done({ ok: false, message: "O pacote '" + wanted + "' não existe no CPI de QAS (" + list.length + " pacotes lidos)" +
  (near.length ? ". Parecidos (id / nome): " + show(near) : "") + ". O import chegou a terminar?" });

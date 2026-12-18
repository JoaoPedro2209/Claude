// Marca a hora logo antes do deploy em QAS. O WaitDeploy só aceita um DeployedOn igual ou mais novo que
// "since" (agora menos 2 min de folga), para não confundir com um deploy antigo do mesmo iFlow.
// O CPI devolve DeployedOn em ISO UTC sem "Z" (ex.: 2026-12-18T13:20:57.338, visto no tenant em 18/12),
// então "since" vai no mesmo formato e a comparação é de texto.
const now = Date.now();
const since = new Date(now - 120000).toISOString().replace("Z", "");
console.log(JSON.stringify({ ok: true, now, since }));

// Marca a hora (em ms) logo antes do deploy em QAS. O WaitDeploy só aceita um DeployedOn igual ou mais novo
// que essa marca (com 2 min de folga), para não confundir com um deploy antigo do mesmo iFlow.
// Substitui o .execution.metadata.startTime, cujo formato no tenant real não bateu com a comparação (18/12).
console.log(JSON.stringify({ ok: true, now: Date.now() }));

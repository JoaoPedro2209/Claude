#!/usr/bin/env python3
"""
Cenários da Etapa B no Automation Pilot, rodando o catálogo cpitrnb no emulador (emulator.py)
contra os mesmos simuladores HTTP do laboratório do CPI (cpi-iflows/lab/services/lab_services.py).

Uso: ./run.sh            (sobe os simuladores, gera chaves e roda tudo)
     ./run.sh s13        (só os cenários com "s13" no nome)
"""
import base64
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from emulator import Engine  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOG = os.path.join(HERE, "..", "cpitrnb-catalog.json")
KEYS = os.path.join(HERE, ".build", "keys")
CMD = "cpitrnb-LAB:TransportTicket:1"
CAT_ITEM = "c0ffee00c0ffee00c0ffee00c0ffee00"


def ctl(path, body=None):
    req = urllib.request.Request("http://127.0.0.1:18090" + path, data=json.dumps(body or {}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30) as r:
        return json.loads(r.read())


def utc(ms):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ms / 1000))


class Lab:
    def __init__(self):
        self.cert = open(os.path.join(KEYS, "trp_snow_jwt.crt")).read()
        self.key_b64 = base64.b64encode(open(os.path.join(KEYS, "trp_snow_jwt.pem"), "rb").read()).decode()
        self.other_b64 = base64.b64encode(open(os.path.join(KEYS, "outra.pem"), "rb").read()).decode()
        self.seq = 0
        self.checks, self.failures, self.notes = 0, [], {}

    def values(self, **over):
        v = {"ApCas": {"url": "http://127.0.0.1:18085", "tokenUrl": "http://127.0.0.1:18081/oauth/token",
                       "clientId": "sb-cas-lab", "clientSecret": "cas-secret", "sourceNode": "DEV",
                       "transportUser": "svc-cpi-transporte"},
             "ApTms": {"uri": "http://127.0.0.1:18082", "tokenUrl": "http://127.0.0.1:18081/oauth/token",
                       "clientId": "sb-ctms-lab", "clientSecret": "ctms-secret", "qasNodeId": "2",
                       "namedUser": "automation-pilot"},
             "ApCpiQas": {"apiUrl": "http://127.0.0.1:18084", "tokenUrl": "http://127.0.0.1:18081/oauth/token",
                          "clientId": "sb-cpiqas-lab", "clientSecret": "cpiqas-secret"},
             "ApSnow": {"url": "http://127.0.0.1:18080", "table": "sc_req_item", "clientId": "lab-client-id",
                        "clientSecret": "lab-client-secret", "jwtKid": "trp-cpi-2026", "jwtSub": "svc_cpi_transport",
                        "privateKeyB64": self.key_b64}}
        for path, val in over.items():
            inp, k = path.split(".")
            v[inp][k] = val
        return v

    def setup(self, set_=None, **values):
        ctl("/_lab/reset", {"cert_pem": self.cert, "set": set_ or {}})
        self.engine = Engine(CATALOG, self.values(**values))
        return self.engine

    def ticket(self, **fields):
        self.seq += 1
        rec = {"number": "RITM00%d" % (20000 + self.seq), "cat_item": CAT_ITEM, "state": "1",
               "short_description": "Transporte de iFlow", "u_cpi_transport_status": "PENDING",
               "u_cpi_artifact_id": "IF_Pedidos_SAP", "u_cpi_artifact_version": "1.0.3",
               "u_cpi_package_id": "Z_PEDIDOS", "u_cpi_retries": "0"}
        rec.update(fields)
        return ctl("/_lab/snow/record", rec)["sys_id"]

    def rec(self, sys_id):
        return ctl("/_lab/state")["snow"]["records"][sys_id]

    def notes_of(self, sys_id):
        return ctl("/_lab/state")["snow"]["journal"].get(sys_id, [])

    def reqs(self, system=None):
        return [r for r in ctl("/_lab/state")["requests"] if system is None or r["system"] == system]

    def fire(self, sys_id, **extra):
        """O que o Flow do ServiceNow faria: chama a API do Automation Pilot com os campos do chamado."""
        r = self.rec(sys_id)
        inputs = {"ticketSysId": sys_id, "ticketNumber": r["number"], "artifactId": r["u_cpi_artifact_id"],
                  "version": r["u_cpi_artifact_version"], "packageId": r["u_cpi_package_id"]}
        inputs.update(extra)
        return self.engine.trigger(CMD, inputs)

    def fault(self, system, method, path_regex, status, times=1):
        ctl("/_lab/fault", {"system": system, "method": method, "path_regex": path_regex, "status": status, "times": times})

    def check(self, scen, what, ok, detail=""):
        self.checks += 1
        if not ok:
            self.failures.append("%s: %s | %s" % (scen, what, str(detail)[:300]))

    def common(self, scen):
        st = ctl("/_lab/state")
        stored = json.dumps(st["snow"]["records"]) + json.dumps(st["snow"]["journal"])
        self.check(scen, "nenhum segredo gravado no chamado",
                   not any(s in stored for s in ("lab-client-secret", "cas-secret", "ctms-secret", "cpiqas-secret",
                                                 "BEGIN PRIVATE KEY", self.key_b64[:40], "snow-")))
        self.check(scen, "simulador sem erro interno", not any(r.get("status") == 599 for r in st["requests"]))


# ---------------------------------------------------------------- cenários

def s01_caminho_feliz(L):
    L.setup()
    t = L.ticket()
    exe = L.fire(t)
    r = L.rec(t)
    st = ctl("/_lab/state")
    exports = [x for x in L.reqs("cas") if x["method"] == "POST"]
    L.check("s01", "execução FINISHED", exe.status == "FINISHED", exe.error)
    L.check("s01", "chamado SUCCESS e fechado pelo Flow", r["u_cpi_transport_status"] == "SUCCESS" and r["state"] == "3", r)
    L.check("s01", "um único export, só o iFlow do chamado, descrição com o nº",
            len(exports) == 1 and json.loads(exports[0]["body"])["contentResources"][0]["components"][0]["id"] == "IF_Pedidos_SAP"
            and json.loads(exports[0]["body"])["description"].startswith(r["number"]), exports)
    L.check("s01", "u_cpi_tr_id e u_cpi_operation_id gravados", r["u_cpi_tr_id"] and r["u_cpi_operation_id"].startswith("act-"), r)
    tr = [q for q in st["ctms"]["queues"]["2"] if str(q["id"]) == r["u_cpi_tr_id"]]
    L.check("s01", "request importada", tr and tr[0]["status"] == "succeeded", tr)
    rt = st["cpiqas"]["runtime"]["IF_Pedidos_SAP"]
    L.check("s01", "iFlow STARTED em QAS na versão pedida", rt["Status"] == "STARTED" and rt["Version"] == "1.0.3", rt)
    L.check("s01", "5 gravações no chamado (início, EXPORTING, IMPORTING, DEPLOYING, SUCCESS)", len(L.notes_of(t)) == 5, L.notes_of(t))
    L.notes["s01"] = "tempo simulado de espera: %d s" % exe.simulated_seconds


def s02_versao_diferente_em_dev(L):
    L.setup({"cas.packages.Z_PEDIDOS.iflows.IF_Pedidos_SAP": "1.0.2"})
    t = L.ticket()
    exe = L.fire(t)
    r = L.rec(t)
    L.check("s02", "FAILED antes de exportar, com as duas versões", exe.status == "FAILED" and r["u_cpi_transport_status"] == "FAILED"
            and "1.0.2" in r["u_cpi_message"] and "1.0.3" in r["u_cpi_message"], (exe.error, r["u_cpi_message"]))
    L.check("s02", "nenhum export", not [x for x in L.reqs("cas") if x["method"] == "POST"])


def s03_pacote_ou_iflow_inexistente(L):
    L.setup()
    a = L.ticket(u_cpi_package_id="Z_NAO_EXISTE")
    b = L.ticket(u_cpi_artifact_id="IF_Nao_Existe")
    L.fire(a), L.fire(b)
    L.check("s03", "pacote inexistente: FAILED com o ID", "Z_NAO_EXISTE" in L.rec(a)["u_cpi_message"] and L.rec(a)["u_cpi_transport_status"] == "FAILED", L.rec(a)["u_cpi_message"])
    L.check("s03", "iFlow inexistente: FAILED com o ID", "IF_Nao_Existe" in L.rec(b)["u_cpi_message"], L.rec(b)["u_cpi_message"])


def s04_export_falha_no_content_agent(L):
    L.setup({"cas.export_result": "FAILED"})
    t = L.ticket()
    exe = L.fire(t)
    r = L.rec(t)
    L.check("s04", "FAILED com a mensagem do Content Agent", r["u_cpi_transport_status"] == "FAILED" and "Destination CloudIntegration" in r["u_cpi_message"], r["u_cpi_message"])
    L.check("s04", "nada importado", not [x for x in L.reqs("ctms") if x["method"] == "POST"])


def s05_request_demora_na_fila(L):
    L.setup({"cas.forward_delay": 3})
    t = L.ticket()
    exe = L.fire(t)
    L.check("s05", "autoRetry do import segura a espera e termina SUCCESS", exe.status == "FINISHED" and L.rec(t)["u_cpi_transport_status"] == "SUCCESS", exe.error)
    L.check("s05", "importada uma única vez", len([x for x in L.reqs("ctms") if x["method"] == "POST" and x["status"] == 200]) == 1)


def s06_config_sem_id_ainda(L):
    L.setup({"cas.config_delay_polls": 2})
    t = L.ticket()
    exe = L.fire(t)
    L.check("s06", "repetição espera o transportRequestID", exe.status == "FINISHED", exe.error)


def s07_sem_scope_export(L):
    L.setup({"xsuaa.clients.sb-cas-lab.scopes": ["Read"]})
    t = L.ticket()
    L.fire(t)
    L.check("s07", "FAILED com HTTP 403", "HTTP 403" in L.rec(t)["u_cpi_message"], L.rec(t)["u_cpi_message"])


def s08_export_nunca_termina(L):
    L.setup({"cas.export_polls": 999})
    t = L.ticket()
    exe = L.fire(t)
    L.check("s08", "FAILED pelo limite de repetições (15 min)", L.rec(t)["u_cpi_transport_status"] == "FAILED" and "não terminou" in L.rec(t)["u_cpi_message"], L.rec(t)["u_cpi_message"])
    L.notes["s08"] = "desistiu depois de %d s simulados" % exe.simulated_seconds


def s09_erro_passageiro_no_export(L):
    L.setup()
    t = L.ticket()
    L.fault("cas", "POST", "/v1/contentResources/export", 503, 2)
    exe = L.fire(t)
    exports = [x for x in L.reqs("cas") if x["method"] == "POST"]
    L.check("s09", "autoRetry e SUCCESS", exe.status == "FINISHED", exe.error)
    L.check("s09", "um único export aceito", len([x for x in exports if x["status"] == 200]) == 1, [x["status"] for x in exports])


def s10_cloud_integration_inativo(L):
    L.setup({"cas.cpi_enabled": False})
    t = L.ticket()
    L.fire(t)
    L.check("s10", "FAILED apontando o tipo Cloud Integration", "Cloud Integration" in L.rec(t)["u_cpi_message"], L.rec(t)["u_cpi_message"])


def s11_parametro_vazio(L):
    L.setup(**{"ApCas.sourceNode": ""})
    t = L.ticket()
    exe = L.fire(t)
    r = L.rec(t)
    L.check("s11", "execução FAILED citando sourceNode", exe.status == "FAILED" and "sourceNode" in (exe.error or {}).get("message", ""), exe.error)
    L.notes["s11"] = "chamado ficou %s (no CPI o chamado não muda em erro de configuração)" % r["u_cpi_transport_status"]


def s12_token_servicenow_recusado(L):
    L.setup(**{"ApSnow.jwtKid": "kid-errado"})
    t = L.ticket()
    exe = L.fire(t)
    r = L.rec(t)
    L.check("s12", "execução FAILED", exe.status == "FAILED", exe.status)
    lr = getattr(exe, "listener_runs", [])
    L.check("s12", "o listener de falha também não consegue gravar", lr and lr[0]["result"] == "FAILED", lr)
    L.check("s12", "nada exportado (MarkStart pega o problema antes)", not [x for x in L.reqs("cas") if x["method"] == "POST"])
    L.notes["s12"] = "chamado ficou %s; a falha só aparece no Automation Pilot" % r["u_cpi_transport_status"]


def s13_servicenow_fora_do_ar_e_retry(L):
    L.setup()
    t = L.ticket()
    # cai depois do import: PATCH de EXPORTING e IMPORTING passam, o de DEPLOYING falha em todas as tentativas
    # (1 + 3 retries do SnowUpdate) e o listener de falha também não grava
    e = L.engine
    orig = e.provided.node
    state = {"done": False}

    def node(inp):
        # 4 tentativas do MarkDeploying (1 + 3 retries) + 4 do listener de falha
        env = inp.get("environment") or "{}"
        env = json.loads(env) if isinstance(env, str) else env
        if env.get("STATUS") == "DEPLOYING" and not state["done"]:
            L.fault("snow", "PATCH", "/api/now/table/", 503, 8)
            state["done"] = True
        return orig(inp)
    e.provided.node = node
    exe = L.fire(t)
    e.provided.node = orig
    r = L.rec(t)
    L.check("s13", "execução FAILED no passo MarkDeploying", exe.status == "FAILED" and exe.failed_alias == "MarkDeploying", (exe.status, exe.failed_alias, exe.error))
    L.check("s13", "chamado parado em IMPORTING (o listener também falhou)", r["u_cpi_transport_status"] == "IMPORTING", r["u_cpi_transport_status"])
    L.check("s13", "o import já tinha acontecido", L.rec(t)["u_cpi_tr_id"] != "" and any(x["method"] == "POST" for x in L.reqs("ctms")))
    # operador: ServiceNow voltou; clica em Retry na execução FAILED
    e.retry(exe)
    L.check("s13", "Retry do operador retoma do passo que falhou e termina SUCCESS", exe.status == "FINISHED" and L.rec(t)["u_cpi_transport_status"] == "SUCCESS", exe.error)
    L.check("s13", "sem reimport nem novo export", len([x for x in L.reqs("ctms") if x["method"] == "POST"]) == 1 and len([x for x in L.reqs("cas") if x["method"] == "POST"]) == 1)


def s14_execucao_abortada_entre_import_e_deploy(L):
    L.setup()
    t = L.ticket()
    L.engine.abort_before = "MarkDeploying"
    exe = L.fire(t)
    L.engine.abort_before = None
    r = L.rec(t)
    L.check("s14", "execução ABORTED", exe.status == "ABORTED", exe.status)
    L.check("s14", "listener de ABORTED marca o chamado FAILED com o passo", r["u_cpi_transport_status"] == "FAILED" and "MarkDeploying" in r["u_cpi_message"], r["u_cpi_message"])
    st = ctl("/_lab/state")
    L.check("s14", "request importada, iFlow ainda não implantado", "IF_Pedidos_SAP" in st["cpiqas"]["designtime"] and "IF_Pedidos_SAP" not in st["cpiqas"]["runtime"])
    # operador: confere no cTMS que importou e dispara de novo a partir do deploy
    ctl("/_lab/snow/record", {"sys_id": t, "u_cpi_transport_status": "IMPORTING"})
    exe2 = L.fire(t, resumeFrom="DEPLOY")
    L.check("s14", "nova execução com resumeFrom=DEPLOY termina SUCCESS", exe2.status == "FINISHED" and L.rec(t)["u_cpi_transport_status"] == "SUCCESS", exe2.error)
    L.check("s14", "sem novo export nem reimport", len([x for x in L.reqs("cas") if x["method"] == "POST"]) == 1 and len([x for x in L.reqs("ctms") if x["method"] == "POST"]) == 1)


def s15_iflow_nao_sobe(L):
    L.setup()
    t = L.ticket()
    # o simulador marca o conteúdo como quebrado no import; aqui pelo controle do Content Agent não dá,
    # então quebramos o design-time de QAS logo depois do import
    e = L.engine
    orig = e.provided.http

    def http(inp):
        out = orig(inp)
        if "DeployIntegrationDesigntimeArtifact" in inp["url"]:
            ctl("/_lab/set", {"cpiqas.runtime.IF_Pedidos_SAP.broken": True})
        return out
    e.provided.http = http
    exe = L.fire(t)
    e.provided.http = orig
    L.check("s15", "FAILED com ERROR em QAS", L.rec(t)["u_cpi_transport_status"] == "FAILED" and "ERROR" in L.rec(t)["u_cpi_message"], L.rec(t)["u_cpi_message"])


def s16_mesma_versao_ja_em_qas(L):
    L.setup({"cpiqas.deploy_404_polls": 2})
    ctl("/_lab/set", {"cpiqas.runtime": {"IF_Pedidos_SAP": {"Version": "1.0.3", "Status": "STARTED",
                                                            "DeployedOn": int(time.time() * 1000) - 86400000}}})
    t = L.ticket()
    exe = L.fire(t)
    gets = [x for x in L.reqs("cpiqas") if x["method"] == "GET"]
    L.check("s16", "não aceita o deploy de ontem: espera o novo e termina SUCCESS", exe.status == "FINISHED" and len(gets) >= 3, (exe.error, len(gets)))


def s17_disparo_duplicado(L):
    L.setup()
    t = L.ticket()
    exe1 = L.fire(t)
    exe2 = L.fire(t)     # o Flow do ServiceNow mandou duas vezes (reenvio, timeout do lado de lá)
    exports = [x for x in L.reqs("cas") if x["method"] == "POST"]
    imports = [x for x in L.reqs("ctms") if x["method"] == "POST" and x["status"] == 200]
    L.notes["s17"] = "duas execuções: %d exports, %d imports, %d deploys (sem trava, tudo roda duas vezes)" % (
        len(exports), len(imports), len([x for x in L.reqs("cpiqas") if x["method"] == "POST"]))
    L.check("s17", "as duas terminam (o estrago é a duplicidade, não a falha)", exe1.status == exe2.status == "FINISHED", (exe1.error, exe2.error))


def s18_coluna_sem_permissao(L):
    L.setup({"snow.write_denied": ["u_cpi_transport_status"]})
    t = L.ticket()
    exe = L.fire(t)
    L.check("s18", "FAILED com [TRP-GRAVACAO] logo na primeira gravação", exe.status == "FAILED" and "TRP-GRAVACAO" in (exe.error or {}).get("message", ""), exe.error)
    L.check("s18", "nada exportado", not [x for x in L.reqs("cas") if x["method"] == "POST"])


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    L = Lab()
    scen = [(n, f) for n, f in sorted(globals().items()) if n[:1] == "s" and n[1:3].isdigit() and callable(f)]
    for name, fn in scen:
        if only and only not in name:
            continue
        try:
            fn(L)
            L.common(name[:3])
        except Exception as e:
            import traceback
            L.failures.append("%s: EXCEÇÃO %s %s" % (name, type(e).__name__, traceback.format_exc()[-600:]))
    for f in L.failures:
        print("FALHOU", f)
    print()
    for k, v in L.notes.items():
        print("NOTA", k, "-", v)
    ran = len([n for n, _ in scen if not only or only in n])
    print("\nCenários: %d | conferências: %d | falhas: %d" % (ran, L.checks, len(L.failures)))
    sys.exit(1 if L.failures else 0)


if __name__ == "__main__":
    main()

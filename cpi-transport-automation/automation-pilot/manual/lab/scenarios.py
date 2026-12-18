#!/usr/bin/env python3
"""
Cenários do catálogo cpiman (transporte manual, sem ServiceNow) no emulador do Automation Pilot
(../../etapa-b/lab/emulator.py), contra os simuladores HTTP do laboratório do CPI.

Uso: ./run.sh          (tudo)
     ./run.sh m05      (só os cenários com "m05" no nome)
"""
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "etapa-b", "lab"))
from emulator import Engine  # noqa: E402

CATALOG = os.path.join(HERE, "..", "cpiman-catalog.json")
CMD = "cpiman-LAB:TransportIflow:1"
BASE = {"packageId": "Z_PEDIDOS", "artifactId": "IF_Pedidos_SAP", "version": "1.0.3"}


def ctl(path, body=None):
    req = urllib.request.Request("http://127.0.0.1:18090" + path, data=json.dumps(body or {}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30) as r:
        return json.loads(r.read())


class Lab:
    def __init__(self):
        self.checks, self.failures, self.notes = 0, [], {}

    def setup(self, set_=None, **over):
        ctl("/_lab/reset", {"cert_pem": "", "set": set_ or {}})
        v = {"ManCas": {"url": "http://127.0.0.1:18085", "tokenUrl": "http://127.0.0.1:18081/oauth/token",
                        "clientId": "sb-cas-lab", "clientSecret": "cas-secret", "sourceNode": "DEV", "transportUser": ""},
             "ManTms": {"uri": "http://127.0.0.1:18082", "tokenUrl": "http://127.0.0.1:18081/oauth/token",
                        "clientId": "sb-ctms-lab", "clientSecret": "ctms-secret", "qasNodeId": "2",
                        "namedUser": "automation-pilot"},
             "ManCpiQas": {"apiUrl": "http://127.0.0.1:18084", "tokenUrl": "http://127.0.0.1:18081/oauth/token",
                           "clientId": "sb-cpiqas-lab", "clientSecret": "cpiqas-secret"}}
        for path, val in over.items():
            inp, k = path.split("__")
            v[inp][k] = val
        self.engine = Engine(CATALOG, v)

    def run(self, **extra):
        inputs = dict(BASE)
        inputs.update(extra)
        return self.engine.trigger(CMD, inputs)

    def state(self):
        return ctl("/_lab/state")

    def reqs(self, system=None):
        return [r for r in self.state()["requests"] if system is None or r["system"] == system]

    def exports(self):
        return [x for x in self.reqs("cas") if x["method"] == "POST"]

    def imports_ok(self):
        return [x for x in self.reqs("ctms") if x["method"] == "POST" and x["status"] == 200]

    def fault(self, system, method, path_regex, status, times=1):
        ctl("/_lab/fault", {"system": system, "method": method, "path_regex": path_regex, "status": status, "times": times})

    def check(self, scen, what, ok, detail=""):
        self.checks += 1
        if not ok:
            self.failures.append("%s: %s | %s" % (scen, what, str(detail)[:400]))

    def msg(self, exe):
        return (exe.error or {}).get("message", "")

    def common(self, scen):
        st = self.state()
        self.check(scen, "simulador sem erro interno", not any(r.get("status") == 599 for r in st["requests"]))
        self.check(scen, "nenhuma chamada ao ServiceNow", not [r for r in st["requests"] if r["system"] == "snow"])


def m01_caminho_feliz(L):
    L.setup()
    exe = L.run()
    st = L.state()
    ex = L.exports()
    L.check("m01", "execução FINISHED", exe.status == "FINISHED", L.msg(exe))
    body = json.loads(ex[0]["body"]) if ex else {}
    L.check("m01", "um único export, modo TransportManagementService, só o iFlow pedido",
            len(ex) == 1 and body.get("exportMode") == "TransportManagementService"
            and [c["id"] for c in body["contentResources"][0]["components"]] == ["IF_Pedidos_SAP"], body)
    L.check("m01", "descrição padrão 'Automation Pilot - <iFlow> <versão>'",
            body.get("description") == "Automation Pilot - IF_Pedidos_SAP 1.0.3", body.get("description"))
    out = L.engine.commands[CMD]["configuration"]["output"]
    from emulator import evaluate
    o = evaluate(out, exe.ctx)
    tr = [q for q in st["ctms"]["queues"]["2"] if str(q["id"]) == str(o["trId"])]
    L.check("m01", "output trId = request importada", tr and tr[0]["status"] == "succeeded", (o, tr))
    L.check("m01", "output runtimeStatus STARTED e versão 1.0.3", o["runtimeStatus"] == "STARTED" and o["runtimeVersion"] == "1.0.3", o)
    L.check("m01", "import só por ID (uma request)", len(L.imports_ok()) == 1 and json.loads(L.imports_ok()[0]["body"])["transportRequests"] == [int(o["trId"])])
    L.notes["m01"] = "espera simulada: %d s; output %s" % (exe.simulated_seconds, o)


def m02_descricao_informada(L):
    L.setup()
    exe = L.run(description="Teste João 17/12")
    body = json.loads(L.exports()[0]["body"])
    L.check("m02", "descrição informada vai para a request", exe.status == "FINISHED" and body["description"].startswith("Teste João 17/12 - "), body["description"])


def m03_versao_diferente_em_dev(L):
    L.setup({"cas.packages.Z_PEDIDOS.iflows.IF_Pedidos_SAP": "1.0.2"})
    exe = L.run()
    L.check("m03", "FAILED antes de exportar, citando as duas versões", exe.status == "FAILED" and "1.0.2" in L.msg(exe) and "1.0.3" in L.msg(exe), L.msg(exe))
    L.check("m03", "nada exportado", not L.exports())
    L.setup({"cas.packages.Z_PEDIDOS.iflows.IF_Pedidos_SAP": "1.0.2"})
    exe = L.run(checkVersion="false", version="active")
    L.check("m03", "com checkVersion=false e versão active, segue", exe.status == "FINISHED", L.msg(exe))


def m04_pacote_ou_iflow_errado(L):
    L.setup()
    exe = L.run(packageId="Z_NAO_EXISTE")
    L.check("m04", "pacote inexistente: FAILED com o ID", exe.status == "FAILED" and "Z_NAO_EXISTE" in L.msg(exe), L.msg(exe))
    exe = L.run(artifactId="IF_Nao_Existe")
    L.check("m04", "iFlow inexistente: FAILED com o ID", exe.status == "FAILED" and "IF_Nao_Existe" in L.msg(exe), L.msg(exe))
    exe = L.run(version="Draft")
    L.check("m04", "versão inválida: FAILED", exe.status == "FAILED" and "Versão" in L.msg(exe), L.msg(exe))
    L.check("m04", "nada exportado", not L.exports())


def m05_export_falha(L):
    L.setup({"cas.export_result": "FAILED"})
    exe = L.run()
    L.check("m05", "FAILED com a mensagem do Content Agent", exe.status == "FAILED" and "Destination CloudIntegration" in L.msg(exe), L.msg(exe))
    L.check("m05", "nada importado", not L.imports_ok())


def m06_request_demora_na_fila(L):
    L.setup({"cas.forward_delay": 3})
    exe = L.run()
    L.check("m06", "autoRetry do import segura a espera", exe.status == "FINISHED", L.msg(exe))
    L.check("m06", "importada uma única vez", len(L.imports_ok()) == 1)


def m07_config_sem_id_ainda(L):
    L.setup({"cas.config_delay_polls": 2})
    exe = L.run()
    L.check("m07", "repetição espera o transportRequestID", exe.status == "FINISHED", L.msg(exe))


def m08_import_com_erro(L):
    L.setup({"ctms.import_result": "error"})
    exe = L.run()
    L.check("m08", "FAILED com status do import e ação", exe.status == "FAILED" and "status error" in L.msg(exe), L.msg(exe))
    L.check("m08", "sem deploy", not [x for x in L.reqs("cpiqas") if x["method"] == "POST"])


def m09_iflow_em_error_em_qas(L):
    L.setup()
    e = L.engine
    orig = e.provided.http

    def http(inp):
        out = orig(inp)
        if "DeployIntegrationDesigntimeArtifact" in inp["url"]:
            ctl("/_lab/set", {"cpiqas.runtime.IF_Pedidos_SAP.broken": True})
        return out
    e.provided.http = http
    exe = L.run()
    e.provided.http = orig
    L.check("m09", "FAILED apontando ERROR em QAS", exe.status == "FAILED" and "ERROR" in L.msg(exe), L.msg(exe))


def m10_mesma_versao_ja_em_qas(L):
    L.setup({"cpiqas.deploy_404_polls": 2})
    ctl("/_lab/set", {"cpiqas.runtime": {"IF_Pedidos_SAP": {"Version": "1.0.3", "Status": "STARTED",
                                                            "DeployedOn": int(time.time() * 1000) - 86400000}}})
    exe = L.run()
    gets = [x for x in L.reqs("cpiqas") if x["method"] == "GET"]
    L.check("m10", "não aceita o deploy de ontem: espera o novo", exe.status == "FINISHED" and len(gets) >= 3, (L.msg(exe), len(gets)))


def m11_erro_passageiro_e_sem_permissao(L):
    L.setup()
    L.fault("cas", "POST", "/v1/contentResources/export", 503, 2)
    exe = L.run()
    L.check("m11", "503 passageiro: tenta de novo e termina", exe.status == "FINISHED" and len([x for x in L.exports() if x["status"] == 200]) == 1, L.msg(exe))
    L.setup({"xsuaa.clients.sb-cas-lab.scopes": ["Read"]})
    exe = L.run()
    L.check("m11", "key sem scope export: FAILED com HTTP 403", exe.status == "FAILED" and "403" in L.msg(exe), L.msg(exe))


def m12_retomar_do_import(L):
    # import falha (cTMS fora do ar); o operador corrige e roda de novo a partir do import, com o trId
    L.setup()
    L.fault("ctms", "POST", "/transportRequests/import", 500, 99)
    exe = L.run()
    L.check("m12", "falhou no import", exe.status == "FAILED" and "import" in L.msg(exe).lower(), L.msg(exe))
    st = L.state()
    tr = [q for q in st["ctms"]["queues"]["2"]] + [p["tr"] for p in st["cas"]["pending_trs"]]
    tr_id = str(tr[0]["id"]) if tr else ""
    st["faults"] = []
    ctl("/_lab/set", {"faults": []})
    exe2 = L.run(resumeFrom="IMPORT", trId=tr_id)
    L.check("m12", "retomada do IMPORT termina sem novo export", exe2.status == "FINISHED" and len(L.exports()) == 1, L.msg(exe2))


def m13_so_deploy(L):
    L.setup()
    ctl("/_lab/set", {"cpiqas.designtime": {"IF_Pedidos_SAP": {"version": "1.0.3", "package": "Z_PEDIDOS", "broken": False}}})
    exe = L.run(resumeFrom="DEPLOY")
    L.check("m13", "resumeFrom=DEPLOY: só deploy e checagem", exe.status == "FINISHED" and not L.reqs("cas") and not L.reqs("ctms"), L.msg(exe))


def m14_tenant_com_muitos_pacotes(L):
    # como no tenant real: a lista inteira do Content Agent passa de 128 KiB
    L.setup({"cas.extra_packages": 250})
    body = L.engine.provided.http({"url": "http://127.0.0.1:18085/v1/contentResources", "method": "GET", "headers": "{}",
                                   "clientId": "sb-cas-lab", "clientSecret": "cas-secret",
                                   "tokenUrl": "http://127.0.0.1:18081/oauth/token"})["body"]
    L.check("m14", "a lista do simulador passa de 128 KiB", len(body.encode()) > 131072, len(body))
    exe = L.run()
    L.check("m14", "só o pacote pedido vai para o script, e o transporte termina", exe.status == "FINISHED", L.msg(exe))


def m15_pacote_pelo_nome_e_diagnostico(L):
    L.setup({"cas.extra_packages": 5})
    exe = L.run(packageId="Pacote extra 3 com um nome razoavelmente longo", artifactId="IF_EXTRA_003_02", version="1.0.2")
    body = json.loads(L.exports()[0]["body"]) if L.exports() else {}
    # os pacotes extras do simulador existem só na listagem; basta conferir o corpo do export
    L.check("m15", "pacote informado pelo nome é achado e o export usa o ID técnico",
            body.get("contentResources", [{}])[0].get("id") == "Z_EXTRA_003", (L.msg(exe), body))
    exe = L.run(packageId="extra_00")
    m = L.msg(exe)
    L.check("m15", "pacote errado: a mensagem lista os campos da resposta e os pacotes parecidos",
            exe.status == "FAILED" and "contentResources" in m and "Z_EXTRA_000" in m and "Parecidos" in m, m)
    L.setup({"cas.cpi_enabled": False})
    m = L.msg(L.run())
    L.check("m15", "lista vazia: a mensagem aponta o tipo Cloud Integration", "0 pacote(s)" in m and "Cloud Integration" in m, m)


def m16_rotulos_do_tenant_real(L):
    # o tenant do Bradesco devolveu subType "package" para o TesteJP (execução de 17/12)
    L.setup({"cas.subtype_label": "package", "cas.type_label": "Cloud Integration"})
    exe = L.run()
    body = json.loads(L.exports()[0]["body"]) if L.exports() else {}
    L.check("m16", "subType 'package' e tipo com espaço: o pacote é achado e vai até o fim", exe.status == "FINISHED", L.msg(exe))
    L.check("m16", "type e subType vão exatamente como a listagem devolveu (o tenant recusa CloudIntegration)",
            body.get("contentResources", [{}])[0].get("subType") == "package"
            and body["contentResources"][0].get("type") == "Cloud Integration", body)
    exe = L.run(artifactId="IFLOW_QUE_NAO_EXISTE")
    m = L.msg(exe)
    L.check("m16", "iFlow errado: a mensagem lista os componentes do pacote", exe.status == "FAILED" and "componente(s)" in m, m)


def m17_componente_com_guid(L):
    # tenant real (execução de 17/12): componente com id GUID, tipo "IFlow" e o ID do iFlow no nome
    L.setup({"cas.subtype_label": "package", "cas.guid_component_ids": True, "cas.component_type": "IFlow"})
    exe = L.run()
    body = json.loads(L.exports()[0]["body"]) if L.exports() else {}
    cp = body.get("contentResources", [{}])[0].get("components", [{}])[0]
    L.check("m17", "iFlow achado pelo nome quando o id é GUID, e vai até o deploy", exe.status == "FINISHED", L.msg(exe))
    L.check("m17", "o export manda o GUID do componente (não o ID do CPI)", len(cp.get("id", "")) == 32 and cp.get("type") == "IFlow", cp)


def m18_variantes_do_export(L):
    L.setup()
    L.run(exportVariant="NAME")
    b = json.loads(L.exports()[-1]["body"]) if L.exports() else {}
    L.check("m18", "NAME: o id do componente vai como o ID do CPI", b.get("contentResources", [{}])[0].get("components", [{}])[0].get("id") == BASE["artifactId"], b)
    L.setup()
    L.run(exportVariant="PACKAGE")
    b = json.loads(L.exports()[-1]["body"]) if L.exports() else {}
    L.check("m18", "PACKAGE: export do pacote sem a lista de componentes", "components" not in b.get("contentResources", [{}])[0], b)


def m19_import_demora(L):
    # tenant real (18/12): o import fica "running" por um tempo; o WaitImport precisa esperar, não falhar
    L.setup({"ctms.import_polls": 4})
    exe = L.run()
    L.check("m19", "import em running por várias consultas: espera e vai até o deploy", exe.status == "FINISHED", L.msg(exe))


def m20_nomes_de_tela(L):
    # o DS manda os nomes de tela; o catálogo acha os IDs técnicos (Content Agent no export, CPI de QAS no deploy)
    L.setup({"cas.display_names": {"Z_PEDIDOS": "Pedidos SAP", "IF_Pedidos_SAP": "Integração de Pedidos - SAP"}})
    exe = L.run(packageId="Pedidos SAP", artifactId="integracao de pedidos -  SAP")
    from emulator import evaluate
    out = evaluate(L.engine.commands[CMD]["configuration"]["output"], exe.ctx) if exe.status == "FINISHED" else {}
    L.check("m20", "pacote e iFlow pelo nome de tela (sem acento, caixa e espaços diferentes): vai até o deploy",
            exe.status == "FINISHED" and out.get("iflowId") == "IF_Pedidos_SAP", (L.msg(exe), out))
    deploys = [x for x in L.reqs("cpiqas") if x["method"] == "POST"]
    L.check("m20", "o deploy usa o ID técnico", deploys and "IF_Pedidos_SAP" in deploys[-1]["path"] + str(deploys[-1].get("params", "")), deploys[-1:] )
    L.setup({"cas.display_names": {"IF_Pedidos_SAP": "Integração de Pedidos - SAP"}})
    exe = L.run(artifactId="Pedidos que não existe")
    L.check("m20", "nome que não existe: falha antes do export e lista os iFlows do pacote",
            exe.status == "FAILED" and "componente(s)" in L.msg(exe) and not L.exports(), L.msg(exe))


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    L = Lab()
    scen = [(n, f) for n, f in sorted(globals().items()) if n[:1] == "m" and n[1:3].isdigit() and callable(f)]
    for name, fn in scen:
        if only and only not in name:
            continue
        try:
            fn(L)
            L.common(name[:3])
        except Exception:
            import traceback
            L.failures.append("%s: EXCEÇÃO %s" % (name, traceback.format_exc()[-700:]))
    for f in L.failures:
        print("FALHOU", f)
    for k, v in L.notes.items():
        print("NOTA", k, "-", v)
    ran = len([n for n, _ in scen if not only or only in n])
    print("\nCenários: %d | conferências: %d | falhas: %d" % (ran, L.checks, len(L.failures)))
    sys.exit(1 if L.failures else 0)


if __name__ == "__main__":
    main()

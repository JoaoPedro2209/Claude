#!/usr/bin/env python3
"""
Gera cpitrnb-catalog.json (catálogo do Automation Pilot da Etapa B) a partir dos scripts em scripts/.
Rode de novo sempre que mudar um script: o Automation Pilot guarda o texto do script dentro do catálogo.
    python3 gen_catalog.py
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CAT = "cpitrnb-<<<TENANT_ID>>>"          # technical name: até 10 caracteres
TRANSIENT_HTTP = [408, 425, 429, 500, 502, 503, 504, -1]


def script(name):
    with open(os.path.join(HERE, "scripts", name), encoding="utf-8") as f:
        return f.read()


def case(expr, op, values, sem="OR"):
    return {"expression": expr, "operator": op, "semantic": sem, "values": [str(v) for v in values]}


def cond(*cases, sem="OR"):
    return {"semantic": sem, "cases": list(cases)}


def group(*conditions, sem="OR"):
    return {"semantic": sem, "conditions": list(conditions)}


def when_input_in(values):
    return group(cond(case("$(.execution.input.resumeFrom)", "EQUALS", values)))


def transient(alias):
    """Caso: o status HTTP do executor é passageiro (-1 = erro de rede)."""
    return case("$(.%s.output.status)" % alias, "EQUALS", TRANSIENT_HTTP)


def executor(alias, execute, inp, **kw):
    e = {"execute": execute, "alias": alias, "input": inp, "description": kw.get("description"),
         "progressMessage": kw.get("progress"), "initialDelay": None, "pause": None, "when": kw.get("when"),
         "validate": kw.get("validate"), "autoRetry": kw.get("autoRetry"), "repeat": kw.get("repeat"),
         "errorMessages": kw.get("errorMessages", []), "dryRun": None}
    if kw.get("initialDelay"):
        e["initialDelay"] = {"interval": kw["initialDelay"], "when": None}
    return e


def http(alias, cred, url, method="GET", body=None, **kw):
    inp = {"url": url, "method": method,
           "headers": "{\"Accept\": \"application/json\"%s}" % (", \"Content-Type\": \"application/json\"" if body else ""),
           "clientId": "$(.%s.clientId)" % cred, "clientSecret": "$(.%s.clientSecret)" % cred,
           "tokenUrl": "$(.%s.tokenUrl)" % cred, "timeout": "60"}
    if body is not None:
        inp["body"] = body
    return executor(alias, "http-sapcp:HttpRequest:1", inp, **kw)


def retry(alias, max_count=3, delay="30s", logic="FIXED", extra_status=()):
    c = cond(transient(alias))
    if extra_status:
        c["cases"].append(case("$(.%s.output.status)" % alias, "EQUALS", list(extra_status)))
    return {"maxCount": max_count, "delay": delay, "logic": logic, "applyOnValidation": True, "when": group(c)}


def status_is(alias, codes):
    return group(cond(case("$(.%s.output.status)" % alias, "EQUALS", codes)))


def http_error(alias, what, ok_codes):
    return [{"message": what + " (HTTP $(.%s.output.status)): $(.%s.output.body // \"\" | tostring | .[0:300])" % (alias, alias),
             "when": group(cond(case("$(.%s.output.status)" % alias, "NOT_EQUALS", ok_codes, sem="AND")))}]


def snow_update(alias, status, note, fields="{}", when=None):
    return executor(alias, CAT + ":SnowUpdate:1",
                    {"sysId": "$(.execution.input.ticketSysId)", "status": status, "note": note, "fields": fields},
                    when=when, progress="Atualizando o chamado: " + (status or "nota"))


# Só o pacote pedido vai para o script: a lista inteira do Content Agent estoura o limite de tamanho
# de variável de ambiente do executor ("Argument list too long", código 126).
# Aceita o ID técnico ou o nome do pacote; o corpo do export sempre usa o ID técnico devolvido.
ONLY_PACKAGE = (".GetResources.output.body | toObject | (.contentResources // []) | "
                "filter(.id == $.execution.input.packageId or .name == $.execution.input.packageId)")
# Resumo para o diagnóstico quando o pacote não é achado: campos da resposta e [id, nome, tipo] de cada pacote.
PKG_SUMMARY = ".GetResources.output.body | toObject | (.contentResources // []) | map([.id, .name, .type, .subType])"
TOP_KEYS = ".GetResources.output.body | toObject | keys"


def env_json(mapping):
    """O Automation Pilot só aceita texto nos inputs dos executores: o environment vai como JSON em texto."""
    return json.dumps({k: "$(%s | toEscapedJson)" % v for k, v in mapping.items()}, ensure_ascii=False)


def input_key(desc, required=True, sensitive=False, default=None, allowed=None):
    k = {"type": "string", "sensitive": sensitive, "required": required, "description": desc}
    if default is not None:
        k["defaultValue"] = default
    if allowed:
        k["allowedValues"] = allowed
    return k


def catalog_input(name, desc, keys, values):
    return {"id": "%s:%s:1" % (CAT, name), "name": name, "description": desc, "catalog": CAT, "owner": None,
            "version": 1, "keys": keys, "values": values, "tags": {}}


def key(desc, sensitive=False):
    return {"type": "string", "sensitive": sensitive, "description": desc}


inputs = [
    catalog_input("ApCas", "Content Agent de DEV: service key da instância plano application, role Export", {
        "url": key("Campo url da service key (sem / no fim)"), "tokenUrl": key("<uaa.url>/oauth/token"),
        "clientId": key("uaa.clientid"), "clientSecret": key("uaa.clientsecret", True),
        "sourceNode": key("Nome do nó de origem no cTMS (ex.: DEV)"),
        "transportUser": key("Usuário que aparece como autor da request no cTMS (opcional)")},
        {"url": "https://<subdominio-dev>.<host-content-agent>", "tokenUrl": "", "clientId": "", "clientSecret": "",
         "sourceNode": "DEV", "transportUser": ""}),
    catalog_input("ApTms", "Cloud Transport Management: service key do plano standard", {
        "uri": key("Campo uri da service key"), "tokenUrl": key("<uaa.url>/oauth/token"),
        "clientId": key("uaa.clientid"), "clientSecret": key("uaa.clientsecret", True),
        "qasNodeId": key("ID numérico do nó de QAS"), "namedUser": key("Usuário registrado como autor do import")},
        {"uri": "https://<subdominio-tms>.ts.cfapps.br10.hana.ondemand.com", "tokenUrl": "", "clientId": "",
         "clientSecret": "", "qasNodeId": "", "namedUser": "automation-pilot"}),
    catalog_input("ApCpiQas", "Process Integration Runtime plano api do QAS (WorkspaceArtifactsDeploy, MonitoringDataRead)", {
        "apiUrl": key("Campo url da service key"), "tokenUrl": key("Campo tokenurl"),
        "clientId": key("clientid"), "clientSecret": key("clientsecret", True)},
        {"apiUrl": "https://<tenant-qas>.it-cpi<nnn>.cfapps.br10.hana.ondemand.com", "tokenUrl": "", "clientId": "",
         "clientSecret": ""}),
    catalog_input("ApSnow", "ServiceNow: cliente OAuth com JWT assinado por certificado", {
        "url": key("https://<instancia>.service-now.com"), "table": key("Tabela do chamado"),
        "clientId": key("Client ID do OAuth API endpoint for external clients"),
        "clientSecret": key("Client secret", True), "jwtKid": key("kid cadastrado no JWT Verifier Map"),
        "jwtSub": key("Usuário de integração (valor do User Field)"),
        "privateKeyB64": key("Chave privada PEM codificada em base64, numa linha só", True)},
        {"url": "https://<instancia>.service-now.com", "table": "sc_req_item", "clientId": "", "clientSecret": "",
         "jwtKid": "", "jwtSub": "svc_cpi_transport", "privateKeyB64": ""}),
]

V = lambda alias, name: {"alias": alias, "valueFrom": {"inputReference": "%s:%s:1" % (CAT, name), "inputKey": None}}

# ------------------------------------------------------------------ SnowUpdate
snow_cmd = {
    "id": CAT + ":SnowUpdate:1", "name": "SnowUpdate", "catalog": CAT, "version": 1,
    "description": "Grava estado, nota e campos u_cpi_* num chamado do ServiceNow (token por JWT RS256) e confere a gravação.",
    "inputKeys": {"sysId": input_key("sys_id do chamado"),
                  "status": input_key("Novo estado (vazio = só nota)", required=False, default=""),
                  "note": input_key("Texto da work note", required=False, default=""),
                  "fields": input_key("Campos extras em JSON", required=False, default="{}")},
    "outputKeys": {"ok": {"type": "string", "sensitive": False, "description": "true quando gravou"}},
    "configuration": {
        "values": [V("snow", "ApSnow")],
        "output": {"ok": "$(.Write.output.result | last | toObject | .ok | tostring)"},
        "executors": [executor("Write", "scripts-sapcp:ExecuteNodeJsScript:1", {
            "script": script("snow-update.js"),
            "environment": env_json({"SNOW_URL": ".snow.url", "SNOW_TABLE": ".snow.table",
                                     "SNOW_CLIENT_ID": ".snow.clientId", "SNOW_JWT_KID": ".snow.jwtKid",
                                     "SNOW_JWT_SUB": ".snow.jwtSub", "SYS_ID": ".execution.input.sysId",
                                     "STATUS": ".execution.input.status", "NOTE": ".execution.input.note",
                                     "FIELDS": ".execution.input.fields"}),
            "stdin": "$(.snow.clientSecret)\n$(.snow.privateKeyB64)",
            # 1 e 75 também "dão certo" para o comando não falhar sem output: quem decide é a validação
            "successExitCodes": "[\"0\", \"1\", \"75\"]", "timeout": "90"},
            progress="Gravando no ServiceNow",
            validate=group(cond(case("$(.Write.output.exitCode)", "EQUALS", ["0"]))),
            autoRetry={"maxCount": 3, "delay": "30s", "logic": "INCREMENTAL", "applyOnValidation": True,
                       "when": group(cond(case("$(.Write.output.exitCode)", "EQUALS", ["75"])))},
            errorMessages=[{"message": "$(.Write.output.result | last | toObject | .message)",
                            "when": group(cond(case("$(.Write.output.exitCode)", "NOT_EQUALS", ["0"])))}])],
        "listeners": []},
    "tags": {"scenario": "cpi-etapa-b"}}

# ------------------------------------------------------------------ TransportTicket
TR_ID = "((.GetTr.output.body // \"{}\" | toObject | .transportRequestID) // .execution.input.trId)"
ACTION_ID = "(.StartImport.output.body // \"{}\" | toObject | .actionId // \"\" | tostring)"
EXPORT, IMPORT, DEPLOY = ["EXPORT"], ["EXPORT", "IMPORT"], ["EXPORT", "IMPORT", "DEPLOY"]
RUNTIME = "(.WaitDeploy.output.body // \"{}\" | toObject | .d // {})"
DONE_IMPORT = ["succeeded", "warning", "su", "wa"]
END_IMPORT = DONE_IMPORT + ["error", "fatal", "er", "fa"]

execs = [
    # primeira gravação ANTES de qualquer efeito colateral: se o token ou as colunas do ServiceNow
    # estiverem com problema, a execução para aqui, sem exportar nada
    # já grava EXPORTING: assim a coluna de estado também é testada antes do export
    snow_update("MarkStart", "EXPORTING",
                "Automation Pilot começou a execução $(.execution.metadata.executionId) (início em $(.execution.input.resumeFrom)).",
                when=when_input_in(EXPORT)),
    http("GetResources", "cas", "$(.cas.url)/v1/contentResources", when=when_input_in(EXPORT),
         progress="Lendo pacotes do Content Agent de DEV", validate=status_is("GetResources", [200]),
         autoRetry=retry("GetResources"), errorMessages=http_error("GetResources", "Content Agent recusou a leitura dos pacotes", [200])),
    executor("BuildExport", "scripts-sapcp:ExecuteNodeJsScript:1", {
        "script": script("build-export.js"),
        "environment": env_json({"RESOURCES": ONLY_PACKAGE, "PKG_SUMMARY": PKG_SUMMARY, "TOP_KEYS": TOP_KEYS, "TICKET": ".execution.input.ticketNumber",
                                 "PACKAGE_ID": ".execution.input.packageId", "ARTIFACT_ID": ".execution.input.artifactId",
                                 "VERSION": ".execution.input.version", "SOURCE_NODE": ".cas.sourceNode",
                                 "TRANSPORT_USER": ".cas.transportUser", "CHECK_VERSION": ".execution.input.checkVersion"}),
        "timeout": "30"},
        when=when_input_in(EXPORT), progress="Conferindo pacote, iFlow e versão em DEV",
        validate=group(cond(case("$(.BuildExport.output.result | last | toObject | .ok)", "EQUALS", ["true"]))),
        errorMessages=[{"message": "$(.BuildExport.output.result | last | toObject | .message)",
                        "when": group(cond(case("$(.BuildExport.output.result | last | toObject | .ok)", "NOT_EQUALS", ["true"])))}]),
    http("Export", "cas", "$(.cas.url)/v1/contentResources/export", "POST",
         "$(.BuildExport.output.result | last | toObject | .body)", when=when_input_in(EXPORT),
         progress="Exportando o iFlow para o cTMS", validate=status_is("Export", [200, 201, 202]),
         autoRetry=retry("Export"), errorMessages=[{"message": "Content Agent recusou o export (HTTP $(.Export.output.status)): $(.Export.output.body // \"\" | toString) Corpo enviado: $(.BuildExport.output.result | last | toObject | .body)",
                        "when": http_error("Export", "", [200, 201, 202])[0]["when"]}]),
    snow_update("MarkExporting", "",
                "Export do iFlow $(.execution.input.artifactId) criado no Content Agent (activityId $(.Export.output.body | toObject | .activityId)). Execução do Automation Pilot $(.execution.metadata.executionId).",
                "$({u_cpi_operation_id: (.Export.output.body | toObject | .activityId | tostring)} | tojson)",
                when=when_input_in(EXPORT)),
    http("WaitExport", "cas", "$(.cas.url)/v1/operations/$(.Export.output.body | toObject | .activityId | tostring | @uri)",
         when=when_input_in(EXPORT), initialDelay="15s", progress="Aguardando o export",
         repeat={"maxCount": 30, "delay": "30s", "failOnMaxCount": True, "until": group(cond(case(
             "$(.WaitExport.output.body | toObject | .state // \"\" | ascii_upcase)", "EQUALS",
             ["FINISHED", "FAILED", "ERROR", "ABORTED", "CANCELLED"])))},
         validate=group(cond(case("$(.WaitExport.output.body | toObject | .state // \"\" | ascii_upcase)", "NOT_EQUALS",
                                  ["FAILED", "ERROR", "ABORTED", "CANCELLED"], sem="AND"))),
         autoRetry=retry("WaitExport"),
         errorMessages=[{"message": "O export falhou no Content Agent (state $(.WaitExport.output.body | toObject | .state)): $(.WaitExport.output.body | toObject | [.messages] | flatten | map(select(. != null) | .text) | join(\" | \"))",
                         "when": group(cond(case("$(.WaitExport.output.body | toObject | .state // \"\" | ascii_upcase)", "EQUALS", ["FAILED", "ERROR", "ABORTED", "CANCELLED"])))},
                        {"message": "O export não terminou em 15 minutos (state $(.WaitExport.output.body | toObject | .state))",
                         "when": group(cond(case("$(.WaitExport.output.body | toObject | .state // \"\" | ascii_upcase)", "NOT_EQUALS", ["FINISHED"])))}]),
    http("GetTr", "cas", "$(.cas.url)/v1/operations/$(.Export.output.body | toObject | .activityId | tostring | @uri)/config",
         when=when_input_in(EXPORT), progress="Lendo o ID da transport request",
         repeat={"maxCount": 10, "delay": "15s", "failOnMaxCount": True, "until": group(cond(case(
             "$(.GetTr.output.body // \"{}\" | toObject | .transportRequestID // \"\" | tostring)", "NOT_EQUALS", [""])))},
         autoRetry=retry("GetTr"),
         errorMessages=[{"message": "O export terminou, mas o Content Agent não devolveu o transportRequestID",
                         "when": group(cond(case("$(.GetTr.output.body // \"{}\" | toObject | .transportRequestID // \"\" | tostring)", "EQUALS", [""])))}]),
    snow_update("MarkImporting", "IMPORTING",
                "Export concluído. Importando a request $(%s) no nó de QAS." % TR_ID,
                "$({u_cpi_tr_id: (%s | tostring)} | tojson)" % TR_ID, when=when_input_in(IMPORT)),
    http("StartImport", "tms", "$(.tms.uri)/v2/nodes/$(.tms.qasNodeId)/transportRequests/import", "POST",
         "$({namedUser: .tms.namedUser, transportRequests: [(%s | tonumber)]} | tojson)" % TR_ID,
         when=when_input_in(IMPORT), progress="Import por ID no cTMS",
         validate=status_is("StartImport", [200, 201, 202]),
         # 400/404/409/423: a request pode ainda não ter chegado na fila de QAS
         autoRetry=retry("StartImport", max_count=6, logic="INCREMENTAL", extra_status=[400, 404, 409, 423]),
         errorMessages=http_error("StartImport", "cTMS recusou o import da request $(%s)" % TR_ID, [200, 201, 202])),
    http("WaitImport", "tms", "$(.tms.uri)/v2/actions/$(%s)" % ACTION_ID, when=when_input_in(IMPORT),
         initialDelay="15s", progress="Aguardando o import",
         repeat={"maxCount": 30, "delay": "30s", "failOnMaxCount": True, "until": group(cond(case(
             "$(.WaitImport.output.body | toObject | .status // \"\" | ascii_downcase)", "EQUALS", END_IMPORT)))},
         validate=group(cond(case("$(.WaitImport.output.body | toObject | .status // \"\" | ascii_downcase)", "NOT_EQUALS",
                                  [v for v in END_IMPORT if v not in DONE_IMPORT], sem="AND"))),
         autoRetry=retry("WaitImport"),
         errorMessages=[{"message": "Import terminou com status $(.WaitImport.output.body | toObject | .status) no cTMS. Veja o log da ação (actionId no output da execução).",
                         "when": group(cond(case("$(.WaitImport.output.body | toObject | .status // \"\" | ascii_downcase)", "NOT_EQUALS", DONE_IMPORT, sem="AND")))}]),
    snow_update("MarkDeploying", "DEPLOYING", "Deploy do iFlow $(.execution.input.artifactId) disparado em QAS.",
                "$({u_cpi_action_id: %s} | tojson)" % ACTION_ID),
    executor("DeployClock", "scripts-sapcp:ExecuteNodeJsScript:1", {"script": script("clock.js"), "timeout": "15"},
             progress="Marcando a hora do deploy"),
    http("Deploy", "qas", "$(.qas.apiUrl)/api/v1/DeployIntegrationDesigntimeArtifact?Id=%27$(.execution.input.artifactId | @uri)%27&Version=%27active%27",
         "POST", "", progress="Deploy em QAS", validate=status_is("Deploy", [200, 201, 202]),
         autoRetry=retry("Deploy"), errorMessages=http_error("Deploy", "O CPI QAS recusou o deploy", [200, 201, 202])),
    http("WaitDeploy", "qas", "$(.qas.apiUrl)/api/v1/IntegrationRuntimeArtifacts(%27$(.execution.input.artifactId | @uri)%27)",
         initialDelay="15s", progress="Aguardando o iFlow subir em QAS",
         repeat={"maxCount": 20, "delay": "30s", "failOnMaxCount": True, "until": group(
             cond(case("$(%s | .Status // \"\")" % RUNTIME, "EQUALS", ["STARTED", "ERROR"])),
             cond(case("$(((%s | .DeployedOn // \"\") >= (.DeployClock.output.result | last | toObject | .since)) | tostring)" % RUNTIME, "EQUALS", ["true"])),
             sem="AND")},
         validate=group(
             cond(case("$(%s | .Status // \"\")" % RUNTIME, "NOT_EQUALS", ["STARTED", "ERROR"], sem="AND")),
             cond(case("$(((%s | .DeployedOn // \"\") >= (.DeployClock.output.result | last | toObject | .since)) | tostring)" % RUNTIME, "NOT_EQUALS", ["true"])),
             cond(case("$(%s | .Status // \"\")" % RUNTIME, "EQUALS", ["STARTED"]),
                  case("$(((%s | .DeployedOn // \"\") >= (.DeployClock.output.result | last | toObject | .since)) | tostring)" % RUNTIME, "EQUALS", ["true"]),
                  case("$((((%s | .Version // \"\") == .execution.input.version) or (.execution.input.version == \"active\")) | tostring)" % RUNTIME,
                       "EQUALS", ["true"]), sem="AND")),
         autoRetry=retry("WaitDeploy"),
         errorMessages=[{"message": "O iFlow $(.execution.input.artifactId) ficou em ERROR em QAS. Veja o erro em Monitor > Manage Integration Content no QAS.",
                         "when": group(cond(case("$(%s | .Status // \"\")" % RUNTIME, "EQUALS", ["ERROR"])))},
                        {"message": "Em QAS subiu a versão $(%s | .Version), mas o chamado pede $(.execution.input.version). Confira a versão salva em DEV." % RUNTIME,
                         "when": group(cond(case("$(%s | .Status // \"\")" % RUNTIME, "EQUALS", ["STARTED"])),
                                       cond(case("$(%s | .Version // \"\")" % RUNTIME, "NOT_EQUALS", ["$(.execution.input.version)"]),
                                            case("$(.execution.input.version)", "NOT_EQUALS", ["active"]), sem="AND"),
                                       cond(case("$(((%s | .DeployedOn // \"\") >= (.DeployClock.output.result | last | toObject | .since)) | tostring)" % RUNTIME, "EQUALS", ["true"])),
                                       sem="AND")},
                        {"message": "O iFlow não chegou a STARTED em 10 minutos (status $(%s | .Status // \"desconhecido\"))." % RUNTIME,
                         "when": group(cond(case("$(%s | .Status // \"\")" % RUNTIME, "NOT_EQUALS", ["STARTED", "ERROR"], sem="AND")))}]),
    snow_update("MarkSuccess", "SUCCESS",
                "iFlow $(.execution.input.artifactId) versão $(%s | .Version) em QAS com status STARTED." % RUNTIME),
]

fail_note = ("Execução $(.execution.metadata.executionId) do Automation Pilot %s: "
             "$(.execution.error.message // .execution.error.originalMessage // \"sem mensagem\")")
main_cmd = {
    "id": CAT + ":TransportTicket:1", "name": "TransportTicket", "catalog": CAT, "version": 1,
    "description": "Etapa B por chamado: export pelo Content Agent, import por ID no cTMS, deploy em QAS e retorno ao ServiceNow. Disparado pelo ServiceNow.",
    "inputKeys": {
        "ticketSysId": input_key("sys_id do chamado"), "ticketNumber": input_key("Número do chamado (RITM...)"),
        "artifactId": input_key("ID técnico do iFlow"), "version": input_key("Versão salva em DEV, ou active"),
        "packageId": input_key("ID técnico do pacote"),
        "checkVersion": input_key("Conferir a versão em DEV antes de exportar", required=False, default="true",
                                  allowed=["true", "false"]),
        "resumeFrom": input_key("Para o operador: retomar a partir de um ponto", required=False, default="EXPORT",
                                allowed=["EXPORT", "IMPORT", "DEPLOY"]),
        "trId": input_key("Para o operador: ID da request já exportada (resumeFrom = IMPORT)", required=False, default="")},
    "outputKeys": {"trId": {"type": "string", "sensitive": False, "description": "Request importada"},
                   "runtimeStatus": {"type": "string", "sensitive": False, "description": "Status em QAS"}},
    "configuration": {
        "values": [V("cas", "ApCas"), V("tms", "ApTms"), V("qas", "ApCpiQas"), V("snow", "ApSnow")],
        "output": {"trId": "$(%s | tostring)" % TR_ID, "runtimeStatus": "$(%s | .Status // \"\")" % RUNTIME},
        "executors": execs,
        "listeners": [
            {"status": "FAILED", "execute": CAT + ":SnowUpdate:1", "when": None,
             "input": {"sysId": "$(.execution.input.ticketSysId)", "status": "FAILED", "fields": "{}",
                       "note": fail_note % "falhou"}},
            {"status": "ABORTED", "execute": CAT + ":SnowUpdate:1", "when": None,
             "input": {"sysId": "$(.execution.input.ticketSysId)", "status": "FAILED", "fields": "{}",
                       "note": "Execução $(.execution.metadata.executionId) do Automation Pilot foi abortada no passo $(.execution.metadata.currentExecutorPath // \"?\"). Confira no cTMS e no QAS até onde chegou antes de retomar."}}]},
    "tags": {"scenario": "cpi-etapa-b"}}

catalog = {"id": CAT, "technicalName": "cpitrnb", "name": "CPI Transporte Etapa B",
           "description": "Etapa B do transporte de iFlows DEV -> QAS disparada pelo ServiceNow: Content Agent, cTMS, deploy e retorno ao chamado.",
           "owner": "<<<TENANT_ID>>>", "inputs": inputs, "commands": [snow_cmd, main_cmd]}

assert len(catalog["technicalName"]) <= 10
for c in catalog["commands"]:
    for e in c["configuration"]["executors"]:
        for k, v in e["input"].items():
            assert isinstance(v, str), "input %s.%s precisa ser texto" % (e["alias"], k)
        for m in e["errorMessages"]:
            assert len(m["message"]) <= 256, "errorMessage de %s com %d caracteres (máx. 256)" % (e["alias"], len(m["message"]))
        assert len(e["progressMessage"] or "") <= 256, e["alias"]
for c in catalog["commands"]:
    for e in c["configuration"]["executors"]:
        assert len(e["alias"]) <= 32
        for k in ("initialDelay",):
            if e[k]:
                assert e[k]["interval"] in ("5s", "10s", "15s", "30s", "1m", "2m", "3m")
        for k in ("autoRetry", "repeat"):
            if e[k]:
                assert e[k]["delay"] in ("5s", "10s", "15s", "30s", "1m", "2m", "3m"), e["alias"]

with open(os.path.join(HERE, "cpitrnb-catalog.json"), "w", encoding="utf-8") as f:
    json.dump(catalog, f, ensure_ascii=False, indent=2)
print("cpitrnb-catalog.json gerado:", len(catalog["commands"]), "comandos,", len(execs), "executores no principal")

#!/usr/bin/env python3
"""
Gera cpiman-catalog.json: transporte de UM iFlow de DEV para QAS, disparado à mão no Automation Pilot,
sem ServiceNow. Mesmo fluxo da Etapa B (etapa-b/), sem as gravações no chamado:

  GetResources -> BuildExport -> Export -> WaitExport -> GetTr -> StartImport -> WaitImport -> Deploy -> WaitDeploy

Só usa funções de expressão listadas em "Supported Expression Elements" do SAP Help
(toObject, toString, toNumber, toUrlEncoded, toEscapedJson, ascii_upcase/ascii_downcase, last,
//, ltrimstr, rtrimstr, map, select, join, flatten).

Rode de novo sempre que mudar o script: o Automation Pilot guarda o texto do script dentro do catálogo.
    python3 gen_manual.py
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
TECH = "cpiman"                         # technical name: até 10 caracteres
CAT = TECH + "-<<<TENANT_ID>>>"
TRANSIENT_HTTP = [408, 425, 429, 500, 502, 503, 504, -1]
DELAYS = ("5s", "10s", "15s", "30s", "1m", "2m", "3m")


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
    c = cond(case("$(.%s.output.status)" % alias, "EQUALS", TRANSIENT_HTTP))
    if extra_status:
        c["cases"].append(case("$(.%s.output.status)" % alias, "EQUALS", list(extra_status)))
    return {"maxCount": max_count, "delay": delay, "logic": logic, "applyOnValidation": True, "when": group(c)}


def status_is(alias, codes):
    return group(cond(case("$(.%s.output.status)" % alias, "EQUALS", codes)))


def http_error(alias, what, ok_codes):
    return [{"message": what + " (HTTP $(.%s.output.status)): $(.%s.output.body // \"\" | toString)" % (alias, alias),
             "when": group(cond(case("$(.%s.output.status)" % alias, "NOT_EQUALS", ok_codes, sem="AND")))}]


def input_key(desc, required=True, default=None, allowed=None):
    k = {"type": "string", "sensitive": False, "required": required, "description": desc}
    if default is not None:
        k["defaultValue"] = default
    if allowed:
        k["allowedValues"] = allowed
    return k


# Só o pacote pedido vai para o script: a lista inteira do Content Agent estoura o limite de tamanho
# de variável de ambiente do executor ("Argument list too long", código 126).
# Aceita o ID técnico ou o nome do pacote; o corpo do export sempre usa o ID técnico devolvido.
ONLY_PACKAGE = (".GetResources.output.body | toObject | (.contentResources // []) | "
                "filter(.id == $.execution.input.packageId or .name == $.execution.input.packageId)")
# Resumo para o diagnóstico quando o pacote não é achado: campos da resposta e [id, nome, tipo] de cada pacote.
PKG_SUMMARY = ".GetResources.output.body | toObject | (.contentResources // []) | map([.id, .name, .type, .subType])"
TOP_KEYS = ".GetResources.output.body | toObject | keys"


def env_json(mapping):
    """O Automation Pilot só aceita texto nos inputs dos executores: o environment vai como JSON em texto.
    Cada valor passa por toEscapedJson para que aspas e quebras de linha não quebrem esse JSON.
    Nada de aspas dentro da expressão: ela fica dentro de um texto JSON e as aspas viriam escapadas."""
    return json.dumps({k: "$(%s | toEscapedJson)" % v for k, v in mapping.items()}, ensure_ascii=False)


def key(desc, sensitive=False):
    return {"type": "string", "sensitive": sensitive, "description": desc}


def catalog_input(name, desc, keys, values):
    return {"id": "%s:%s:1" % (CAT, name), "name": name, "description": desc, "catalog": CAT, "owner": None,
            "version": 1, "keys": keys, "values": values, "tags": {}}


# Os campos de acesso têm os mesmos nomes dos inputs do catálogo cpitrans (CasCredentials,
# CtmsCredentials, CpiQasCredentials): dá para copiar os valores de lá.
inputs = [
    catalog_input("ManCas", "Content Agent de DEV: service key da instância plano application (role Export)", {
        "url": key("Campo url da service key (sem / no fim)"), "tokenUrl": key("<uaa.url>/oauth/token"),
        "clientId": key("uaa.clientid"), "clientSecret": key("uaa.clientsecret", True),
        "sourceNode": key("Nome do nó de origem (DEV) no cTMS, exatamente como aparece no cTMS"),
        "transportUser": key("Usuário que aparece como autor da request no cTMS (opcional)")},
        {"url": "", "tokenUrl": "", "clientId": "", "clientSecret": "", "sourceNode": "DEV", "transportUser": ""}),
    catalog_input("ManTms", "Cloud Transport Management: service key do plano standard", {
        "uri": key("Campo uri da service key (sem / no fim)"), "tokenUrl": key("<uaa.url>/oauth/token"),
        "clientId": key("uaa.clientid"), "clientSecret": key("uaa.clientsecret", True),
        "qasNodeId": key("ID numérico do nó de QAS no cTMS"),
        "namedUser": key("Usuário registrado como autor do import")},
        {"uri": "", "tokenUrl": "", "clientId": "", "clientSecret": "", "qasNodeId": "", "namedUser": "automation-pilot"}),
    catalog_input("ManCpiQas", "Process Integration Runtime plano api do QAS (WorkspaceArtifactsDeploy, MonitoringDataRead)", {
        "apiUrl": key("Campo url da service key (sem / no fim)"), "tokenUrl": key("Campo tokenurl"),
        "clientId": key("clientid"), "clientSecret": key("clientsecret", True)},
        {"apiUrl": "", "tokenUrl": "", "clientId": "", "clientSecret": ""}),
]

V = lambda alias, name: {"alias": alias, "valueFrom": {"inputReference": "%s:%s:1" % (CAT, name), "inputKey": None}}

TR_ID = "((.GetTr.output.body // \"{}\" | toObject | .transportRequestID) // .execution.input.trId)"
ACTION_ID = "(.StartImport.output.body // \"{}\" | toObject | .actionId // \"\" | toString)"
ACTIVITY = "(.Export.output.body | toObject | .activityId | toString)"
EXPORT, IMPORT = ["EXPORT"], ["EXPORT", "IMPORT"]
RUNTIME = "(.WaitDeploy.output.body // \"{}\" | toObject | .d // {})"
DEPLOYED_ON = "(%s | .DeployedOn // \"/Date(0)/\" | ltrimstr(\"/Date(\") | rtrimstr(\")/\") | toNumber)" % RUNTIME
QAS_PKG = "(.PickPackage.output.result | last | toObject | .id)"
IFLOW_ID = "(.PickIflow.output.result | last | toObject | .id)"
DEPLOY_SINCE = "(.DeployClock.output.result | last | toObject | .since)"
# DeployedOn vem em ISO UTC sem "Z" no tenant real; comparação de texto com o "since" do DeployClock
FRESH = "$(((%s | .DeployedOn // \"\") >= %s) | toString)" % (RUNTIME, DEPLOY_SINCE)
VERSION_OK = "$((((%s | .Version // \"\") == .execution.input.version) or (.execution.input.version == \"active\")) | toString)" % RUNTIME
DONE_IMPORT = ["succeeded", "warning", "su", "wa"]
END_IMPORT = DONE_IMPORT + ["error", "fatal", "er", "fa"]
EXPORT_STATE = "$(.WaitExport.output.body | toObject | .state // \"\" | ascii_upcase)"
TR_TEXT = "$(.GetTr.output.body // \"{}\" | toObject | .transportRequestID // \"\" | toString)"

execs = [
    http("GetResources", "cas", "$(.cas.url)/v1/contentResources", when=when_input_in(EXPORT),
         progress="Lendo pacotes do Content Agent de DEV", validate=status_is("GetResources", [200]),
         autoRetry=retry("GetResources"),
         errorMessages=http_error("GetResources", "Content Agent recusou a leitura dos pacotes", [200])),
    executor("BuildExport", "scripts-sapcp:ExecuteNodeJsScript:1", {
        "script": script("build-export.js"),
        "environment": env_json({"RESOURCES": ONLY_PACKAGE, "PKG_SUMMARY": PKG_SUMMARY, "TOP_KEYS": TOP_KEYS, "DESCRIPTION": ".execution.input.description",
                                 "PACKAGE_ID": ".execution.input.packageId", "ARTIFACT_ID": ".execution.input.artifactId",
                                 "VERSION": ".execution.input.version", "SOURCE_NODE": ".cas.sourceNode",
                                 "TRANSPORT_USER": ".cas.transportUser", "CHECK_VERSION": ".execution.input.checkVersion",
                                 "EXPORT_VARIANT": ".execution.input.exportVariant"}),
        "timeout": "30"},
        when=when_input_in(EXPORT), progress="Conferindo pacote, iFlow e versão em DEV",
        validate=group(cond(case("$(.BuildExport.output.result | last | toObject | .ok | toString)", "EQUALS", ["true"]))),
        errorMessages=[{"message": "$(.BuildExport.output.result | last | toObject | .message)",
                        "when": group(cond(case("$(.BuildExport.output.result | last | toObject | .ok | toString)", "NOT_EQUALS", ["true"])))}]),
    http("Export", "cas", "$(.cas.url)/v1/contentResources/export", "POST",
         "$(.BuildExport.output.result | last | toObject | .body)", when=when_input_in(EXPORT),
         progress="Exportando o iFlow para o cTMS", validate=status_is("Export", [200, 201, 202]),
         autoRetry=retry("Export"), errorMessages=[{"message": "Content Agent recusou o export (HTTP $(.Export.output.status)): $(.Export.output.body // \"\" | toString) Corpo enviado: $(.BuildExport.output.result | last | toObject | .body)",
                        "when": http_error("Export", "", [200, 201, 202])[0]["when"]}]),
    http("WaitExport", "cas", "$(.cas.url)/v1/operations/$(%s | toUrlEncoded)" % ACTIVITY,
         when=when_input_in(EXPORT), initialDelay="15s", progress="Aguardando o export",
         repeat={"maxCount": 30, "delay": "30s", "failOnMaxCount": True, "until": group(cond(case(
             EXPORT_STATE, "EQUALS", ["FINISHED", "FAILED", "ERROR", "ABORTED", "CANCELLED"])))},
         # O Automation Pilot avalia o validate a cada repetição (visto no tenant em 18/12): estados
         # intermediários precisam passar, senão o passo falha na primeira consulta. Só estado final ruim reprova.
         validate=group(cond(case(EXPORT_STATE, "NOT_EQUALS", ["FAILED", "ERROR", "ABORTED", "CANCELLED"], sem="AND"))),
         autoRetry=retry("WaitExport"),
         errorMessages=[{"message": "O export falhou no Content Agent (state $(.WaitExport.output.body | toObject | .state)): $(.WaitExport.output.body | toObject | [.messages] | flatten | map(select(. != null) | .text) | join(\" | \"))",
                         "when": group(cond(case(EXPORT_STATE, "EQUALS", ["FAILED", "ERROR", "ABORTED", "CANCELLED"])))},
                        {"message": "O export não terminou em 15 minutos (state $(.WaitExport.output.body | toObject | .state)). Activity $(%s)." % ACTIVITY,
                         "when": group(cond(case(EXPORT_STATE, "NOT_EQUALS", ["FINISHED"])))}]),
    http("GetTr", "cas", "$(.cas.url)/v1/operations/$(%s | toUrlEncoded)/config" % ACTIVITY,
         when=when_input_in(EXPORT), progress="Lendo o ID da transport request",
         repeat={"maxCount": 10, "delay": "15s", "failOnMaxCount": True,
                 "until": group(cond(case(TR_TEXT, "NOT_EQUALS", [""])))},
         autoRetry=retry("GetTr"),
         errorMessages=[{"message": "O export terminou, mas o Content Agent não devolveu o transportRequestID (activity $(%s))." % ACTIVITY,
                         "when": group(cond(case(TR_TEXT, "EQUALS", [""])))}]),
    http("StartImport", "tms", "$(.tms.uri)/v2/nodes/$(.tms.qasNodeId)/transportRequests/import", "POST",
         "{\"namedUser\": \"$(.tms.namedUser | toEscapedJson)\", \"transportRequests\": [$(%s | toNumber)]}" % TR_ID,
         when=when_input_in(IMPORT), progress="Import por ID no cTMS (só esta request)",
         validate=status_is("StartImport", [200, 201, 202]),
         # 400/404/409/423: a request pode ainda não ter chegado na fila de QAS
         autoRetry=retry("StartImport", max_count=6, logic="INCREMENTAL", extra_status=[400, 404, 409, 423]),
         errorMessages=http_error("StartImport", "cTMS recusou o import da request $(%s | toString)" % TR_ID, [200, 201, 202])),
    http("WaitImport", "tms", "$(.tms.uri)/v2/actions/$(%s)" % ACTION_ID, when=when_input_in(IMPORT),
         initialDelay="15s", progress="Aguardando o import",
         repeat={"maxCount": 30, "delay": "30s", "failOnMaxCount": True, "until": group(cond(case(
             "$(.WaitImport.output.body | toObject | .status // \"\" | ascii_downcase)", "EQUALS", END_IMPORT)))},
         # validate vale a cada repetição: "running"/"initial" passam; só error/fatal reprovam
         validate=group(cond(case("$(.WaitImport.output.body | toObject | .status // \"\" | ascii_downcase)", "NOT_EQUALS",
                                  [v for v in END_IMPORT if v not in DONE_IMPORT], sem="AND"))),
         autoRetry=retry("WaitImport"),
         errorMessages=[{"message": "Import com status $(.WaitImport.output.body | toObject | .status) no cTMS (falhou ou não terminou em 15 min). Veja o log da ação (actionId no output da execução).",
                         "when": group(cond(case("$(.WaitImport.output.body | toObject | .status // \"\" | ascii_downcase)", "NOT_EQUALS", DONE_IMPORT, sem="AND")))}]),
    # O deploy e o runtime só aceitam o ID técnico; o DS costuma mandar o nome de tela. Resolve os dois no CPI de QAS.
    http("QasPackages", "qas", "$(.qas.apiUrl)/api/v1/IntegrationPackages", progress="Lendo os pacotes do CPI de QAS",
         validate=status_is("QasPackages", [200]), autoRetry=retry("QasPackages"),
         errorMessages=http_error("QasPackages", "CPI QAS recusou a lista de pacotes (a chave precisa de WorkspacePackagesRead)", [200])),
    executor("PickPackage", "scripts-sapcp:ExecuteNodeJsScript:1", {
        "script": script("pick-package.js"),
        "environment": env_json({"PACKAGES": ".QasPackages.output.body | toObject | .d.results | map([.Id, .Name])",
                                 "WANTED": ".execution.input.packageId"}),
        "timeout": "15"},
        progress="Achando o ID técnico do pacote em QAS",
        validate=group(cond(case("$(.PickPackage.output.result | last | toObject | .ok | toString)", "EQUALS", ["true"]))),
        errorMessages=[{"message": "$(.PickPackage.output.result | last | toObject | .message)",
                        "when": group(cond(case("$(.PickPackage.output.result | last | toObject | .ok | toString)", "NOT_EQUALS", ["true"])))}]),
    http("QasArtifacts", "qas", "$(.qas.apiUrl)/api/v1/IntegrationPackages(%27$(" + QAS_PKG + " | toUrlEncoded)%27)/IntegrationDesigntimeArtifacts",
         progress="Lendo os iFlows do pacote em QAS", validate=status_is("QasArtifacts", [200]), autoRetry=retry("QasArtifacts"),
         errorMessages=http_error("QasArtifacts", "CPI QAS recusou a lista de iFlows do pacote", [200])),
    executor("PickIflow", "scripts-sapcp:ExecuteNodeJsScript:1", {
        "script": script("pick-iflow.js"),
        "environment": env_json({"ARTIFACTS": ".QasArtifacts.output.body | toObject | .d.results | map([.Id, .Name, .Version])",
                                 "WANTED": ".execution.input.artifactId", "PACKAGE": QAS_PKG}),
        "timeout": "15"},
        progress="Achando o ID técnico do iFlow em QAS",
        validate=group(cond(case("$(.PickIflow.output.result | last | toObject | .ok | toString)", "EQUALS", ["true"]))),
        errorMessages=[{"message": "$(.PickIflow.output.result | last | toObject | .message)",
                        "when": group(cond(case("$(.PickIflow.output.result | last | toObject | .ok | toString)", "NOT_EQUALS", ["true"])))}]),
    executor("DeployClock", "scripts-sapcp:ExecuteNodeJsScript:1", {"script": script("clock.js"), "timeout": "15"},
             progress="Marcando a hora do deploy"),
    http("Deploy", "qas", "$(.qas.apiUrl)/api/v1/DeployIntegrationDesigntimeArtifact?Id=%27$(" + IFLOW_ID + " | toUrlEncoded)%27&Version=%27active%27",
         "POST", "", progress="Deploy em QAS", validate=status_is("Deploy", [200, 201, 202]),
         autoRetry=retry("Deploy"), errorMessages=http_error("Deploy", "O CPI QAS recusou o deploy", [200, 201, 202])),
    http("WaitDeploy", "qas", "$(.qas.apiUrl)/api/v1/IntegrationRuntimeArtifacts(%27$(" + IFLOW_ID + " | toUrlEncoded)%27)",
         initialDelay="15s", progress="Aguardando o iFlow subir em QAS",
         repeat={"maxCount": 20, "delay": "30s", "failOnMaxCount": True, "until": group(
             cond(case("$(%s | .Status // \"\")" % RUNTIME, "EQUALS", ["STARTED", "ERROR"])),
             cond(case(FRESH, "EQUALS", ["true"])), sem="AND")},
         # validate vale a cada repetição: passa enquanto o deploy não terminou; no fim exige STARTED, versão certa e deploy novo
         validate=group(
             cond(case("$(%s | .Status // \"\")" % RUNTIME, "NOT_EQUALS", ["STARTED", "ERROR"], sem="AND")),
             cond(case(FRESH, "NOT_EQUALS", ["true"])),
             cond(case("$(%s | .Status // \"\")" % RUNTIME, "EQUALS", ["STARTED"]),
                  case(FRESH, "EQUALS", ["true"]),
                  case(VERSION_OK, "EQUALS", ["true"]), sem="AND")),
         autoRetry=retry("WaitDeploy"),
         errorMessages=[{"message": "O iFlow $(" + IFLOW_ID + ") ficou em ERROR em QAS. Veja o erro em Monitor > Manage Integration Content no QAS.",
                         "when": group(cond(case("$(%s | .Status // \"\")" % RUNTIME, "EQUALS", ["ERROR"])))},
                        {"message": "Em QAS subiu a versão $(%s | .Version), mas a execução pede $(.execution.input.version). Confira a versão salva em DEV." % RUNTIME,
                         "when": group(cond(case("$(%s | .Status // \"\")" % RUNTIME, "EQUALS", ["STARTED"])),
                                       cond(case("$(%s | .Version // \"\")" % RUNTIME, "NOT_EQUALS", ["$(.execution.input.version)"]),
                                            case("$(.execution.input.version)", "NOT_EQUALS", ["active"]), sem="AND"),
                                       cond(case(FRESH, "EQUALS", ["true"])), sem="AND")},
                        {"message": "O iFlow não chegou a STARTED em 10 minutos (status $(%s | .Status // \"desconhecido\"))." % RUNTIME,
                         "when": group(cond(case("$(%s | .Status // \"\")" % RUNTIME, "NOT_EQUALS", ["STARTED", "ERROR"], sem="AND")))}]),
]

main_cmd = {
    "id": CAT + ":TransportIflow:1", "name": "TransportIflow", "catalog": CAT, "version": 1,
    "description": "Leva UM iFlow de DEV para QAS: export pelo Content Agent (gera a transport request), import só dessa request no cTMS e deploy em QAS. Disparo manual, sem ServiceNow.",
    "inputKeys": {
        "packageId": input_key("Pacote: ID técnico ou nome de tela"),
        "artifactId": input_key("iFlow: ID técnico ou nome de tela (o que o DS mandar)"),
        "version": input_key("Versão salva em DEV (ex.: 1.0.3), ou active"),
        "description": input_key("Texto da descrição da transport request no cTMS", required=False, default="Automation Pilot"),
        "exportVariant": input_key("Como o iFlow vai no export: GUID (id interno do Content Agent), NAME (ID do CPI) "
                                   "ou PACKAGE (pacote inteiro, sem components). Teste do erro 'id: should not be empty'",
                                   required=False, default="GUID", allowed=["GUID", "NAME", "PACKAGE"]),
        "checkVersion": input_key("Conferir a versão em DEV antes de exportar", required=False, default="true",
                                  allowed=["true", "false"]),
        "resumeFrom": input_key("Para retomar: EXPORT (do início), IMPORT (request já exportada, informe trId) ou DEPLOY (só o deploy)",
                                required=False, default="EXPORT", allowed=["EXPORT", "IMPORT", "DEPLOY"]),
        "trId": input_key("ID da transport request já exportada (só com resumeFrom = IMPORT)", required=False, default="")},
    "outputKeys": {"trId": {"type": "string", "sensitive": False, "description": "Transport request importada"},
                   "actionId": {"type": "string", "sensitive": False, "description": "Ação de import no cTMS"},
                   "runtimeStatus": {"type": "string", "sensitive": False, "description": "Status do iFlow em QAS"},
                   "runtimeVersion": {"type": "string", "sensitive": False, "description": "Versão do iFlow em QAS"},
                   "iflowId": {"type": "string", "sensitive": False, "description": "ID técnico do iFlow usado no deploy"}},
    "configuration": {
        "values": [V("cas", "ManCas"), V("tms", "ManTms"), V("qas", "ManCpiQas")],
        "output": {"trId": "$(%s | toString)" % TR_ID, "actionId": "$(%s)" % ACTION_ID,
                   "runtimeStatus": "$(%s | .Status // \"\")" % RUNTIME,
                   "runtimeVersion": "$(%s | .Version // \"\")" % RUNTIME,
                   "iflowId": "$(%s // \"\")" % IFLOW_ID},
        "executors": execs,
        "listeners": []},
    "tags": {"scenario": "cpi-transporte-manual"}}

HAS_ACTIVITY = group(cond(case("$(.execution.input.activityId)", "NOT_EQUALS", [""])))

# Diagnóstico: como o Content Agent de DEV enxerga a conexão com o cTMS (GET /v1/transportModes, scope read)
check_cmd = {
    "id": CAT + ":CheckCas:1", "name": "CheckCas", "catalog": CAT, "version": 1,
    "description": "Diagnóstico: mostra a configuração de transporte (cTMS) que o Content Agent de DEV enxerga. Não altera nada.",
    "inputKeys": {"activityId": input_key("Opcional: activityId de um export (ex.: o feito pela tela) para ler status e configuração",
                                          required=False, default="")},
    "outputKeys": {"operation": {"type": "string", "sensitive": False, "description": "GET /v1/operations/{activityId}"},
                   "operationConfig": {"type": "string", "sensitive": False, "description": "GET /v1/operations/{activityId}/config"},
                   "transportModes": {"type": "string", "sensitive": False, "description": "Resposta de GET /v1/transportModes"},
                   "activities": {"type": "string", "sensitive": False, "description": "Resposta de GET /v1/activities (exports feitos, inclusive pela tela)"}},
    "configuration": {
        "values": [V("cas", "ManCas")],
        "output": {"operation": "$(.Operation.output.body // \"\" | toString)",
                   "operationConfig": "$(.OperationConfig.output.body // \"\" | toString)",
                   "transportModes": "$(.TransportModes.output.body // \"\" | toString)",
                   "activities": "$(.Activities.output.body // \"\" | toString)"},
        "executors": [http("TransportModes", "cas", "$(.cas.url)/v1/transportModes",
                           progress="Lendo a configuração de transporte do Content Agent",
                           errorMessages=http_error("TransportModes", "Content Agent recusou /v1/transportModes", [200])),
                      http("Activities", "cas", "$(.cas.url)/v1/activities",
                           progress="Lendo as atividades (exports) do Content Agent",
                           errorMessages=http_error("Activities", "Content Agent recusou /v1/activities", [200])),
                      http("Operation", "cas", "$(.cas.url)/v1/operations/$(.execution.input.activityId)",
                           when=HAS_ACTIVITY, progress="Lendo a operação informada",
                           errorMessages=http_error("Operation", "Content Agent recusou /v1/operations", [200])),
                      http("OperationConfig", "cas", "$(.cas.url)/v1/operations/$(.execution.input.activityId)/config",
                           when=HAS_ACTIVITY, progress="Lendo a configuração da operação informada",
                           errorMessages=http_error("OperationConfig", "Content Agent recusou /v1/operations/config", [200]))],
        "listeners": []},
    "tags": {"scenario": "cpi-transporte-manual"}}

# Diagnóstico do WaitDeploy: devolve no Output (visível sem logs de execução) o que o CPI QAS responde e a hora do AP
check_qas = {
    "id": CAT + ":CheckQas:1", "name": "CheckQas", "catalog": CAT, "version": 1,
    "description": "Diagnóstico: mostra o estado do iFlow em QAS (IntegrationRuntimeArtifacts) e a hora do Automation Pilot. Não altera nada.",
    "inputKeys": {"artifactId": input_key("ID técnico do iFlow")},
    "outputKeys": {"runtime": {"type": "string", "sensitive": False, "description": "Resposta do CPI QAS para o iFlow"},
                   "httpStatus": {"type": "string", "sensitive": False, "description": "Status HTTP da consulta"},
                   "clockMs": {"type": "string", "sensitive": False, "description": "Hora do Automation Pilot em ms (Date.now)"},
                   "startTime": {"type": "string", "sensitive": False, "description": ".execution.metadata.startTime como o AP entrega"}},
    "configuration": {
        "values": [V("qas", "ManCpiQas")],
        "output": {"runtime": "$(.Runtime.output.body // \"\" | toString)",
                   "httpStatus": "$(.Runtime.output.status | toString)",
                   "clockMs": "$(.Clock.output.result | last | toObject | .now | toString)",
                   "startTime": "$(.execution.metadata.startTime | toString)"},
        "executors": [
            executor("Clock", "scripts-sapcp:ExecuteNodeJsScript:1", {"script": script("clock.js"), "timeout": "15"},
                     progress="Marcando a hora"),
            http("Runtime", "qas", "$(.qas.apiUrl)/api/v1/IntegrationRuntimeArtifacts(%27$(.execution.input.artifactId | toUrlEncoded)%27)",
                 progress="Lendo o iFlow em QAS")],
        "listeners": []},
    "tags": {"scenario": "cpi-transporte-manual"}}

catalog = {"id": CAT, "technicalName": TECH, "name": "CPI Transporte Manual",
           "description": "Transporte de um iFlow de DEV para QAS disparado à mão: Content Agent, cTMS (import só da request gerada) e deploy em QAS.",
           "owner": "<<<TENANT_ID>>>", "inputs": inputs, "commands": [main_cmd, check_cmd, check_qas]}

assert len(catalog["technicalName"]) <= 10
for c in catalog["commands"]:
    for e in c["configuration"]["executors"]:
        assert len(e["alias"]) <= 32
        if e["initialDelay"]:
            assert e["initialDelay"]["interval"] in DELAYS
        for k in ("autoRetry", "repeat"):
            if e[k]:
                assert e[k]["delay"] in DELAYS, e["alias"]
for c in catalog["commands"]:
    for e in c["configuration"]["executors"]:
        for k, v in e["input"].items():
            assert isinstance(v, str), "input %s.%s precisa ser texto" % (e["alias"], k)
        for m in e["errorMessages"]:
            assert len(m["message"]) <= 256, "errorMessage de %s com %d caracteres (máx. 256)" % (e["alias"], len(m["message"]))
        assert len(e["progressMessage"] or "") <= 256, e["alias"]
text = json.dumps(catalog, ensure_ascii=False)
for banned in ("tostring", "tonumber", "@uri", "tojson", "ServiceNow\":", "snow"):
    assert banned not in text, banned

with open(os.path.join(HERE, "cpiman-catalog.json"), "w", encoding="utf-8") as f:
    json.dump(catalog, f, ensure_ascii=False, indent=2)
print("cpiman-catalog.json gerado:", len(execs), "passos no TransportIflow")

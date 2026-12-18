#!/usr/bin/env python3
"""
Emulador MÍNIMO da semântica de catálogo do SAP Automation Pilot — só o que o catálogo cpitrnb usa.

Não é o Automation Pilot. Serve para rodar o catálogo de verdade (o mesmo JSON que vai ser
importado), com HTTP real contra os simuladores do laboratório e os scripts Node.js reais.

O que ele implementa, e de onde veio cada regra (help.sap.com, "SAP Automation Pilot", 2026):
  - executores em ordem; alias; $(.alias.output.x), $(.alias.executed), retriesCount, repetitionsCount
    ("Executors", "Dynamic Expression")
  - when (condição): executor pulado devolve output null e executed=false; os seguintes rodam
  - initialDelay: só uma vez, antes da primeira execução (aqui só é contabilizado, não espera)
  - validate: avaliado depois do comando; falha o executor se não bater
  - autoRetry: maxCount, delay, when, applyOnValidation ("Retry Failed Validation")
  - repeat: until, maxCount, failOnMaxCount; cada repetição troca o output
  - errorMessages: a primeira cujo when bate vira a mensagem da execução; when null = sempre
  - listeners: rodam como execução separada, com acesso a todo o contexto da execução
  - condições: grupo > condições > casos, semântica OR/AND em cada nível, operadores EQUALS etc.
  - expressões $(...) em jq (v1.6) com as funções próprias usadas no catálogo existente
    (toObject, toString, toNumber, toLowerCase, toUpperCase, toUrlEncoded, toEscapedJson)
  - ação Retry numa execução FAILED: retoma do executor que falhou, com o contexto guardado
    ("Working with Executions": execuções FAILED continuam ativas e aceitam Retry)

SUPOSIÇÕES (não confirmadas na documentação pública, conferir no tenant):
  S1. http-sapcp:HttpRequest:1 NÃO falha com HTTP 4xx/5xx; devolve status e body, e quem decide é a
      validação. Erro de rede devolve status -1. (É o que o catálogo cpitrans, já importado no tenant,
      pressupõe com as validações e o autoRetry com -1.)
  S2. HttpRequest com tokenUrl/clientId/clientSecret faz OAuth client credentials sozinho.
  S3. ExecuteNodeJsScript:1 falha quando o código de saída não está em successExitCodes; o output tem
      exitCode e result (linhas do stdout).
  S4. Comparação de condição: números comparados como número, o resto como texto.
  S5. Na execução de um listener, $(.execution.error.message) traz a mensagem final (customizada) e
      $(.execution.error.originalMessage) a original.
  S6. Quando um executor falha dentro de repeat, o autoRetry vale para cada tentativa.
  S7. O validate é avaliado a cada repetição de um executor com repeat (visto no tenant em 18/12: o WaitImport
      falhou na primeira consulta, com status "running"). Estados intermediários precisam passar no validate.
"""
import base64
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid

import jq

PRELUDE = (
    'def toObject: if type == "string" then fromjson else . end; '
    'def toString: tostring; def toLowerCase: ascii_downcase; def toUrlEncoded: tostring | @uri; '
    'def toEscapedJson: if type == "string" then tojson | .[1:-1] else tojson | tojson | .[1:-1] end; '
    'def toArray: if type == "array" then . else [.] end; def filter(f): map(select(f)); '
    'def toNumber: tonumber; def toUpperCase: ascii_upcase; '
)
DELAYS = {"5s": 5, "10s": 10, "15s": 15, "30s": 30, "1m": 60, "2m": 120, "3m": 180}
INCREMENTAL = ["5s", "10s", "15s", "30s", "1m", "2m", "3m"]


class ExecutorFailed(Exception):
    def __init__(self, message, alias=None):
        super().__init__(message)
        self.alias = alias


class Aborted(Exception):
    pass


# ------------------------------------------------------------------ expressões

def _find_exprs(text):
    """Acha os trechos $( ... ) com parênteses balanceados, ignorando parênteses dentro de strings."""
    out, i = [], 0
    while True:
        i = text.find("$(", i)
        if i < 0:
            return out
        depth, j, in_str, esc = 0, i + 1, False, False
        while j < len(text):
            ch = text[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append((i, j + 1, text[i + 2:j]))
        i = j + 1


def evaluate(value, ctx):
    """Resolve $(...) num valor (texto, objeto ou lista). Um $(...) sozinho devolve o valor com o tipo."""
    if isinstance(value, dict):
        return {k: evaluate(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [evaluate(v, ctx) for v in value]
    if not isinstance(value, str) or "$(" not in value:
        return value
    exprs = _find_exprs(value)
    if len(exprs) == 1 and exprs[0][0] == 0 and exprs[0][1] == len(value):
        return _jq(exprs[0][2], ctx)
    parts, last = [], 0
    for a, b, e in exprs:
        parts.append(value[last:a])
        v = _jq(e, ctx)
        parts.append("" if v is None else (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)))
        last = b
    parts.append(value[last:])
    return "".join(parts)


def _jq(expr, ctx):
    try:
        # $ do Automation Pilot = dados globais da execução, em qualquer ponto da expressão
        expr = re.sub(r'\$(?=[.\[])', '$root', expr)
        res = jq.compile(PRELUDE + ". as $root | " + expr).input_value(ctx).all()
    except Exception as e:
        raise ExecutorFailed("Erro na expressão $(%s): %s" % (expr[:120], str(e)[:200]))
    if not res:
        return None
    if len(res) == 1:
        return res[0]
    return "".join(r if isinstance(r, str) else json.dumps(r) for r in res)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _cmp(actual, op, expected):
    a, e = actual, expected
    if isinstance(a, bool):
        a = "true" if a else "false"
    na, ne = _num(a), _num(e)
    sa, se = ("" if a is None else str(a)), str(e)
    if op in ("EQUALS", "NOT_EQUALS"):
        eq = (na == ne) if (na is not None and ne is not None) else (sa == se)
        return eq if op == "EQUALS" else not eq
    if op == "CONTAINS":
        return se in sa
    if op == "DOES_NOT_CONTAIN":
        return se not in sa
    if op == "STARTS_WITH":
        return sa.startswith(se)
    if op == "DOES_NOT_START_WITH":
        return not sa.startswith(se)
    if op in ("IS_LESS_THAN", "IS_GREATER_THAN"):
        if na is not None and ne is not None:
            return na < ne if op == "IS_LESS_THAN" else na > ne
        return sa < se if op == "IS_LESS_THAN" else sa > se
    raise ExecutorFailed("Operador não suportado no emulador: " + op)


def _agg(sem, results):
    results = list(results)
    return all(results) if sem == "AND" else any(results)


def check(group, ctx):
    if group is None:
        return True
    return _agg(group["semantic"], (
        _agg(c["semantic"], (
            _agg(cs["semantic"], (_cmp(evaluate(cs["expression"], ctx), cs["operator"], evaluate(v, ctx))
                                  for v in cs["values"]))
            for cs in c["cases"]))
        for c in group["conditions"]))


# ------------------------------------------------------------------ comandos fornecidos

class Provided:
    def __init__(self, log):
        self.log = log
        self.tokens = {}

    def http(self, inp):
        headers = json.loads(inp.get("headers") or "{}")
        if inp.get("tokenUrl"):
            tok = self._token(inp["tokenUrl"], inp.get("clientId", ""), inp.get("clientSecret", ""))
            if tok is None:
                return {"status": 401, "body": '{"error":"token"}', "headers": {}}
            headers["Authorization"] = "Bearer " + tok
        body = inp.get("body")
        data = body.encode() if body else (b"" if inp["method"] in ("POST", "PUT", "PATCH") else None)
        req = urllib.request.Request(inp["url"], data=data, method=inp["method"], headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=float(inp.get("timeout") or 60)) as r:
                out = {"status": r.status, "body": r.read().decode(), "headers": dict(r.headers)}
        except urllib.error.HTTPError as e:
            out = {"status": e.code, "body": e.read().decode(), "headers": dict(e.headers)}
        except Exception as e:  # rede
            out = {"status": -1, "body": str(e), "headers": {}}
        self.log.append(("http", inp["method"], inp["url"], out["status"]))
        return out

    def _token(self, url, cid, secret):
        key = (url, cid)
        t = self.tokens.get(key)
        if t and t[1] > time.time():
            return t[0]
        req = urllib.request.Request(url, data=b"grant_type=client_credentials", method="POST", headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": "Basic " + base64.b64encode(("%s:%s" % (cid, secret)).encode()).decode()})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30) as r:
                d = json.loads(r.read())
        except Exception:
            return None
        self.tokens[key] = (d["access_token"], time.time() + int(d.get("expires_in", 600)) - 60)
        return d["access_token"]

    @staticmethod
    def _as_json(v, default):
        if v is None or v == "":
            return default
        return json.loads(v) if isinstance(v, str) else v

    def node(self, inp):
        inp = dict(inp, environment=self._as_json(inp.get("environment"), {}),
                   parameters=self._as_json(inp.get("parameters"), []),
                   successExitCodes=self._as_json(inp.get("successExitCodes"), ["0"]))
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(inp["script"])
            path = f.name
        env = {"PATH": os.environ.get("PATH", "")}
        env.update({k: "" if v is None else str(v) for k, v in (inp.get("environment") or {}).items()})
        # Linux: uma variável de ambiente tem no máximo 128 KiB (MAX_ARG_STRLEN); o tenant falha com 126
        big = [k for k, v in env.items() if len(v.encode()) > 131072]
        if big:
            raise ExecutorFailed("Script execution failed with exit code '126'. /usr/bin/cut: Argument list too long (%s)" % big)
        try:
            p = subprocess.run(["node", path] + [str(x) for x in (inp.get("parameters") or [])],
                               input=inp.get("stdin") or "", capture_output=True, text=True,
                               timeout=int(inp.get("timeout") or 30), env=env)
            code, lines = p.returncode, p.stdout.splitlines()
        except subprocess.TimeoutExpired:
            code, lines = 124, ["timeout"]
        finally:
            os.unlink(path)
        self.log.append(("node", env.get("STATUS") or env.get("TICKET") or "", code))
        ok = [str(c) for c in (inp.get("successExitCodes") or ["0"])]
        if str(code) not in ok:
            raise ExecutorFailed("Script terminou com código %d: %s" % (code, (lines[-1] if lines else "")[:300]))
        return {"exitCode": code, "result": lines}


# ------------------------------------------------------------------ execuções

class Execution:
    def __init__(self, engine, command_id, inputs):
        self.engine = engine
        self.command_id = command_id
        self.id = "exec-" + uuid.uuid4().hex[:10]
        self.status = "RUNNING"
        self.error = None
        self.failed_alias = None
        self.next_index = 0
        self.simulated_seconds = 0
        cmd = engine.commands[command_id]
        full = {k: d.get("defaultValue") for k, d in cmd["inputKeys"].items() if "defaultValue" in d}
        full.update(inputs)
        missing = [k for k, d in cmd["inputKeys"].items() if d.get("required") and k not in full]
        if missing:
            raise ValueError("Inputs obrigatórios faltando: %s" % missing)
        self.ctx = {"execution": {"input": full, "metadata": {
            "executionId": self.id, "startTime": int(time.time() * 1000), "tenantId": "LAB", "commandId": command_id}}}
        for v in cmd["configuration"].get("values", []):
            self.ctx[v["alias"]] = dict(engine.inputs[v["valueFrom"]["inputReference"]])


class Engine:
    def __init__(self, catalog_path, input_values, tenant="LAB"):
        raw = open(catalog_path, encoding="utf-8").read().replace("<<<TENANT_ID>>>", tenant)
        self.catalog = json.loads(raw)
        self.commands = {c["id"]: c for c in self.catalog["commands"]}
        # Regra da importação no tenant: todo input de executor é texto ("Expected JSON type: String")
        for c in self.catalog["commands"]:
            for e in c["configuration"]["executors"]:
                for i, m in enumerate(e.get("errorMessages") or []):
                    if len(m["message"]) > 256:
                        raise ValueError("[400] Violation in field 'commands.configuration.executors[%s].errorMessages[%d]"
                                         ".message': tamanho deve ser entre 0 e 256" % (e["alias"], i))
                for k, v in e["input"].items():
                    if not isinstance(v, str):
                        raise ValueError("[400] Invalid value for field 'commands.configuration.executors.input.%s'. "
                                         "Expected JSON type: String (%s.%s)" % (k, e["alias"], k))
        self.inputs = {}
        for i in self.catalog["inputs"]:
            vals = dict(i["values"])
            vals.update(input_values.get(i["name"], {}))
            self.inputs[i["id"]] = vals
        self.log = []
        self.provided = Provided(self.log)
        self.executions = []
        self.abort_before = None   # alias: aborta a execução principal antes desse executor

    # --- execução de um comando (composto ou fornecido) devolvendo o output
    def run_command(self, command_id, inp, depth=0):
        if command_id == "http-sapcp:HttpRequest:1":
            return self.provided.http(inp)
        if command_id == "scripts-sapcp:ExecuteNodeJsScript:1":
            return self.provided.node(inp)
        if command_id not in self.commands:
            raise ExecutorFailed("Comando não existe no emulador: " + command_id)
        sub = Execution(self, command_id, inp)
        self._run_executors(sub, depth + 1)
        return evaluate(self.commands[command_id]["configuration"].get("output", {}), sub.ctx)

    def _run_executors(self, exe, depth):
        cmd = self.commands[exe.command_id]
        execs = cmd["configuration"]["executors"]
        while exe.next_index < len(execs):
            e = execs[exe.next_index]
            exe.ctx["execution"]["metadata"]["currentExecutorPath"] = e["alias"]
            if depth == 0 and self.abort_before == e["alias"]:
                raise Aborted(e["alias"])
            self._run_executor(exe, e, depth)
            exe.next_index += 1

    def _run_executor(self, exe, e, depth):
        ctx, alias = exe.ctx, e["alias"]
        state = ctx.setdefault(alias, {"output": None, "executed": False, "retriesCount": 0, "repetitionsCount": 0})
        if not check(e.get("when"), ctx):
            state.update(output=None, executed=False)
            return
        state["executed"] = True
        if e.get("initialDelay") and check(e["initialDelay"].get("when"), ctx):
            exe.simulated_seconds += DELAYS[e["initialDelay"]["interval"]]
        retry, repeat = e.get("autoRetry"), e.get("repeat")
        while True:
            try:
                state["repetitionsCount"] = 0
                while True:
                    try:
                        inp = evaluate(e["input"], ctx)
                        state["output"] = self.run_command(e["execute"], inp, depth)
                    except ExecutorFailed:
                        raise
                    # S7 (tenant real, 18/12): o validate é avaliado a cada repetição, não só no fim
                    if repeat and not check(e.get("validate"), ctx):
                        raise ExecutorFailed("Validação falhou no executor " + alias, alias)
                    if not repeat or check(repeat["until"], ctx):
                        break
                    if state["repetitionsCount"] >= repeat["maxCount"]:
                        if repeat.get("failOnMaxCount"):
                            raise ExecutorFailed("Limite de repetições atingido (%d)" % repeat["maxCount"], alias)
                        break
                    state["repetitionsCount"] += 1
                    exe.simulated_seconds += DELAYS[repeat["delay"]]
                if not check(e.get("validate"), ctx):
                    raise ExecutorFailed("Validação falhou no executor " + alias, alias)
                return
            except ExecutorFailed as err:
                validation = str(err).startswith("Validação falhou")
                can_retry = (retry and state["retriesCount"] < retry["maxCount"]
                             and (not validation or retry.get("applyOnValidation"))
                             and check(retry.get("when"), ctx))
                if can_retry:
                    state["retriesCount"] += 1
                    d = retry["delay"]
                    if retry.get("logic") == "INCREMENTAL":
                        d = INCREMENTAL[min(INCREMENTAL.index(d) + state["retriesCount"] - 1, len(INCREMENTAL) - 1)]
                    exe.simulated_seconds += DELAYS[d]
                    continue
                original = str(err)
                message = original
                for m in e.get("errorMessages") or []:
                    try:
                        if check(m.get("when"), ctx):
                            msg = evaluate(m["message"], dict(ctx, execution=dict(ctx["execution"], error={"originalMessage": original})))
                            message = original if msg in (None, "") else str(msg)
                            break
                    except ExecutorFailed:
                        continue
                ex = ExecutorFailed(message, alias)
                ex.original = original
                raise ex

    # --- API de alto nível
    def trigger(self, command_id, inputs):
        """Como o ServiceNow chamaria: cria e roda uma execução de topo."""
        exe = Execution(self, command_id, inputs)
        self.executions.append(exe)
        self._drive(exe)
        return exe

    def retry(self, exe):
        """Ação Retry do operador numa execução FAILED: retoma do executor que falhou."""
        assert exe.status == "FAILED", exe.status
        exe.status, exe.error = "RUNNING", None
        self._drive(exe)
        return exe

    def _drive(self, exe):
        try:
            self._run_executors(exe, 0)
            exe.status = "FINISHED"
        except Aborted as a:
            exe.status, exe.error = "ABORTED", {"message": "abortada antes de " + str(a), "originalMessage": ""}
        except ExecutorFailed as err:
            exe.status = "FAILED"
            exe.failed_alias = err.alias
            exe.error = {"message": str(err), "originalMessage": getattr(err, "original", str(err))}
        self._listeners(exe)

    def _listeners(self, exe):
        cmd = self.commands[exe.command_id]
        for ls in cmd["configuration"].get("listeners", []):
            if ls["status"] != exe.status:
                continue
            ctx = dict(exe.ctx, execution=dict(exe.ctx["execution"], error=exe.error or {}))
            if not check(ls.get("when"), ctx):
                continue
            listener = {"status": ls["status"], "result": "FINISHED", "error": None}
            try:
                self.run_command(ls["execute"], evaluate(ls["input"], ctx))
            except ExecutorFailed as err:
                listener.update(result="FAILED", error=str(err))
            exe.__dict__.setdefault("listener_runs", []).append(listener)

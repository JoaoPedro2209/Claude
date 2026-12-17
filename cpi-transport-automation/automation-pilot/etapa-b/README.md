# Etapa B no Automation Pilot — desenho, testes e comparação com o CPI

João, isto aqui responde uma pergunta só: **se a Etapa B (o dev só abre o chamado) rodasse no SAP Automation Pilot, operada por você, como ficaria e o que quebra?** Montei o catálogo de verdade, testei tudo o que é código contra os mesmos simuladores do laboratório do CPI e rodei os mesmos cenários. No fim tem o roteiro para você testar no seu tenant (T006887R4).

> **Leia isto primeiro:** eu não tenho acesso a nenhum Automation Pilot. Os scripts Node.js rodaram de verdade (HTTP e JWT reais contra os simuladores), mas o **motor do Automation Pilot foi emulado** por um programa meu que segue a documentação. O que ele não prova está na seção "O que é real e o que é emulado".

## O desenho

```text
ServiceNow (dev abre o chamado)
   │  Flow: POST na API do Automation Pilot  →  TransportTicket(sysId, RITM, iFlow, versão, pacote)
   ▼
Automation Pilot (Europa) — uma execução por chamado, de cima para baixo
   1 MarkStart        grava EXPORTING no chamado (testa token e colunas ANTES de mexer em qualquer coisa)
   2 GetResources     GET  Content Agent /v1/contentResources
   3 BuildExport      script: acha pacote e iFlow, confere a versão em DEV, monta o corpo
   4 Export           POST /v1/contentResources/export (exportMode TransportManagementService, só o iFlow)
   5 MarkExporting    grava o activityId
   6 WaitExport       repete GET /v1/operations/{id} até FINISHED (30 s × 30)
   7 GetTr            repete GET /v1/operations/{id}/config até vir o transportRequestID
   8 MarkImporting    grava o ID da request
   9 StartImport      POST cTMS /v2/nodes/{QAS}/transportRequests/import (retry se a request ainda não chegou)
  10 WaitImport       repete GET /v2/actions/{id} até terminar
  11 MarkDeploying
  12 Deploy           POST CPI QAS DeployIntegrationDesigntimeArtifact
  13 WaitDeploy       repete GET IntegrationRuntimeArtifacts até STARTED com deploy recente e versão certa
  14 MarkSuccess
   Listener FAILED/ABORTED → grava FAILED no chamado com a mensagem do passo que quebrou
```

Arquivos:

| Arquivo | O que é |
| --- | --- |
| [`cpitrnb-catalog.json`](cpitrnb-catalog.json) | O catálogo para importar (technical name `cpitrnb`, 4 inputs, 2 comandos). **Gerado**: não edite à mão |
| [`gen_catalog.py`](gen_catalog.py) | Gera o catálogo e embute os scripts. Rode depois de mudar um script |
| [`scripts/snow-update.js`](scripts/snow-update.js) | Assina o JWT RS256, pega o token no ServiceNow, grava o chamado e confere a gravação |
| [`scripts/build-export.js`](scripts/build-export.js) | Valida o chamado, acha o pacote/iFlow, confere a versão, monta o corpo do export |
| [`lab/emulator.py`](lab/emulator.py) | Emulador mínimo do motor de catálogo (só o que o `cpitrnb` usa) |
| [`lab/scenarios.py`](lab/scenarios.py), [`lab/run.sh`](lab/run.sh) | Os 18 cenários |

Comandos e inputs do catálogo:

| Nome | Tipo | Para quê |
| --- | --- | --- |
| `TransportTicket` | Comando | O fluxo inteiro de um chamado. Inputs: `ticketSysId`, `ticketNumber`, `artifactId`, `version`, `packageId`; opcionais `checkVersion`, e para o operador `resumeFrom` (`EXPORT`, `IMPORT`, `DEPLOY`) e `trId` |
| `SnowUpdate` | Comando | Grava estado/nota/campos num chamado. Dá para rodar sozinho para testar a conexão com o ServiceNow |
| `ApCas`, `ApTms`, `ApCpiQas` | Inputs | Service keys do Content Agent (plano `application`), do cTMS e do CPI QAS (plano `api`) |
| `ApSnow` | Input | URL, tabela, client ID/secret, `kid`, usuário do `sub` e a **chave privada** (PEM em base64, numa linha) |

## O que o ServiceNow precisa construir

Muda bastante em relação ao desenho com CPI, e é o ponto que mais pesa contra:

1. **Uma chamada de saída** no Flow do item de catálogo, na abertura do chamado: `POST` na API de execuções do Automation Pilot com o ID do comando (`cpitrnb-T006887R4:TransportTicket:1`) e os inputs. Autenticação por um **service account** do Automation Pilot com permissão `Execute` restrita ao catálogo `cpitrnb` (token ou Basic). O token do service account **vence em 180 dias**; o Automation Pilot aceita dois tokens ativos para trocar sem parar. O caminho exato da API (`/api/v1/executions` no host `emea.autopilot.cloud.sap`, que existe e responde 401 sem credencial) e o formato do corpo precisam ser conferidos na referência da API do seu tenant. Alternativa: um *Event Trigger* do Automation Pilot, que gera uma URL pronta para chamar.
2. **Guardar o ID da execução** no chamado (uma coluna nova, ex.: `u_ap_execution_id`). Sem isso, achar a execução de um chamado vira busca manual.
3. **Um alarme do lado deles:** se o Automation Pilot não conseguir falar com o ServiceNow (token, rede), o chamado fica parado em `PENDING` e **ninguém no ServiceNow fica sabendo** (cenário s12). Eles precisam de uma regra do tipo "chamado em PENDING há mais de 30 minutos → avisar".
4. **Disparar uma vez só.** Se o Flow reenviar a chamada (timeout, reprocessamento), o Automation Pilot roda tudo duas vezes: dois exports, dois imports, dois deploys (cenário s17). No CPI isso não acontece porque o estado está no chamado.
5. A entrada (cliente OAuth com JWT, usuário de integração, colunas `u_cpi_*`) é igual à do desenho com CPI.

## Resultados: Automation Pilot × CPI nos mesmos cenários

Automation Pilot: `lab/run.sh` (18 cenários, 76 conferências, todas passando). CPI: laboratório em `cpi-iflows/lab` (45 cenários × 64 combinações, todos passando); a coluna CPI cita o cenário equivalente.

| # | Cenário | Automation Pilot | CPI |
| --- | --- | --- | --- |
| s01 | Caminho feliz sem clique | ✅ SUCCESS numa execução só; ~2,5 min de espera simulada | ✅ SUCCESS em 4 ciclos de 2 min (t40) |
| s02 | Versão em DEV ≠ do chamado | ✅ FAILED antes do export | ✅ igual (t41) |
| s03 | Pacote ou iFlow inexistente | ✅ FAILED com o ID | ✅ igual (t42) |
| s04 | Export falha no Content Agent | ✅ FAILED com a mensagem do Content Agent | ✅ igual (t43) |
| s05 | Request demora a chegar na fila de QAS | ✅ autoRetry do import segura (até ~12 min) | ✅ passa por WAITING_TR e acompanha pela fila, sem limite curto (t44) |
| s06 | `FINISHED` sem `transportRequestID` ainda | ✅ repetição espera | ✅ igual (t45) |
| s07 | Key sem scope `export` | ✅ FAILED com HTTP 403 | ✅ igual (t46) |
| s08 | Export nunca termina | ✅ FAILED em 15 min (limite de repetição) | ✅ FAILED no prazo do estado (t47) |
| s09 | 503 passageiro no export | ✅ autoRetry, um export só | ✅ igual, entre ciclos (t48) |
| s10 | Cloud Integration inativo no Content Agent | ✅ FAILED com a dica | ✅ igual (t49) |
| s11 | Parâmetro vazio (`sourceNode`) | ⚠️ FAILED **e o chamado vai para FAILED** | ✅ erro só no monitor, chamado intacto (t50) |
| s12 | Token do ServiceNow recusado | ⚠️ nada é exportado, mas o chamado fica PENDING e o erro **só aparece no Automation Pilot** | ✅ erro no monitor do CPI; quando corrigir, o próximo ciclo segue sozinho (t03) |
| s13 | ServiceNow fora do ar depois do import | ⚠️ execução FAILED, chamado parado em IMPORTING; **você clica em Retry** e ela continua do passo que falhou, sem reimportar | ✅ o próximo ciclo continua sozinho (t25) |
| s14 | Execução abortada entre import e deploy | ⚠️ chamado vai para FAILED; **você confere o cTMS e dispara de novo com `resumeFrom = DEPLOY`** | ✅ não existe "abortar": o estado está no chamado e o ciclo seguinte continua |
| s15 | iFlow fica em ERROR em QAS | ✅ FAILED com a dica | ✅ igual (t16) |
| s16 | Mesma versão já STARTED em QAS (deploy de ontem) | ✅ espera o deploy novo | ✅ igual (t31) |
| s17 | Disparo duplicado do ServiceNow | ❌ **2 exports, 2 imports, 2 deploys** | ✅ processa uma vez (t34, ciclos sobrepostos) |
| s18 | Coluna de estado sem permissão de escrita | ✅ FAILED `[TRP-GRAVACAO]` antes do export | ✅ igual (t30) |

Resumo honesto: no caminho feliz e nos erros "de negócio" os dois empatam. A diferença está nos erros de infraestrutura (s11 a s14, s17): no CPI o sistema se recupera sozinho; no Automation Pilot **quem se recupera é você**, com Retry ou um novo disparo. O s17 só se resolve com cuidado no Flow do ServiceNow ou com uma trava (o Automation Pilot tem os comandos `ObtainLock`/`ReleaseLock`, que eu não usei nem testei).

## O que é real e o que é emulado

**Real** (rodou de verdade aqui):
- Os dois scripts Node.js, executados pelo Node 22: assinatura RS256 do JWT conferida pelo simulador do ServiceNow com o certificado X.509 (kid, aud, iss, sub, validade, jti), troca pelo token, PATCH no chamado, conferência da gravação, montagem do corpo do export.
- Todas as chamadas HTTP, com OAuth client credentials, contra os simuladores de ServiceNow, XSUAA, Content Agent, cTMS e CPI QAS do laboratório.
- O próprio `cpitrnb-catalog.json`: o emulador lê o arquivo que você vai importar, com as mesmas expressões `$(...)` (avaliadas por um motor jq 1.6 de verdade) e as mesmas condições.

**Emulado** (meu programa no lugar do Automation Pilot), com as suposições escritas no topo do [`lab/emulator.py`](lab/emulator.py). As que mais importam:
- **S1**: o `HttpRequest` não falha sozinho com HTTP 4xx/5xx; devolve o status e a validação decide. (É o que o catálogo `cpitrans`, que já foi importado no seu tenant, também supõe.)
- **S3**: o script Node.js só "falha" se o código de saída não estiver em `successExitCodes`. Por isso o catálogo aceita 0, 1 e 75 e decide pela validação, para não depender de o output existir num comando que falhou.
- As esperas são contadas, não esperadas: "30 s × 30" vira 30 consultas seguidas no simulador.
- O Node do Automation Pilot precisa ter `fetch` (Node 18+). A documentação não diz a versão.
- Os simuladores seguem a documentação pública; o comportamento real do Content Agent, do cTMS e do ServiceNow do banco só o seu teste confirma (isso vale igual para o CPI).

Para rodar: `cd lab && ./run.sh` (Python 3 com `pyjwt`, `cryptography` e `jq`; Node.js 18+; openssl).

## Limitações que apareceram

1. **Esperas em degraus fixos** (5 s a 3 min) e polling por repetição. Funciona porque a Etapa B não tem espera humana; os tetos ficaram 15 min no export, 15 min no import e 10 min no deploy.
2. **O estado mora na execução, não no chamado.** Uma execução FAILED fica ativa (dá para dar Retry por até 21 dias); uma ABORTED ou SUSPENDED não volta, e aí é disparo novo com `resumeFrom`.
3. **A chave privada do JWT fica num input sensível** do catálogo, na Europa, e não num Keystore. Você disse que isso não é problema; fica registrado.
4. **Cobrança por chamada de saída** (blocos de 1.000 chamadas). No laboratório, uma execução feliz fez 25 chamadas (10 são as 5 gravações no ServiceNow, token + PATCH cada). Se o `HttpRequest` pedir token a cada chamada, sobe para uns 35. Cada consulta de espera soma mais uma.
5. O `ExecuteNodeJsScript` tem timeout de até 600 s. Nossos scripts levam segundos.
6. Erro de configuração do catálogo marca o chamado como FAILED (s11). Dá para refinar, mas aí o erro some do ServiceNow de vez.

## Esforço de operação para você (Basis)

| Tarefa | Automation Pilot | CPI |
| --- | --- | --- |
| Ver o que aconteceu com um chamado | Abrir a execução (precisa do ID no chamado) e seguir os passos | Monitor de mensagens filtrando pelo nº do chamado (Application ID) |
| Chamado travou por infraestrutura | Retry na execução ou novo disparo com `resumeFrom` | Normalmente nada: o próximo ciclo continua |
| Trocar um secret | Editar o input `Ap*` | Editar a credencial no Security Material |
| Renovar o certificado do JWT | Gerar par com openssl, base64, atualizar `ApSnow` e o certificado no ServiceNow | Gerar no Keystore do CPI e reenviar o certificado |
| Token do service account do Automation Pilot | **Renovar a cada 180 dias** e passar ao time do ServiceNow | Não existe |
| Mudar a lógica | Editar o script ou o `gen_catalog.py`, gerar e reimportar o catálogo | Editar o script no iFlow e fazer deploy |
| Testar antes de mexer | `lab/run.sh` | `cpi-iflows/lab/run-lab.sh` |

## Roteiro para testar no seu tenant (T006887R4)

Tudo isso é você quem faz; segredo nenhum passa por mim. Use os sistemas de desenvolvimento e um pacote de teste.

1. **Pré-requisitos no BTP (Brasil):** instância do Content Agent plano `application` com role `Export` no DEV + service key; service key do cTMS; service key do CPI QAS plano `api` (as mesmas do Passo 1 do guia do CPI).
2. **Par de chaves do JWT:** `openssl req -x509 -newkey rsa:2048 -nodes -keyout snow.pem -out snow.crt -days 730 -subj "/CN=trp-ap"`. O `snow.crt` vai para o time do ServiceNow (JWT Verifier Map com um `kid`). A chave em uma linha: `base64 -w0 snow.pem` (no PowerShell: `[Convert]::ToBase64String([IO.File]::ReadAllBytes("snow.pem"))`).
3. **Importar o catálogo:** Automation Pilot → *My Catalogs* → *Import* → `cpitrnb-catalog.json` (o `<<<TENANT_ID>>>` é trocado pelo seu tenant na importação, como no `cpitrans`).
4. **Preencher os inputs** `ApCas`, `ApTms`, `ApCpiQas`, `ApSnow` com as keys e a chave em base64. Confira que os campos de secret ficaram como sensíveis.
5. **Testar só o ServiceNow:** rode o comando `SnowUpdate` com o `sysId` de um chamado de teste, `status` vazio e `note` = "teste". Passou se a work note aparecer. Se falhar, a mensagem vem do script (token recusado, `[TRP-GRAVACAO]`, etc.).
6. **Teste ponta a ponta manual:** rode `TransportTicket` à mão com um chamado de teste e um iFlow de teste **salvo** em DEV (versão que o chamado pede). Acompanhe a execução passo a passo e confira no cTMS (request com o nº do chamado na descrição, importada) e no QAS (iFlow STARTED na versão).
7. **Dois testes negativos:** versão errada no chamado (esperado: FAILED antes do export, sem nada no cTMS) e `resumeFrom = DEPLOY` num chamado já importado (esperado: só o deploy).
8. **Me mande** as saídas que diferirem (sem tokens): o que o `HttpRequest` devolve num 404, os valores de `state` do Content Agent, e se o script Node rodou sem pacote extra. Com isso eu ajusto o catálogo e o emulador.
9. Só depois disso faz sentido pedir ao ServiceNow a chamada de saída da seção "O que o ServiceNow precisa construir".

## Minha leitura

Funciona, e para o caminho feliz é mais simples de entender do que a máquina de estados do CPI: uma execução por chamado, com os passos na tela. O custo aparece nos erros de infraestrutura e no lado do ServiceNow: a recuperação passa a ser manual (Retry, `resumeFrom`), o ServiceNow precisa construir e manter uma chamada de saída com um token que vence a cada 180 dias, e disparo duplicado vira transporte duplicado. Para você operando sozinho, eu continuaria no CPI e usaria isto como plano B, ou para comparar no seu tenant antes de bater o martelo.

# Transporte manual pelo Automation Pilot (sem ServiceNow)

Este catálogo leva **um iFlow** de DEV para QAS quando você dispara o comando à mão no Automation Pilot. Ninguém clica em Transport no CPI: o próprio comando gera a transport request pelo Content Agent, importa **só essa request** em QAS e faz o deploy.

```text
GetResources  acha o pacote e o iFlow no Content Agent de DEV
BuildExport   confere a versão salva em DEV e monta o pedido de export
Export        exporta só esse iFlow para o cTMS (gera a transport request)
WaitExport    espera o export terminar
GetTr         pega o ID da transport request
StartImport   importa só essa request no nó de QAS
WaitImport    espera o import terminar
Deploy        faz o deploy do iFlow em QAS
WaitDeploy    espera o iFlow ficar STARTED, na versão pedida
```

## Por que não usar o `cpitrans` que já está importado

O `cpitrans` foi a primeira versão, de antes de a gente conhecer a API real do Content Agent. Ele tem três problemas para o seu uso de agora:

| Comando do `cpitrans` | Problema |
| --- | --- |
| `ExportContent` | Usa caminhos e corpo de export que eram suposições. A API real (`/v1/contentResources/export`) é outra |
| `ImportQueue` | Importa **a fila inteira** do nó de QAS, levando junto requests de outras pessoas |
| `TransportToQas` | Termina gravando no ServiceNow. Sem o input `ServiceNowCredentials`, esse passo quebra |

O `cpiman` resolve os três. Pode deixar o `cpitrans` lá como está e simplesmente não usar, ou apagar depois que o `cpiman` funcionar.

## Passo a passo

### 1. Importar o catálogo

1. Use o arquivo `cpiman-catalog.json`. A tela de importação troca `<<<TENANT_ID>>>` pelo ID do seu tenant sozinha; se preferir, troque antes.
2. Importe pelo **Import Catalog** (Upload File), do mesmo jeito que importou o `cpitrans`. As opções "Skip updating the existing…" não fazem diferença: o catálogo é novo.
3. Confira: catálogo **CPI Transporte Manual** (`cpiman`), com 3 inputs e 1 comando (`TransportIflow`).

### 2. Preencher os 3 inputs

Os campos de acesso têm os mesmos nomes dos inputs do `cpitrans`, então dá para copiar de lá.

**`ManCas`** (Content Agent de DEV)

| Campo | Valor |
| --- | --- |
| `url` | Campo `url` da service key da instância **plano `application`** (sem `/` no fim) |
| `tokenUrl` | `uaa.url` da key + `/oauth/token` |
| `clientId` | `uaa.clientid` |
| `clientSecret` | `uaa.clientsecret` |
| `sourceNode` | Nome do nó de origem (DEV) **exatamente como aparece no cTMS** |
| `transportUser` | Opcional: nome que aparece como autor da request no cTMS |

Atenção: tem que ser a key da instância `application` (role `Export`). A key da instância `standard` não dá acesso à API e o primeiro passo falha com 401 ou 403.

**`ManTms`** (Cloud Transport Management)

| Campo | Valor |
| --- | --- |
| `uri` | Campo `uri` da service key do cTMS (plano `standard`) |
| `tokenUrl` | `uaa.url` + `/oauth/token` |
| `clientId` / `clientSecret` | `uaa.clientid` / `uaa.clientsecret` |
| `qasNodeId` | ID **numérico** do nó de QAS (o mesmo que você descobriu antes com `GET /v2/nodes`) |
| `namedUser` | Nome que aparece como autor do import (ex.: `automation-pilot` ou o seu usuário) |

**`ManCpiQas`** (deploy no CPI de QAS)

| Campo | Valor |
| --- | --- |
| `apiUrl` | Campo `url` da service key do Process Integration Runtime plano `api` do QAS |
| `tokenUrl` | Campo `tokenurl` |
| `clientId` / `clientSecret` | `clientid` / `clientsecret` |

A instância precisa ter as roles `WorkspaceArtifactsDeploy` e `MonitoringDataRead`.

### 3. Primeiro teste

Use um iFlow de teste, num pacote de teste, que não faça mal subir em QAS.

1. No CPI de DEV, salve uma versão do iFlow (**Save as version**) e anote o número (ex.: `1.0.1`).
2. No Automation Pilot, abra o comando `TransportIflow` e clique em **Trigger**.
3. Preencha:

   | Campo | Exemplo |
   | --- | --- |
   | `packageId` | ID **técnico** do pacote em DEV (o que aparece na URL, não o nome) |
   | `artifactId` | ID **técnico** do iFlow |
   | `version` | A versão que você salvou, ex.: `1.0.1` |
   | `description` | Opcional. Vira o começo da descrição da request no cTMS |
   | `checkVersion` | Deixe `true` |
   | `resumeFrom` | Deixe `EXPORT` |
   | `trId` | Deixe vazio |

4. Acompanhe a execução. Cada passo mostra o andamento. Um transporte normal leva de 3 a 6 minutos.
5. No fim, a execução fica **FINISHED** e o output mostra `trId` (request importada), `actionId`, `runtimeStatus = STARTED` e `runtimeVersion`.
6. Confira nos sistemas: a request com a sua descrição no cTMS, importada no nó de QAS, e o iFlow `STARTED` em QAS na versão pedida.

### 4. Quando dá erro

A execução fica **FAILED** e a mensagem diz o que aconteceu. As mais comuns:

| Mensagem | O que fazer |
| --- | --- |
| `O pacote … não aparece no Content Agent de DEV` | Confira o ID técnico do pacote. Se estiver certo, o tipo Cloud Integration pode não estar ativo no Content Agent de DEV |
| `O iFlow … não aparece dentro do pacote` | ID técnico do iFlow errado, ou o iFlow está em outro pacote |
| `está na versão X em DEV, mas a execução pede Y` | Salve a versão Y em DEV, ou rode com a versão X |
| `Content Agent recusou … (HTTP 401)` ou `(HTTP 403)` | Key do `ManCas` errada ou da instância `standard` |
| `O export falhou no Content Agent: …` | O texto vem do Content Agent. Normalmente é destination `CloudIntegration` ou `TransportManagementService` no subaccount DEV |
| `cTMS recusou o import da request N` | Confira `qasNodeId` e se a request chegou na fila de QAS |
| `Import da request N terminou com status error` | Log da ação no cTMS (ID no texto) |
| `O CPI QAS recusou o deploy (HTTP 403)` | Faltam roles na instância do `ManCpiQas` |
| `ficou em ERROR em QAS` | Monitor > Manage Integration Content no QAS mostra o motivo (credencial ou parâmetro de QAS) |

**Retomar sem refazer tudo:**

- Falhou no import ou depois dele: rode de novo com `resumeFrom = IMPORT` e `trId` = ID da request (está na mensagem de erro ou no cTMS). Não faz export de novo.
- Só quer refazer o deploy: `resumeFrom = DEPLOY`.
- Execuções FAILED também aceitam **Retry** no Automation Pilot, que continua do passo que falhou.

**Não dispare duas vezes o mesmo iFlow ao mesmo tempo:** cada execução faz o seu export, então saem duas requests e dois imports.

## Erros de importação já resolvidos

| Erro na importação | Causa | Correção no catálogo |
| --- | --- | --- |
| `Invalid value for field 'commands.configuration.executors.input.environment'. Expected JSON type: String` | O Automation Pilot só aceita texto nos inputs dos executores | `environment` vai como JSON em texto, cada valor com `toEscapedJson`; `timeout` também em texto. O laboratório agora recusa o catálogo se isso voltar a acontecer |
| `Violation in field '…errorMessages[0].message': tamanho deve ser entre 0 e 256` | O texto de uma mensagem de erro (contando as expressões) passou de 256 caracteres | Mensagem do import encurtada; o gerador e o laboratório recusam mensagem acima de 256 |

## Erros de execução já resolvidos

| Erro | Causa | Correção |
| --- | --- | --- |
| `Content Agent recusou a leitura dos pacotes (HTTP 404) … No endpoint GET /v1/contentResources` | O `ManCas` apontava para um Content Agent que não é o de origem | Service key de uma instância **`application`** no subaccount **DEV** |
| `Script execution failed with exit code '126' … /usr/bin/cut: Argument list too long` (passo BuildExport) | A lista inteira de pacotes do Content Agent ia para uma variável de ambiente do script e passava do limite de 128 KiB | Só o pacote pedido vai para o script (filtro na expressão). O laboratório agora simula o limite e um tenant com 250 pacotes |
| `O pacote TesteJP não aparece no Content Agent de DEV` (passo BuildExport) | O valor de `packageId` não bateu com o `id` de nenhum pacote da resposta (em geral o nome foi informado no lugar do ID técnico) | `packageId` aceita o ID técnico ou o nome do pacote. Se ainda assim não achar, a própria mensagem de erro lista os campos da resposta e os pacotes parecidos (id / nome / tipo); lista vazia = tipo Cloud Integration inativo no Content Agent de DEV |
| `O pacote TesteJP não aparece …` mesmo com o ID certo; a mensagem mostra `TesteJP / Teste JP / package` | O tenant devolve `subType: "package"`, e o script só aceitava `IntegrationPackage` (valor da documentação) | O tipo e o subType não barram mais; o export repassa os valores exatamente como o Content Agent listou. Mesma correção no script Groovy do CPI (`TRP_02`) |
| `O iFlow TesteJP não aparece dentro do pacote TesteJP … 1 componente(s): 8f2797c4… (IFlow 1.0.0)` | No tenant real o `id` do componente é um GUID do Content Agent; o ID do iFlow no CPI vem no campo `name` | O iFlow é procurado pelo `id` e, se não achar, pelo `name`. O export manda o GUID; o deploy em QAS continua usando o ID do CPI. Mesma correção no `TRP_02` |
| `Content Agent recusou o export (HTTP 400): requestor: Allowed values are alphabets, spaces and [_,-] symbols` | O campo `requestor` do export tinha parênteses | `requestor` agora é `Automation Pilot - transporte manual CPI`. O simulador do laboratório passou a recusar igual ao tenant. O `TRP_02` do CPI já usava um valor aceito |
| `Content Agent recusou o export (HTTP 400): id: should not be empty.` | O corpo do export era montado à mão com só alguns campos do pacote e do iFlow | O pacote e o iFlow vão com todos os campos exatamente como o `GET /v1/contentResources` devolveu (só a lista de componentes é trocada pelo iFlow pedido). Se o export ainda for recusado, a mensagem mostra o corpo enviado. Mesma mudança no `TRP_02` |
| Mesmo erro `id: should not be empty.`, com o corpo completo à vista | A listagem devolve rótulos de tela (`type: "Cloud Integration"`, `subType: "package"`), e o esquema do export (api.sap.com) não aceita espaço e usa `CloudIntegration` / `IntegrationPackage` | O export manda só os campos do esquema, com `type` sem espaço e `subType` `package` → `IntegrationPackage`. Mesma mudança no `TRP_02` |
| `id: should not be empty.` com o corpo já igual ao esquema (variantes GUID, NAME, PACKAGE e com `transportUser`) | O serviço real exige campos que o api.sap.com não documenta. Capturados no F12 do Content Agent UI (export que funciona): `id` no topo do pedido (a tela manda um número curto), `version`, `exportMediaType: MTAR`, `transportDestination: TransportManagementService`, `isModifiable: false` e `mtaDescriptorSpecific` | O export manda esses campos; o `id` é um número de 6 dígitos gerado na hora. Mesma mudança no `TRP_02`. Diagnóstico: comando `CheckCas` (transportModes, activities e operação de um activityId) |
| `Content type CloudIntegration not supported.` | A troca de `Cloud Integration` por `CloudIntegration` (feita por causa do pattern do esquema) estava errada: o serviço só aceita o rótulo que a própria listagem devolve | `type` e `subType` vão exatamente como a listagem devolveu (`Cloud Integration` / `package`), e o rótulo vai também em `contentType`, como a tela faz. Mesma correção no `TRP_02` |
| `Import terminou com status running no cTMS` (passo WaitImport, na primeira consulta) | O Automation Pilot avalia o `validate` a cada repetição do `repeat`, não só no fim. Com o validate exigindo `succeeded`, a primeira consulta (`running`) já reprovava o passo | Nos passos de espera (WaitExport, WaitImport, WaitDeploy) o validate só reprova estado final ruim (export FAILED, import error/fatal, iFlow ERROR ou versão errada); estados intermediários passam e o `repeat` continua. O emulador do laboratório passou a validar a cada repetição (regra S7) e o catálogo anterior falha nele, como no tenant |
| WaitDeploy fica esperando com o iFlow já `Started` em QAS | A conferência de "deploy novo" comparava o `DeployedOn` com `.execution.metadata.startTime`, e no tenant essa comparação não bateu (formato do startTime diferente do suposto; sem logs de execução não deu para ver o valor) | Passo novo `DeployClock` (Node) marca a hora em ms logo antes do deploy, e o WaitDeploy compara o `DeployedOn` com essa marca. Para ver o Step Output dos passos, ligue os logs de execução ao disparar o comando |
| WaitDeploy continua esperando mesmo com o `DeployClock` | O `CheckQas` mostrou que o CPI devolve `DeployedOn` em ISO UTC sem "Z" (`2026-12-18T13:20:57.338`), não `/Date(ms)/`. A conversão para número falhava e a conferência nunca fechava (o `startTime` do AP vem em ms, estava certo) | O `DeployClock` devolve também `since` (agora − 2 min) em ISO UTC no mesmo formato, e a conferência compara os textos. O simulador do CPI passou a devolver `DeployedOn` em ISO, como o tenant. O `TRP_02` do CPI já aceitava os dois formatos |
| `Campos inválidos: ID do iFlow 'ServiceNow - Holerite Meses'` | O iFlow só aceitava ID técnico (sem espaço); o DS manda o nome de tela | `packageId` e `artifactId` aceitam ID técnico **ou** nome de tela (sem diferenciar maiúsculas, acentos e espaços repetidos). No export o iFlow é achado na lista do Content Agent; antes do deploy, passos novos `QasPackages` → `PickPackage` → `QasArtifacts` → `PickIflow` acham o ID técnico no CPI de QAS (deploy e runtime só aceitam ID). O Output traz `iflowId`. A chave do `ManCpiQas` precisa de leitura de pacotes (`WorkspacePackagesRead`) |

## O que foi testado

O laboratório em `lab/` roda este catálogo (o mesmo JSON que você importa) num emulador do Automation Pilot, com HTTP de verdade contra os simuladores de Content Agent, cTMS e CPI QAS do laboratório do CPI (`../../cpi-iflows/lab/`). Os scripts Node.js rodam no Node 22 de verdade.

```bash
cd lab && ./run.sh        # 13 cenários, 54 conferências
```

Cenários: caminho feliz, descrição informada, versão diferente em DEV, pacote/iFlow/versão inválidos, export com falha, request atrasada na fila, `transportRequestID` atrasado, import com erro, iFlow em ERROR em QAS, mesma versão já em QAS, erro passageiro, key sem scope `export`, retomada pelo import e só deploy.

**O que só o seu tenant confirma:**

- Que o `HttpRequest` do Automation Pilot faz o OAuth sozinho com `tokenUrl`/`clientId`/`clientSecret` e não falha sozinho em HTTP 4xx/5xx (o catálogo deixa a validação de cada passo decidir).
- O comportamento real do Content Agent: valores de `state` além de `FINISHED`, quanto tempo o `transportRequestID` leva, e se ele aceita exportar só um iFlow do pacote.
- As expressões usam só funções da lista "Supported Expression Elements" do SAP Help, mas nenhuma foi avaliada pelo motor real ainda.

Se a primeira execução falhar num desses pontos, me mande a mensagem de erro e o output do passo (sem secrets) que eu ajusto o catálogo.

## Arquivos

| Arquivo | O que é |
| --- | --- |
| `cpiman-catalog.json` | O catálogo para importar (gerado, não edite à mão) |
| `gen_manual.py` | Gera o catálogo. Rode de novo se mudar o script |
| `scripts/build-export.js` | Script Node.js que confere pacote, iFlow e versão e monta o pedido de export |
| `lab/` | Cenários e `run.sh` |

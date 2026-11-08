# Estado para a próxima sessão — 7 de novembro de 2026

Delta08-11: commit `766528d` assinado e publicado em develop; CI42430488112
PASS, incluindo dev PostgreSQL/REST/MCP. PR draft#1 existe, sem merge:
https://github.com/PedroMglo/personal-document-knowledge-platform/pull/1 .
Bundle Git desse commit conferido no SanDisk, sem segredos ou dados operacionais.
Assinatura nativa por SSH_ASKPASS temporário do projeto/Zenity funcionou com os
hooks/YubiKey ativos; não foi alterada a configuração global de autenticação.

Foi fechado um caso novo de versões Paperless3.4.0 no cloneQA18090: um documento
sintético, duas versões, mesmo OCR/ID raiz, owner/ACL/tags preservados, download
da versão mais recente correto. O consumidor agora inclui versões/checksums na
metadata_revision e expõe paperless_version_id verificado. Divergência detalhe/
metadata falha fechada. Fixture na reciclagem; zero PIF/IA/produção. Ver
[contrato e âmbito](PAPERLESS_VERSIONS.md) e
[recibo](../validation/paperless-versions-20261108.json). O cálculo novo precisa
de reconciliação autorizada antes da adoção da imagem. Não repetir este caso.

PIF publicou preparação em docs/LLM_BUDGET_3H.md: dev0.6.1 isolado8766 e
candidata0.6.2, produção ainda0.6.0; batch10800 separado de chamada1800 e
execution.max_attempts1. Falta handoff para recursos QA novos e runtime final;
não adotar o checkout como versão ativa. Wrappers/hashes de manutenção e
TimeoutStartSec precisam de alinhamento antes de admitir o novo lote integral.
Esse alinhamento foi entretanto aplicado: plano consumidor3, helpers5343208d/
7d252d46, drain14400/outer21600 e systemd7h/stopinfinity, sem nova captura ou restart.
Sysworkspace fonte/procedimento atualizados, commit assinado ainda pendente.
Novo destinoQA e2e_budget_home_bf817029 e projeto knowledge.qa009.home.bf817029
preparados/entregues, sem job. Bundle só em local/development/pif-long-document-qa/
handoff; não expor parent/state ou ownersDSNs ao worker. Ver
[percurso longo e budgets](LONG_DOCUMENTS.md). PIF precisa devolver o handoff
dev/caller/perfis antes da submissão. Não reutilizar o control/tokens QA antigos.
O contexto permanente pif.md foi lido após a nova instrução global: PIF é a
framework obrigatória de ingestão; fixtures/testes de engenharia não são ingestão
documental. Não criar um conector/worker alternativo Knowledge.

Continuação07/08-11: a fonte PIF já tem `batch_timeout_seconds` até10800 no schema
em preparação, mas ainda não há handoff/runtime novo aceite. Preservar os pins
ativos e não inferir que o aumento está em produção. A origem Drive é da PIF,
como o proprietário voltou a confirmar. Webhook direto PPL→HTTPS API deu recusa
no container, enquanto host loopback/HTTPS deu200; zero alterações de rede/token/
workflow foram aplicadas. A reconciliação a cada60s continua o percurso automático.

Delta atual: backup diário instalado PASS/exit0, checkpoint `37fe0313…01b4`,
ciphertext/cópia SanDisk `efce04bc…9d08`, reconciler retomado e status READY.
Ver [recibo](../validation/coordinated-backup-20261107.json) e
[PIF-OPS-008-003](incidents/PIF-OPS-008-003.md). Há preflight oficial antes da pausa
do reconciler e recuperação estritamente limitada a uma recusa sem captura;
18 testes dirigidos PASS, incluindo recusa antes de parar writers e estado de
falha que prevalece sobre PASS antigo. Imports dos helpers de adoção/rotação
ajustados ao módulo de contrato; `make renew-pif-credentials` confirmou
OWNER_MANAGED_ROTATION sem emitir identidades. Não repetir a captura ou os pilotos sintéticos.

Prova real final integral FALHOU por orçamento: `scripts.validate_final_real`, estado em
`local/production/central-pilot-20261104/final-real/`, run
`f1be39601a9b406e9685914631c58b4c`, DOC-003/83páginas, timeout lote1800s e
retries automáticos até attempt3. Cancelado oficialmente; ver
[incidente009](incidents/KNOWLEDGE-AI-BUDGET-009.md). Não repetir lote integral.
O emissor
oficial PIF renovou quatro perfis QA24h; receipt privado
`qa-final-validation-20261107.private.json`. Produção usa os diretórios estáveis,
que não foram alterados. Falta completar SQL/auditoria e clientes REST/MCP desta
prova, depois retirar os quatro atores QA temporários pelo helper oficial.

Os processos session85740 e watcher54815 terminaram com erro/sem aprovação.
O proprietário substituiu a proposta de seleção pelo pedido explícito de3h e
análise integral. Pedido aprovado/entregue ao agente PIF para política por etapa,
fila separada, chamada individual, heartbeat/progresso e cache/retoma verificável.
Contrato atual limita3600, portanto aguardar evolução oficial; não aplicar10800
silenciosamente nem lançar outro lote antes do handoff. Monitor QA agora permite
espera4h com margem, conserva run_id e cancela retry inesperado só neste ensaio.
Não enfraquecer succeeded/SQL/ACL/GPU. Publicação estável bloqueada no gate.

Repositório privado criado/publicado: PedroMglo/personal-document-knowledge-platform.
O pedido de fecho com tags/releases autorizou essa publicação Knowledge; a
suspensão PIF permanece. Hooks e assinatura SSH/YubiKey preservados. Commit inicial
assinado `753670e` em main e correção assinada `397e168` em develop. CI remoto
42424218599 PASS: Python3.11/3.14, lint/unitários/docs, build único e dev real
PostgreSQL/REST/MCP. A primeira tentativa falhou no quoting do healthcheck Docker;
a correção passou. O CI inicial duplicado em main foi cancelado, não certificado.

Tag SSH `v0.3.0-rc.1` verificada local/GitHub e release publicada pelo workflow
42425049836, com os mesmos bytes dev: imagem `sha256:2f5d5d1e5c33444beaea13862cc5bce69962b6b959506ec356b97b2cb2d71081`.
Não aplicada em produção; stable gate permanece false. Candidato em
`local/releases/candidate-397e168419eb0085de2f3443f9bc37cc177df8ca/`.
GitHub recusou branch protection HTTP403 por plano privado; não alegar proteção
ativa nem tornar o repo público. O conector GitHub não vê este repo novo (404);
CLI gh autenticada funciona. PR draft#1 foi entretanto criado; não houve merge.
A sessão não tem SSH_AUTH_SOCK; o proprietário fez os primeiros commits e tag no
terminal nativo, sem desativar assinatura. A assinatura seguinte funcionou com o
askpass nativo temporário descrito acima. Evitar comandos longos partidos: usar
`cd` separado e `git commit` curto. Não reescrever a release assinada.

Alteração seguinte está em develop: portal sem JSON técnico, capabilities por
sessão autenticada, ações de revisão/escrita ocultadas para leitores e links de
fonte. Endpoint `/v1/session` testado; revisão visual sintética observou login,
pesquisa, cartão documental e markup malicioso apresentado como texto. Não foi
um teste RAG/LLM. Servidor18379 e perfil/janela Brave temporários ENCERRADOS;
nenhuma nova interface dev ficou ligada. Alteração ainda não aplicada a produção.

Pedido novo: só a pasta Drive indicada pelo proprietário e descendentes, com
origens adicionais configuráveis no futuro e execução manual/automática PIF.
Inventário privado `local/production/drive-intake/inventory.private.json`:
31ficheiros/9subpastas,21PDF/5JPEG/2Sheets/1Doc/2MP4. Metadata apenas; zero imports
novos ou inferência. Não copiar auth do conector ChatGPT. A procura estática PIF
não encontrou Google Drive/OAuth; pedido COORD010 entregue por queue/resume,
ACK/implementação ainda pendentes. Contrato de recibo proposto em
`contracts/archive-intake-receipt-v1.schema.json`; ainda sem transporte acordado.
Ver [automação e fontes](AUTOMATION_AND_SOURCES.md). Manter Drive→PIF→Paperless→OCR→PIF
como percurso, sem conector/motor genérico paralelo Knowledge.
Uma chamada raw ao conector cloud gerou referência privada sem texto/base64;
não foi materializada/usada pela PIF. Caminho suspenso e proprietário informado;
retenção remota não certificável. Ver [incidente Drive010](incidents/KNOWLEDGE-DRIVE-010.md).
Não repetir raw fetch por ferramentas cloud. Usar a conexão nativa PIF.

Limpeza da vista de produção concluída:17→3documentos ativos.14fixtures conhecidas
na reciclagem recuperável, três reais com título original. IDs/OCR/ACL/owner e
ficheiros originais preservados; GETs completos conferidos. Plano/restauro e
journal PASS em `local/production/interface-review/cleanup-{plan,result}.private.json`.
Não esvaziar trash nem repetir limpeza. Os clones QA e provas históricas não
mudaram. Reconciler produção mantém as regras de aprovação; esta limpeza não
concedeu partilhas nem aprovou fontes.

QA correto: PostgreSQL `pdkp-lab-postgres-1`/55439 e clone
`pdkp-restore-v4-paperless-1`/18090 com o seu broker v4. Outros clones históricos
também reservam18090 e têm contas diferentes: **não os escolher pela porta**.
O clone `pdkp-production-restore-paperless-1` foi brevemente retomado para
diagnóstico e voltou a ser parado sem mudanças de dados/ACL. A produção é
`pdkp-production-paperless-1`/18080. Os originais são intocáveis.

Portal/API remoto: proprietário confirmou autenticação noutro dispositivo.
README e DAILY_USE incluem `make -C /caminho/do/projeto portal-token`, para evitar
executar esse target em sysworkspace. MCP por cliente real local/HTTPS já PASS;
outro dispositivo MCP é verificação adicional NOT_RUN, não nova bateria obrigatória.
Após os resultados, atualizar relatório/recibos/pacote de fontes e cópia SanDisk;
não repetir o pacote de software/modelos de10GB nem os restauros já aprovados.

O checkpoint de4 de novembro abaixo permanece histórico.

Começar por [PRODUCTION_EXECUTION_20261104.md](PRODUCTION_EXECUTION_20261104.md),
[recibo sanitizado](../validation/production-20261104.json), [README](../README.md)
e [relatório E2E](../E2E_VALIDATION_REPORT.md). O proprietário autorizou P1/P2/P3
até produção; o checkpoint abaixo antecede a publicação Knowledge descrita acima.
Commits/tags/push PIF permanecem suspensos. A integração
necessária do anfitrião tem commits focados assinados em sysworkspace.

* Paperless18080/API18081/MCP18082, PostgreSQL5432/mTLS, HTTPS privado8444/8445/8446.
* PIF central core0.6/SDK0.3.4 e auditoria oficial `SDK.audit()`. Nenhum motor PIF
  paralelo Knowledge; a antiga API QA0.5 foi parada e preservada.
* Runtime dedicado `pdkp-inference`, backend sem rede, GPU obrigatória e dois
  modelos/digests fixos. Não alterar o Ollama global ou workloads alheios.
* Reconciler ativo com fontes inicialmente zero por ACL/opt-in. Não ampliar
  partilhas, remover sensibilidade ou promover QA para aparentar dados de produção.
* Quatro diretórios RO runner/verifier geridos pela PIF; rotação automática ativa.
  Nunca reutilizar os perfis iniciais revogados de `issued/` ou copiar tokens.
* Backup diário03:15, recovery/alerta e SanDisk verificados; quatro dumps restaurados
  em bases novas com todos os dados/sequências iguais. Chave de produção guardada
  pelo proprietário no KeePassXC; chave QA histórica sem confirmação.
* Pilotos finais de dois domínios passaram integração real GPU/SQL/REST/MCP;
  cobertura semântica PARTIAL. Provas com documentos reais e Office estão nos QA
  históricos. API/MCP remoto por outro peer continua NOT_RUN.

`make production-status` é uma consulta sem inferência/jobs. Ler o journal antes
  de recuperar uma manutenção; alterações no hook PIF/callback invalidam o plano
  fixado por hash e exigem revisão explícita. Não repetir baterias completas ou
  backups antigos: o proprietário pediu para eliminar testes redundantes.

O histórico abaixo preserva decisões anteriores e não substitui o estado atual.

---

# Handoff para o segundo agente (Paperless + Knowledge)

1. Começar por `docs/CODEX_FULL_IMPLEMENTATION_PROMPT.md`, que é a missão completa.
2. Auditar os ficheiros existentes e corrigir problemas antes de executar migrações.
3. Implementar neste repositório apenas a plataforma documental/de conhecimento. A PIF é outro projeto e poderá ainda estar em desenvolvimento.
4. Fazer preflight de leitura no PostgreSQL/Fedora/Tailscale; usar ambientes descartáveis para testes. Não alterar serviços reais sem aprovação.
5. Entregar testes de ponta a ponta, API/MCP, documentação, procedimentos de backup e um relatório de funcionalidades verificadas.

## Histórico — 2026-11-03

Parecer PIF sobre v3 recebido: metadata resolvida na preparação; desenho do
piloto proposto16/10eventos, cap20, uma fonte VISÍVEL por projeto, namespace fresco,
attempt1/zero concorrência e recolha imediata. Não há aprovação nem medição live.
Ver [PIF_PILOT_DECISION.md](PIF_PILOT_DECISION.md). Não criar v4 nem repetir
contratos/testes só para acusar receção; o próximo passo é decisão P1 delimitada,
incluindo risco residual, backup e exceção de um commit sysworkspace. P2/P3 e
instalação do candidato Knowledge continuam sem autorização.

PIF confirmou independentemente os contratos v2; apontou a flag de arquivo que
poderia não vir no detalhe. [Delta v3](PIF_ONBOARDING_V3.md) preparado: get_document
obtém metadata/ explicitamente com mesmo token/API/origem, combina só booleano
has_archive_version e falha SourceUnavailable quando não a pode verificar.
15casos locais de transporte PASS, sem chamadas live/SQL/LLM. V2 preservado;
novo manifesto e301e11f..., novo recibo validation/pif-onboarding-v3-metadata.json.
Não repetir revisão dos12contratos. Janela de auditoria100eventos continua gate
sem budget certificado. Código e pins/imagem de produção NÃO atualizados.

**Novo candidato, não implantado:** a revisão estática PIF007 foi tratada em
[PIF_ONBOARDING_V2.md](PIF_ONBOARDING_V2.md). Doze datasets completos com schemas,
mappings/template revision1, tipos SQL/DDL público e hashes coincidentes com v1.
Gerador v2 lê só fontes públicas; v1 a5608d68... foi preservado. Código ganha
submissão efémera por /v1/runs modeplan/submit, template pin/TTL, verificador
separado e distinção de arquivo ausente/OCRdeferred/revoke. Verificação local
dirigida passou; runtime PIF0.6/sandbox/SQL NOT_RUN. Não aplicar o candidato só
para repetir QA: transporte, identidades/P1P2P3 e prova de auditoria continuam gates.
has_archive_version entrou em metadata_revision; a versão candidata requer
reconciliação autorizada dos índices existentes. Imagens ativas continuam fe044317...
anteriores a esta alteração. Não alterar pins, serviços, rede ou fazer commits.

COORD-007 recebida também diretamente no chat. Preparado inventário offline de
dois domínios/doze destinos/três pacotes com hashes, sem rede/SQL ou testes novos:
[PIF_PRODUCTION_HANDOFF.md](PIF_PRODUCTION_HANDOFF.md). Constatada incompatibilidade
de scopes: reconciler faz plan/register, que exigem pipelines:write; o runner
diário proposto não o concede. Resolver no consumidor antes de P2/ativação;
preferir opção efémera explicitamente revista, ainda não implementada/testada.
Não aumentar scopes automaticamente nem tratar ranges SDK como prova de sandbox.

**Atualização de fecho desta sessão:**72 testes unitários passaram. Office/EML
passou PIF/IA/Typed Outputs/SQL/vetores nos cinco formatos; qualidade factual
PARTIAL4/5 com processor candidato1.1.1, sem promoção. Seis casos REST e resposta
MCP passaram, incluindo unknown sem número de série documentado. O guard novo
impede confundir códigos documentais com esse campo. OCR deferred, namespace
estranho e consultas dos domínios restaurados v4 também passaram com SQL real.

Imagem de código offline `fe044317d9c4bc314e5d4ca07bfb60dbdc31ea84139244ae06ec67cc38081ce2`
contém o guard e foi aplicada: API/MCP de produção e quatro serviços QA PASS,
com autenticação/HTTPS/fontes conferidos. Recibos em
`application-image.latest.private.json` e `application-update.latest.private.json`.
Não repetir baterias completas: o proprietário pediu explicitamente para parar
testes redundantes. Uma repetição privada adicional foi interrompida; não a
contabilizar como PASS. Verificar só o componente alterado.

COORD-007 recebida: PIF criou separadamente `ingestion_control` e duas roles,
por autorização própria, estado CONTROL_READY; não foram criadas pela Knowledge.
API/worker centrais continuam sem promoção. Candidata0.6.0/SDK0.3.4 corrige
PIF-SEC-2026-001; não promover0.4/0.5 como sandbox de código/parser não confiável.
Pins Knowledge0.5.0/SDK0.3.3 preservados até revisão conjunta; novos testes de
processamento não devem reutilizar o sandbox antigo. Ver coordenação007.

Chaves: o proprietário escolheu KeePassXC e fará a cópia manual dos dois anexos
indicados em [RECOVERY_KEYS.md](RECOVERY_KEYS.md). Não abrir/modificar o cofre.
Custódia independente só muda de pendente depois de confirmação explícita.
Complemento final cifrado36ficheiros `pdkp-20261103T232341046536Z.enc` verificado
e relido no SanDisk; não é novo dump das bases. ACK007 entregueexit0/queuedtrue.
Configuração final e pacote de fontes: consultar os apontadores locais atuais;
não confundir complementos de configuração com novos snapshots das bases.

O texto seguinte é o checkpoint anterior; esta atualização e os recibos atuais
prevalecem quando há diferenças.

Commits suspensos. O proprietário autorizou e aplicámos quatro bases e nove roles
no PostgreSQL pessoal já existente em5432, sem alterar HBA/TLS. mTLS por role,
TLS1.3/verify-full e isolamento SQL passaram. Catálogo home/personal migrado;
conhecimento novo vazio. Paperless migrado:17docs visíveis à identidade de verificação, contas/passwords/ACL/tokens e
três originais/OCR preservados. Imagem portuguesa pronta, Valkey/Tika/Gotenberg
internos, API18081/MCP18082 com credenciais novas, clientes reais/nove ferramentas
e negações cruzadas PASS. Perfis main/review/personal atualizados. Legado parado,
conservado. Quatro source050 QA na imagem final com regressão REST/MCP PASS.

Reconciler de produção NÃO iniciado; exige profile indexing e bindings PIF.
PIF-PRODUCTION-COORD-006 respondido pelo proprietário; receção confirmada por
mensagem efetivamente entregue. Não existe PIF de produção aprovado. Demo0.4.0
não substitui os pins core0.5.0/SDK0.3.3; checkout0.6/SDK0.3.4 não publicado
não é release. A autorização das quatro bases não cobre o controlo PIF.
Não editar núcleo PIF nem criar outro worker persistente dentro de Knowledge.
NVIDIA RTX4060/8GB voltou a estar operacional; teste sintético GPU local com
Qwen8B e embedding1024 passou, sem rede/CPU/cloud. Não atribuir essa recuperação
a um rescan executado pelo agente. Nenhuma alteração PAM/drivers/firmware.
Três listeners Serve8444/8445/8446 aplicados pelo proprietário; TLS/login/REST/MCP
e negações passaram. Login Paperless também confirmado noutro dispositivo da
tailnet. Proton/firewall/configuração alheia preservados, Funnel ausente. Fonte
do anfitrião em sysworkspace/docs/reviews/2026-11-03-pdkp-tailnet-https.md, sem commit.

Checkpoint QA v4:11DBs/4dirs, ambos controlos PIF restaurados emPG, Paperless/OCR/
3originais e Office5formatos PASS. Ciphertext no SanDisk. Backup da configuração
nova:4DBs restauradas em destinos QA novos com hashes iguais,4dirs,186ficheiros,
SanDisk SHA PASS. Ver backup.latest.private.json para o estado do ensaio web
posterior. Chaves fora do disco externo; custódia independente continua pendente.

Ver PRODUCTION_CUTOVER.md, PAPERLESS_GUIDE.md e E2E_VALIDATION_REPORT.md.
Originais/texto/imagens/tokens nunca devem ser impressos em ferramentas cloud.
As secções abaixo são histórico e não substituem este estado.

## Continuidade de validação local — 2026-11-01

Ler E2E_VALIDATION_REPORT.md para o estado atual, sem confundir provas históricas.
Core PIF é propriedade do outro projeto: não o editar. QA usa wheel0.4.1 assinado
e SDK0.3.2; o documento privado passou em0.4.0 com51propostas/144vetores. Novo
processor genérico1.0.2 passou PDF nativo sem archive de duas páginas, incluindo
página2 em SQL/pgvector/pesquisa. Fixture nova posteriormente retirada da indexação.

Restauro v3 de nove bases e controlo PIF0.4.1 passou no mesmo PostgreSQL existente:
51propostas baseline,2+2factos genéricos,39Gemma/35QwenVL,144vetores em cada ensaio
real,3originais SHA256/OCR/sanity,7tabelas de controlo e5runlinks. Clones parados,
bases/ficheiros preservados, serviços principais ativos. Checkpoints v1/v2 retidos.
Não criar outro servidor nem eliminar volumes. Offsite/custódia/agenda pendentes.
Originais, texto, imagens, tokens/passwords e saídas completas de inferência nunca
devem sair do anfitrião nem ser impressos em ferramentas cloud.

Ambos os downloads TERMINARAM e os13blobs foram SHA256/tamanho verificados.
Container pdkp-model-download parado; modelos não promovidos ao Ollama global.
Qwen3-VL4B e Gemma4E2B foram comparados sintéticos e no DOC-003 real pela PIF0.4.1:
35/39propostas respetivamente,16callsGPU/16JSONválidos cada,144chunks/vetores.
GemmaREST8/8;QwenVL7/8 e503failclosed na pergunta financeira sem citações.
Visão real QwenVL página65:duas tentativas locais,zeroentidades. Não declarar
extração visual integrada na PIF. BaselineQwen8B51/144/144 eREST8/8 mantém-se.
Detalhes em MODEL_ASSESSMENT.md e E2E_VALIDATION_REPORT.md.

Worker SIGKILL pós-primeirocommitPG recuperou lease/attempt2 sem duplicações,
controlo tambémPG, apenasdados sintéticos:worker-recovery/result.json. Sem IA neste
teste; não prova estabilidade de saída não determinística entre vários targets.
A DB de crash/recovery foi criada depois do checkpoint v3 e não está nesse arquivo.

Histórico anterior à release: agente PIF contactado; nessa altura0.5 em desenvolvimento, com
partições/fences/datasetsduráveis, ainda sem wheel/tagimutável. Manter0.4.1, não
usar checkout mutável/patches internos/ETL paralelo. Retestar duasfontes144×1024,
recuperação/revogação só depois da release. Sessão proprietária:
01a18edd-632f-7e83-9228-4adde5f9d5c7. Incidente004 estava BLOCKED nessa altura; foi resolvido no reteste0.5 descrito abaixo.

Gates principais: capacidade PIF por fonte/janela, Office sem conversores validados,
visão/groundtruth/revisão humana, deploymentpessoal/tailnet/offsite não aplicado.
Git da workspace indisponível; não contornar essa restrição nem desativar
assinatura/hooks. Empacotamento QA por scripts/package_candidate.py sem dados de
runtime não substitui commits ou releaseassinada.

## Atualização posterior — integração0.5 concluída no QA

O estado de release0.5 pendente acima é histórico. Ver PIF_0_5_VALIDATION.md e
E2E_VALIDATION_REPORT.md: tag assinada/wheels verificados, SDK0.3.3 vendorizado,
API0.5 em18766/PIF_HOME separado, baseline0.4.1 preservada. Duas fontes sintéticas
144páginas→288vetores1024,2callsLLMGPU; SIGKILL pós-primeirocommit recuperou
attempt2 sem repetir IA. initial-result.json preserva o primeiro run; result.json
atual é após nova versão de A. Revogação/update preservaram B e callback obsoleto
não revogou a geração nova. Documento privado0.5:51propostas/144chunks/vetores,
16callsGPU; REST8/8/MCP9tools4consultas. Generic REST3/3/MCP4consultas passou.

Estados: local/e2e_real/source050 e source050-real. Bases novas
e2e_source050_0e6571f4 e e2e_source050_real_b188b140 no55439 existente. Controlo0.5
ainda SQLite development. Migrações home010/generic009 só nas bases novas; não
migrar dados pessoais ou controlos0.4.1. Imagem source050-v2 c5e7b557... inclui
SDK0.3.3/migrações e correção de callback obsoleto. BackendQA4serviços18220–18223.

Backup oficial0.5 pif-backup/3 e restauro separados passaram12tabelas/5datasets,
identidades excluídas; usar migrate, não init, antes de restore vazio. Checkpoint
conjunto v3 de9DB é anterior a estas duas bases e novos PDFs. Falta novo restauro
conjunto atualizado, além de conversores, revisão humana/visão, tailnet/offsite,
produção pessoal e Git. Não declarar a missão integral aprovada.

O caso OCRdeferred/partially_succeeded no consumidor ainda é NOT_RUN; o reconciler
Knowledge atual ativa apenas succeeded. Tratar essa política antes de certificar
operação diária resiliente. Relatório novo e imagemv2 não alteram esse limite.


## Continuação 2026-11-02

Ver PRODUCTION_CUTOVER.md e último capítulo E2E.58 testes unitários/Ruff; novos
scripts e2e_source050_restore/e2e_domain_isolation/e2e_faults_050. Restauro de três
bases + controlo PIF em PostgreSQL passou com hashes de valores e consultas; não
é snapshot global Paperless atualizado. Cópias cifradas v3/complemento no SanDisk
/mnt/sdisk-ssd-ext/personal-document-knowledge-platform/backups, hash verificado,
sem chaves. Estado privado source050-recovery.latest e sandisk-backup.private.
Não sobrescrever arquivos, destinos restore_* ou diretórios anteriores.

Reconciler corrigido para tentar todos os domínios e agregar falhas; CLI sync
agora default pif. Fontes/testes mudaram, containers NÃO reconstruídos. O default
legado exige --mode local. Atualização importante para a próxima imagem.
Teste real com binding ausente seguido do genérico saudável passou; nenhuma
nova inferência nesse teste. Falhas HTTP têm baseline local GPU/cinco citações,
503 nas três dependências e hashes SQL intactos. Artefactos faults050.latest.

Docker default deu permission denied; pedido require_escalated foi rejeitado por
sandbox_approval=false. Não contornar através de daemons, sessões ou execução PIF.
Foi pedido ao proprietário ativar acesso Docker na sessão, ainda pendente.
Tailscale leitura disponível; Serve/Funnel vazios, portas8444–8446 observadas livres;
plano/snapshots privados em local/production. Não aplicar sem autorização expressa
e commit sysworkspace. Nenhum anfitrião/serviço global/VPN/firewall foi alterado.
Git do projeto continua indisponível. Não declarar conclusão integral.

# Callback de backup coordenado — operação Knowledge

Contrato PIF: `pif-coordinated-backup/1`, manifesto
`pif/backup-callback/v1` (`contracts/pif-maintenance-callback-v1.schema.json`, na revisão histórica).
É uma CLI local do owner PIF. API, worker, registry, control DB, lock e leases
continuam na PIF; Knowledge não recebe as suas credenciais de controlo.

## Estado verificado em7 de novembro

O serviço diário instalado concluiu uma captura nova, com
`SUCCEEDED/callback SUCCEEDED/RESUMED`, exit0, retoma do reconciler e diagnóstico
`READY`. Cópia SanDisk conferida, sem novo restauro SQL ou repetição dos pilotos.
[Recibo sanitizado](../validation/coordinated-backup-20261107.json).

Checkpoint:
`37fe0313961a576da2d07a139ed4f63b520b1ca3f401ba31b6ee5a30ccd201b4`.
Ciphertext/cópia:
`efce04bcfc4593ac0182c146b50f6c3a56716c10605f728cb790a0d9cc9e9d08`.

Uma tentativa anterior foi recusada antes da captura e conservada como falha;
ver [PIF-OPS-008-003](incidents/PIF-OPS-008-003.md). O wrapper verifica agora o
status oficial antes de parar o reconciler. O diagnóstico considera também o
journal do coordenador: um backup antigo recente não esconde uma manutenção
falhada ou uma recuperação incompleta.

## Primeiro ensaio do delta em4 de novembro

Manifesto `knowledge.daily@1` TRUSTED na PIF, SHA `f6016763…49c71`;
adaptador por hash `295bb5e3…9918`, que fixa o callback Knowledge
`0dbc657c…a76df`. Helper final revisto `6a12efc…4e92`, schema `232d3c19…3189`.
O candidato local gerado antes da publicação do adaptador está preservado e não
é executado. Não se substitui uma revisão imutável por bytes diferentes.

Preflight real por FD, ambiente mínimo, Docker e IPC local passou sem captura.
Guardas dirigidos do consumidor passaram. A primeira chamada foi recusada antes
de criar journal/checkpoint, no incidente
[PIF-OPS-008-002](incidents/PIF-OPS-008-002.md). Depois de libertado o hold PIF,
a mesma operação concluiu **SUCCEEDED/callback SUCCEEDED/RESUMED**. Foi realizada
uma única captura, cifrada/autenticada e conferida no SanDisk. Reconciler,
serviços e timer estão ativos; próxima execução5 de novembro03:19WET.

Checkpoint deste percurso:
`8c7f365a0fc6dd5ebaae1253bd04635d1e9729a590be094875db8b7c927c15be`.
Ciphertext/cópia iguais:
`6cea81f91d81fb50c99ed96f85b0d64f52fdeb82c6befe244b25f4fad014b703`.
O ensaio verificou o percurso novo, sem reexecutar inferência, pilotos anteriores
ou restauros SQL já aprovados. Não é uma nova certificação de restauro.

## Fluxo diário

1. `scripts.run_daily_backup` valida hashes/plano, chaves e destinos próprios,
   adquire só o lock Knowledge e pausa o reconciler original.
2. Invoca uma única operação `production_backup.py run`, em cwd PIF, com
   `callback_ref` e owner único. O hook central mantém o seu lock/lease durante
   drain, checkpoint oficial, callback e retoma.
3. O adaptador aprovado recebe apenas path/SHA do checkpoint. Reconstrói os
   metadados de sessão UID para Docker/systemd, sem herdar PIF/PG/controldsns.
   Invoca o módulo Knowledge com o seu cwd/interprete e hash fixo.
4. O callback verifica a janela, faz dump das quatro bases/diretórios e configuração,
   cifra, autentica os bytes e confere a cópia SanDisk. DSNs/chave permanecem no
   processo próprio; stdio PIF é DEVNULL e a prova fica em ficheiros0600 Knowledge.
5. PIF retoma os seus serviços. O coordenador verifica a prova correspondente ao
   checkpoint, readiness e imagem original antes de retomar o reconciler.

Só `SUCCEEDED`/callback0/recibo Knowledge PASS/offsite confirmado produz PASS.
Um resultado anterior com outro checkpoint nunca serve como prova desta janela.
`DEGRADED`/exit2 preserva o arquivo local e alerta; cópia externa posterior não
reexecuta o callback ou apaga a história da primeira tentativa.

## Preparar, atualizar e recuperar

```sh
# Depois de rever os hashes e do owner aprovar o manifesto exato:
.venv/bin/python -m scripts.run_daily_backup --prepare-plan --revise
# Captura explícita; não é comando de consulta:
.venv/bin/python -m scripts.run_daily_backup --run
# Recuperação por journal, sem replay de callback:
.venv/bin/python -m scripts.run_daily_backup --recover
# Completar somente a cópia do mesmo arquivo quando o SanDisk regressar:
.venv/bin/python -m scripts.daily_production_backup --retry-offsite
```

O plano v2 fixa helper/schema/manifesto/adaptador e fontes relevantes. Uma alteração
invalida a preparação; requer revisão e nova revisão callback se mudarem os seus
bytes. Atualizações não descarregam nem instalam dependências em jobs.

Um callback ainda vivo/UNKNOWN bloqueia a retoma dos writers. Recuperação chama
primeiro o hook oficial e retoma serviços Knowledge quando PIF confirma
RESUMED. Existe também uma recuperação limitada à recusa
`unexpected_service_state`, com callback `NOT_STARTED`, nenhum PID/grupo ou
checkpoint, sessão anterior de outro owner `RESUMED`, status oficial das três
units ativo e zero jobs/SQL. Essa recuperação retoma apenas Knowledge, mantém o
backup falhado e não altera journals PIF. Qualquer outra situação fica bloqueada.
Erros pré-admissão sem envelope completo são preservados para o operador;
não se presume sucesso nem se gera outro owner para esconder a falha.

Depois de uma recusa pré-admissão comprovada e recuperada pelo operador,
`--run --resume-owner ROTULO_EXATO` reutiliza só esse owner conhecido. A PIF
decide a idempotência; um journal nativo incompleto nunca é reexecutado. Os
recibos anteriores ficam preservados. Não é um scheduler ou motor de retry.

O ensaio anterior com quatro dumps restaurados e o ponto completo09:32 continuam
válidos nos seus âmbitos. Os índices `pif-checkpoint.latest.private.json` referem
cópias isoladas; o ponto conjunto diário está em `daily-backups/latest.private.json`.
Não reexportar o bootstrap para aparentar um backup atual. Ver
[backup/restauro](BACKUP_RESTORE.md) e [custódia das chaves](RECOVERY_KEYS.md).

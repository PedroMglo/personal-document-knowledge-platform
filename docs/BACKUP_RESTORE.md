# Backup e restauro

**Delta de coordenação:** preparação/estado do novo hook e timer em
[COORDINATED_BACKUP.md](COORDINATED_BACKUP.md). A pausa temporária da agenda
durante essa migração não invalida os checkpoints PASS descritos abaixo.

## Produção atual — 4 de novembro de 2026

Backup coordenado final PASS: quatro bases, quatro diretórios Paperless,
configuração revista e checkpoint PIF oficial. AES256GCM, manifesto autenticado,
cópia SanDisk relida com SHA256
`cca83a470a62421565dffdfcdd6bfd5248863f929540232666f2588801d2df9e`.
Não inclui chave de recuperação, CA privada ou identidades PIF. A custódia das
chaves no KeePassXC com outra cópia é confirmada pelo proprietário: confirmou
a chave de produção; a chave QA histórica continua sem confirmação.

Restauro real em quatro bases novas no PostgreSQL QA55439 existente:
75/8/30/11tabelas e todas as sequências coincidiram entre os dumps e pg_dump
do restauro. O comparador usa multiconjuntos de hashes de linhas, sem divulgar
conteúdo ou comparar com produção que entretanto continuou a mudar. O checkpoint
PIF41afb3d... foi conferido por bytes e o owner reportou restauro nativo separado.
Nenhum pipeline restaurado foi executado. A validação web Paperless anterior
mantém o seu âmbito; não foi repetida neste ensaio SQL.

Agenda: `pdkp-backup.timer`,03:15+até5min, Persistent=true, recovery e alerta local.
A primeira marca temporal corresponde à captura manual realmente concluída,
evitando outro cold backup imediato. Integração sysworkspace: commitfde99ad,
assinado e com hooks verificados.

```sh
make production-status
systemctl --user list-timers pdkp-backup.timer
# Captura explícita do operador; não é um comando de consulta:
.venv/bin/python -m scripts.run_daily_backup --run
# Completar a cópia externa do mesmo arquivo, sem repetir a captura:
.venv/bin/python -m scripts.daily_production_backup --retry-offsite
# Recuperar uma janela interrompida, com imagens/owner conferidos:
.venv/bin/python -m scripts.run_daily_backup --recover
```

O coordenador pausa só o reconciler próprio e usa a CLI oficial PIF. O callback
verifica Celery/broker e reinicia API/MCP/Paperless por journal. Usa os owners
existentes somente para dumps offline, pois os runtime não podem ler o ledger
de migrações; essas credenciais offline não entram na API, reconciler ou PIF.
Retenção dedicada:7arquivos locais/14externos; históricos manuais preservados.
Só publica arquivos autenticados/verificados. Após atualizar hook/callback,
rever o plano por `scripts.run_daily_backup --prepare-plan --revise`.

### Fontes e software necessários à recuperação

No SanDisk, a pasta `personal-document-knowledge-platform/` organiza `backups/daily/`,
`configuration/`, `sources/` e `software/`. O complemento final de configuração
`pdkp-20261104T114008306343Z.enc` é autenticado pela mesma chave de produção;
SHA256 `9297a73aa6303023ff67e7bf942a0175b3659c72aa3799fadfce8f83d6cfd37e`.
Guarda os bindings/refs atuais, sem bearer PIF, CA privada ou chave de recuperação.

O pacote público `pdkp-software-20261104T113802286727Z.tar`,10555832320bytes,
SHA256 `a959913e6ac7d2c0a01b626ca9a5c8024b4055bf2a5f24313e2d4c0e066bc235`,
inclui três imagens próprias, Ollama0.24.0 e os dois modelos/digests aprovados.
`SOFTWARE_MANIFEST.json` identifica imagens, runtime e blobs. Não inclui volumes,
documentos ou credenciais; não exige a chave de cifra. Este pacote não substitui
os arquivos cifrados nem inclui a imagem/core PIF do owner.

Em recuperação, verificar SHA256 antes de extrair numa pasta nova, executar
`docker image load --input images.tar` e conferir os IDs do manifesto. Repor
runtime e pesos somente leitura nos caminhos do Compose revisto. Reemitir as
identidades PIF pelo processo oficial; nunca recuperar tokens revogados dos
artefactos antigos. Restaurar PostgreSQL/volumes em destinos novos e validar
antes de apontar clientes. O procedimento pressupõe anfitrião PostgreSQL/mTLS e
PIF restabelecidos pelos respetivos owners; não é um restauro bare metal automático.

Os checkpoints abaixo conservam o histórico dos ensaios anteriores.

Atualização 2026-11-02: **checkpoint conjunto v4 concluído**, com 11 bases,
quatro diretórios Paperless e ambos os controlos PIF. Restauro SQL/arquivo e
cópia cifrada no SanDisk passaram. As secções v3/complemento abaixo são histórico;
ver a secção v4 no fim. A custódia independente da chave continua por concluir.
O procedimento escolhido pelo proprietário está em [RECOVERY_KEYS.md](RECOVERY_KEYS.md).

Um backup completo inclui DB Paperless, knowledge_control e todas as bases
de domínio, media/originals/archive do Paperless, data, consume, export e
configuração/secrets protegidos. Valkey é broker: parar os produtores e esperar
as tarefas antes do snapshot; jobs de conhecimento estão no catálogo e podem
ser reconciliados. Um dump isolado não recupera PDFs.

Preparar ficheiro privado 0600, por exemplo local/backup-plan.json:

```json
{"databases":{"paperless":"PAPERLESS_BACKUP_DSN",
 "knowledge_control":"CONTROL_BACKUP_DSN","home_knowledge":"HOME_BACKUP_DSN"},
 "files":{"paperless_media":"local/paperless/media",
 "paperless_data":"local/paperless/data","paperless_consume":"local/paperless/consume",
 "paperless_export":"local/paperless/export","configuration":"local/backup-configuration"}}
```

As variáveis contêm DSNs de backup com acesso às respetivas bases; passwords
seguem por ambiente do subprocesso, não por argv nem por shell expansion.
O cliente pg_dump deve ser compatível com o servidor (laboratório PG18).
Em backup-configuration incluir registry, identidades, configuração de deployment,
referências de roles e cópias privadas de secrets necessárias à recuperação.
Guardar a chave de cifra separadamente, em pelo menos dois locais seguros.

Procedimento com janela de manutenção:

1. Suspender importações/escritas na API, parar reconciler e esperar OCR/tasks.
2. Parar Paperless e writers; conservar PostgreSQL para dumps consistentes.
3. Criar chave aleatória de 32 bytes em hexadecimal, modo 0600, uma única vez.
4. Executar o comando explícito abaixo. --quiesced é a declaração do operador;
   o programa não inventa um lock distribuído entre serviços externos.
5. Reiniciar serviços, executar saúde e reconciliar. Confirmar ficheiro externo
   e ensaiar restauro antes de eliminar snapshots anteriores.

```sh
.venv/bin/python scripts/backup.py backup local/backup-plan.json local/backups \
  --key local/secrets/backup-key --quiesced --retain 7 \
  --offsite /CAMINHO/DO/DISCO-EXTERNO/pdkp
```

AES-256-GCM cifra e autentica o tar. O manifesto interno regista SHA256 de cada
ficheiro/dump. A cópia externa requer filesystem diferente, verifica SHA256 e só
depois renomeia o ficheiro temporário. Retenção remove apenas nomes pdkp com
timestamp gerados pelo programa. Um filesystem diferente não prova afastamento
geográfico nem durabilidade: escolher suporte persistente/offsite real. Não foi
selecionado nem alterado um destino pessoal durante esta implementação.

Restaurar primeiro para área e bases inteiramente novas:

```sh
.venv/bin/python scripts/backup.py unpack local/backups/ARQUIVO.enc \
  local/restauro-verificado --key local/secrets/backup-key
.venv/bin/python scripts/backup.py restore-databases local/restauro-verificado \
  --admin-dsn-env RESTORE_CLUSTER_ADMIN_DSN --prefix restore_ensaio_ --create-new
```

O restauro autentica antes de extrair, rejeita path traversal/symlinks e valida
todos os hashes. O executor cria só nomes restore_* e recusa qualquer base
existente. Nunca usa --clean ou DROP para substituir dados. Se falhar, as bases
novas ficam para diagnóstico; a decisão de as eliminar é separada. Rever roles,
ownership e grants antes de ligar aplicações, e copiar ficheiros apenas para
volumes novos. Não apontar Paperless restaurado ao broker ou DB de produção.

Ensaio mais recente após os documentos privados e comparação de modelos: **PASS**,
nove bases restauradas com nomes novos no MESMO servidor PostgreSQL 18 do projeto.
Não foi criado outro servidor. Writers/API/MCP/Paperless do projeto foram parados
durante o checkpoint; os quatro diretórios Paperless foram copiados e os dumps
obtidos com pg_dump 18 do container existente. O cliente 17 da imagem Paperless
é incompatível com esse servidor; não o usar para este backup.

O arquivo AES-256-GCM foi autenticado e as 504 entradas do manifesto verificadas.
As contagens de todas as tabelas coincidiram antes de arrancar aplicações
restauradas. Paperless com broker isolado, porta loopback 18090, capabilities
removidas e no-new-privileges: três originais privados com SHA-256 idêntico, OCR
e contagem documental preservados, password do utilizador inalterada e sanity
checker aprovado. O primeiro pedido foi feito durante o arranque e não encontrou
a aplicação pronta; a verificação autenticada posterior passou.

Roles SELECT-only recuperaram 51 propostas baseline, dois factos genéricos, dois
factos do perfil nativo e 39/35 propostas dos candidatos Gemma4/Qwen3-VL. Pesquisa
lexical, vetorial e híbrida passou nos domínios baseline, genérico e candidatos,
com ACL live no Paperless restaurado. Cada referência DSN do restauro é única,
mesmo quando configurações QA independentes reutilizavam o nome de uma variável.
A imagem derivada inclui por.traineddata verificado por SHA-256; OCR por+eng sem
instalação de pacotes no runtime. Clones parados, bases/ficheiros preservados e
serviços principais novamente ativos.

Evidência: local/e2e_real/restore_drill_v3/result.private.json. O checkpoint inclui
as nove bases, quatro diretórios Paperless, configuração privada, código por
allowlist, wheels imutáveis, backup oficial do controlo PIF 0.4.1 e evidência
privada das comparações de modelos. Pesos públicos não são incluídos: guardam-se
pins, metadados e receipts de verificação para reprodução. Não é prova de restauro
bare metal nem cópia de todos os modelos existentes no anfitrião.

O restauro do controlo PIF preservou as sete tabelas e os cinco run IDs ligados
a fontes SQL ativas. Pipelines restauradas não foram executadas contra targets
originais; identidades PIF são excluídas e requerem reemissão. Não executar em
paralelo verificadores que atualizam result.private.json. Se for preciso repetir
somente a verificação de um controlo já restaurado, --verify-existing revalida
as tabelas, identidades e run links sem voltar a restaurar ou executar pipelines.

Checkpoints anteriores de seis bases/51 propostas e cinco bases/24 propostas
permanecem preservados em restore_drill_v2 e restore_drill. A base do teste de
SIGKILL/recovery, criada depois do checkpoint v3, não foi incluída retroativamente.

Reprodução orientada: scripts/e2e_private_restore_v3.py usa os estágios baseline,
freeze-counts, encrypt, create, configure, sql-verify e verify; paragem/cópia/dump/
restore Docker são passos explícitos do operador. Recusa reutilizar diretório
inicializado ou restaurar sobre bases existentes. Para um novo ensaio, rever
nomes/prefixos/plano num ambiente autorizado. Sequência após o restauro SQL:

```sh
python -m scripts.e2e_private_restore_v3 sql-verify
python -m scripts.e2e_private_restore_v3 configure
# Arrancar clones com volumes/DB/broker novos; aguardar readiness autenticada.
python -m scripts.e2e_private_restore_v3 verify
python -m scripts.e2e_restore_knowledge --v3
python -m scripts.e2e_restore_pif_checkpoint --v3
```

Estes ensaios têm nomes QA fixos e não são instaladores de produção. A CLI PIF
oficial deve corresponder ao wheel congelado do checkpoint. O ensaio separado
scripts/e2e_pif_restore.py verifica backup/restore, execução de processor restaurado
e rejeição do manifesto hostil. make lab-restore/legacy foi desativado porque o
procedimento antigo criava outro servidor e usava credenciais obsoletas.

Ainda pendentes: destino externo/offsite, chave guardada separadamente e agenda
de backups/monitorização. A chave do ensaio está junto ao arquivo apenas para
QA; isso não cumpre custódia de produção. O controlo SQLite/artefactos da PIF
tem backup/restore próprios; as versões 0.4.0 e 0.4.1 foram validadas nos ensaios descritos. A cópia inclui
segredos de conexões e exige a mesma cifra/custódia, apesar de excluir identidades.

Atualizações com migrações: guardar imagem/digest e snapshot anteriores; ensaiar
a versão nova e o restauro. Reversão usa DB+ficheiros+imagem compatíveis. Não
assumir que reverter apenas a imagem reverte uma migração incompatível.

Atualização PIF0.5: ensaio separado do controlo pif-backup/3 passou12tabelas e
5datasets privados, com hash/binding validados e identidades excluídas. Não é um
novo checkpoint conjunto de SQL/Paperless: o v3 descrito acima antecede as bases
source0.5. Ver PIF_0_5_VALIDATION.md. Preparar controlo vazio com migrate; init
semeia builtins e restore recusa DB não vazia. Não executar pipelines restauradas
contra destinos originais.


## Complemento PIF 0.5 e cópia SanDisk — 2026-11-02

PASS: três bases (catálogo e dois domínios 0.5) restauradas em nomes novos no
cluster existente, com hashes dos valores de todas as tabelas coincidentes.
Controlo PIF oficial pif-backup/3 restaurado numa quarta base PostgreSQL nova:
12 tabelas, cinco datasets, identidades excluídas e três run links ativos válidos.
Leitores SELECT-only consultaram cinco factos genéricos/51 propostas privadas,
com pesquisa lexical, semântica e híbrida e verificação live no Paperless atual.
Não se executaram pipelines restauradas nem se alteraram as bases de origem.

O ensaio usa pg_dump/pg_restore 18.6 locais contra servidor 18.4. O primeiro
adaptador de teste passou libpq key=value à PIF, que exige prefixo URI para
selecionar PostgreSQL. Foi corrigido e acrescentada a confirmação do backend;
o ficheiro SQLite de teste criado por engano foi removido. Não era falha do
motor PIF nem foram alterados dados pessoais. Ensaios falhados foram preservados.

Reprodução QA: `python -m scripts.e2e_source050_restore`. Evidência apontada por
`local/e2e_real/source050-recovery.latest.private.json`. É um complemento SQL/PIF
com comparação de estabilidade dos dados, **não um cold backup distribuído**.
Não inclui os volumes Paperless nem substitui a janela coordenada de checkpoint.

O proprietário autorizou o SanDisk ligado. Foram copiadas e relidas duas cópias
cifradas: checkpoint completo v3 (117678113 bytes) e complemento 0.5 (6461473 bytes),
com SHA-256 idêntico aos arquivos locais. Destino em ext4/USB diferente do disco
principal: `/mnt/sdisk-ssd-ext/personal-document-knowledge-platform/backups`.
Nenhuma pasta anterior foi alterada, nenhum arquivo existente substituído e
nenhuma chave copiada. Registo: `local/e2e_real/sandisk-backup.private.json`.

A escolha de destino externo anteriormente pendente está resolvida para estas
cópias. Custódia independente da chave, agenda e checkpoint global novo continuam
pendentes. Um SanDisk ligado não comprova afastamento geográfico. O plano de
fecho atualizado está em [PRODUCTION_CUTOVER.md](PRODUCTION_CUTOVER.md).

## Checkpoint conjunto v4 — 2026-11-02

Scripts: `scripts/e2e_private_restore_v4.py`, `scripts/e2e_restore_v4_pif.py` e
`scripts/check_restore_isolation.py`. São ensaios QA, não instaladores de produção.
O journal parou e reiniciou apenas os writers do projeto; PostgreSQL, inferência
e serviços centrais permaneceram ativos. O snapshot reuniu 11 dumps, quatro
diretórios Paperless, configuração protegida e controlos PIF 0.4.1/0.5.0.
Foram autenticados/verificados 578 ficheiros do conjunto cifrado.

As 11 bases foram restauradas em nomes novos no servidor já existente, com
contagens e hashes dos valores de todas as tabelas iguais. Os dois controlos PIF
foram restaurados pelas CLIs oficiais em duas bases novas do mesmo servidor:
7/12 tabelas, cinco datasets 0.5 e oito ligações de fontes ativas a runs concluídos.
Identidades PIF foram excluídas. Nenhuma pipeline restaurada foi executada.

O Paperless restaurado foi iniciado em loopback18090 contra a base clonada, com
os quatro diretórios copiados. Antes de adicionar fixtures Office, a contagem
de documentos, OCR e três originais SHA-256 passaram. Depois, o clone foi usado
para ensaios Office: as cópias montadas são agora mutáveis, não uma imagem
imutável do checkpoint. O arquivo cifrado preserva o ponto original.

A rede interna foi verificada no runtime: peer Redis efetivo, base em uso, DNS
de conversores, mounts e ausência de portas de broker/Tika/Gotenberg. Aliases
prefixados pelo projeto impedem resolução ambígua entre source e clone quando
ambos acedem à rede do PostgreSQL.

Arquivo externo verificado: `pdkp-20261102T175711660390Z.enc` em
`/mnt/sdisk-ssd-ext/personal-document-knowledge-platform/backups/`. Chave não
copiada para o disco; arquivos anteriores preservados. A perda total do
anfitrião continua a exigir uma cópia independente da chave. Não colocar a
chave ao lado dos arquivos.

Evidências privadas: `local/e2e_real/restore_drill_v4/` e
`local/e2e_real/office-v4/`. As consultas Knowledge v4 passaram depois da recuperação
da GPU: os dois domínios0.5 restaurados devolveram5factos genéricos e51propostas
home por REST/MCP reais, com pesquisa lexical/semântica/híbrida e RAG local.
Usaram-se três roles QA novas só de leitura. Todos os hashes dos valores das
tabelas dos três destinos verificados permaneceram iguais. Nenhum controlo ou
pipeline PIF restaurado foi executado. Prova em
`restore_drill_v4/knowledge-query-check/result.json`.

Para PostgreSQL com mTLS, os DSNs de backup devem especificar sslmode=verify-full,
sslrootcert, sslcert e sslkey próprios da role; hostaddr pode indicar loopback
sem perder a validação do nome TLS. `pg_environment` transmite estas opções
aos clientes nativos sem colocar a password nos argumentos. Não reduzir a
política HBA para contornar falhas de certificados.

## Checkpoint da implantação inicial — 2026-11-03

Após autorização do proprietário, Paperless, API/MCP e quatro bases novas foram
aplicados ao cluster existente5432. `scripts/backup_production.py` congelou os
três writers dessa configuração, usou pg_dump com certificados cliente próprios,
copiou os quatro diretórios Paperless e cifrou configuração, identidades e TLS
cliente. A CA privada do servidor não faz parte do arquivo da plataforma.

Arquivo: `pdkp-20261103T003136463766Z.enc`,186ficheiros autenticados, cópia SanDisk
relida com SHA-256. As quatro bases foram restauradas em nomes QA novos no
servidor55439 já existente; todos os valores das tabelas coincidiram. Os serviços
foram reiniciados por finally/journal. O primeiro verificador foi corrigido para
consumir a lista devolvida pelo helper de restauro; o checkpoint e as bases já
criadas foram preservados e validados, sem repetir a janela.

O ensaio web posterior usa `scripts/verify_production_restore_web.py`, com cópias
de trabalho separadas do diretório verificado. O resultado atual está em
`local/production/backup.latest.private.json` → result.private.json. Contagens
SQL incluem lixo e fontes não visíveis a uma identidade: não comparar diretamente
35linhas totais/28ativas com as17visíveis ao token de verificação. Todos os
registos SQL/ACL foram preservados. Nunca ampliar permissões para acertar contagens.

Reprodução explícita na configuração inicial sem indexação ativa:

```sh
.venv/bin/python -m scripts.backup_production
.venv/bin/python -m scripts.verify_production_restore_web
```

Esta configuração ainda não tem controlo/reconciler PIF de produção. Antes de
ativar indexação e agenda, integrar o quiesce e backup oficiais PIF e atualizar
o plano declarativo para todos os domínios novos. O helper deste checkpoint
trata as quatro bases iniciais; não o considerar uma agenda global já instalada.
Para um plano declarativo, usar scripts/backup.py com todos os DSNs de backup e
ficheiros necessários, depois de drenar todos os writers. A chave atual continua
no anfitrião com0600 e separada do SanDisk; falta custódia independente.

## Complemento da configuração HTTPS — 2026-11-03

`scripts/backup_production_configuration.py` guardou apenas cópias estáveis e
verificadas da configuração atual, identidades cliente TLS e referências de
imagem/backup completo. Arquivo `pdkp-20261103T154303766382Z.enc`,36ficheiros,
desencriptação/manifesto verificados num diretório novo e cópia SanDisk relida
SHA-256 em `personal-document-knowledge-platform/configuration/`.

Não é um novo checkpoint das bases/volumes nem contém uma imagem Docker, pesos
de modelos, CA privada ou chave de recuperação. Usar com o checkpoint completo
da implantação inicial; o complemento regista a ligação. A configuração HTTPS
e a imagem nova ficam assim recuperáveis sem nova paragem do Paperless.

Após a correção de respostas, foi criado outro complemento preservando o anterior:
`pdkp-20261103T232341046536Z.enc`,36ficheiros, SHA-256
`6ce46478281e12e83c39544c2ebe36f4d545f52447d3a55087a77e0c766adf84`.
Desencriptação/manifesto e releitura no SanDisk passaram. Inclui a referência da
imagem `fe044317...`, não os bytes da imagem nem novos dumps. O apontador
`local/production/configuration-backup.latest.private.json` identifica o recibo.
Guardar as duas chaves manualmente no KeePassXC conforme
[RECOVERY_KEYS.md](RECOVERY_KEYS.md); confirmação independente ainda pendente.
O controlo PIF criado separadamente pelo seu owner é posterior a estes checkpoints
e precisa do seu próprio backup coordenado antes da ativação da indexação.

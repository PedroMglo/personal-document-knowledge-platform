# Fecho de produção — estado e plano de aplicação

**Estado que prevalece, 2026-11-04:** execução P1/P2/P3 autorizada; runtime GPU
definitivo e imagem Knowledge/SDK0.3.4 aplicados. PIF owner confirmou P1 central;
P2 integrado passou; P3/reconciler, backup diário e rotação PIF estão ativos.
O arquivo cifrado foi copiado para o SanDisk e os quatro dumps foram restaurados
em bases novas com os dados e sequências iguais. Ver
[recibo e tarefas atuais](PRODUCTION_EXECUTION_20261104.md).
As secções datadas abaixo conservam os checkpoints anteriores.

Atualizado em 2026-11-03. **Arquivo, bases e API/MCP aplicados; indexação IA de
produção ainda pendente; HTTPS privado aplicado.**
Os commits estão suspensos por instrução do proprietário até nova ordem.

## Aplicação autorizada — 2026-11-03

O proprietário autorizou explicitamente as quatro bases novas e nove roles,
além da migração Paperless para destinos novos. A execução passou:

| Componente | Resultado real |
|---|---|
| PostgreSQL existente em 5432 | Quatro bases/nove roles próprias; nenhum servidor adicional, HBA/TLS/configuração preservados |
| Certificados | Nove identidades cliente, CA existente preservada; TLS1.3 e verify-full verificados |
| Bases Knowledge | Catálogo com `home` e `personal`; schemas migrados, pgvector instalado, fontes/chunks/vetores inicialmente zero |
| Paperless principal | 17 documentos visíveis à identidade de verificação; hashes dos valores de todas as tabelas conferidos antes do arranque, três originais/OCR e passwords/tokens preservados |
| Serviços | Imagem com português incluído, broker e conversores internos; API/MCP por imagem própria imutável e só em loopback |
| Contas e ACL | Quatro contas técnicas/ três grupos novos, zero partilhas documentais automáticas; três originais privados recusados a todas as contas novas |
| REST/MCP | Clientes reais, nove ferramentas, scopes por domínio e negações cruzadas; perfis diários atualizados com tokens novos |
| SQL negativo | Runtime sem DDL, acesso entre bases recusado e certificado de outra role recusado |
| HTTPS privado | Serve8444/8445/8446, TLS/login/Bearer/REST/MCP PASS; login Paperless confirmado pelo proprietário noutro dispositivo da tailnet |
| Recuperação da configuração nova | Quatro bases restauradas em destinos QA novos com todos os hashes iguais, quatro diretórios e manifesto cifrado verificados, cópia SanDisk SHA-256 PASS |

O reconciler **não foi iniciado**. A ativação exige o perfil Compose `indexing`,
bindings PIF aprovados e GPU operacional. As bases novas não contêm os dados
sintéticos do laboratório nem as propostas QA. A fonte Paperless preserva o
arquivo existente, incluindo os ensaios anteriores identificados pelas suas tags.

Os portais/arquivo antigos estão parados e conservados; o sync legado permanece
parado. Os quatro serviços QA source050 foram atualizados para a imagem final e
retestados com REST/MCP reais contra o Paperless migrado. Não houve nova inferência.

Evidências privadas: `local/production/database-application.private.json`,
`paperless-cutover.private.json`, `security-verification.private.json`,
`application-deployment.private.json` e `backup.latest.private.json`.

## Verificado nesta continuação

| Trabalho | Estado e alcance |
|---|---|
| Checkpoint global v4 | PASS: 11 bases, quatro diretórios Paperless e controlos PIF 0.4.1/0.5.0, com writers parados e reiniciados por journal |
| Restauro SQL | PASS: 11 bases novas no servidor do projeto; contagens e hashes dos valores de todas as tabelas coincidiram |
| Restauro dos dois controlos PIF em PostgreSQL | PASS: 7/12 tabelas, cinco datasets 0.5 e oito ligações de fontes ativas a runs concluídos; identidades excluídas, pipelines restauradas não executadas |
| Paperless restaurado | PASS antes dos testes Office: documentos, OCR e hashes dos três originais; clone em 18090, com cópias próprias dos quatro diretórios |
| Backup SanDisk | PASS: arquivo v4 cifrado, copiado e relido com SHA-256; chave não copiada para o disco |
| DOCX/XLSX/PPTX/ODT/EML | PASS no clone: importação assíncrona, texto português, PDF arquivado de uma página, original idêntico e leitor sem ACL recusado; duplicado exato recusado |
| Isolamento efetivo do clone | PASS: peer Redis, base efetiva, DNS dos conversores, mounts, rede interna e portas; fonte principal com contagem e hashes preservados |
| Imagem Knowledge atual | Construída a partir de Python por digest, dependências com hashes e sem volumes herdados do Paperless; hashes de todos os fontes Python conferidos |
| Aplicação da imagem | PASS nos quatro serviços QA source050: REST e clientes MCP reais, nove ferramentas, factos/propostas e negações de permissões; backups dos containers anteriores preservados |
| Descoberta PostgreSQL, anterior à aplicação | pgvector disponível e colisões verificadas; a aplicação posterior delimitou quatro bases/nove roles, sem controlo PIF |

O ensaio inicial de arquivo Office não executou IA/PIF. A continuação executou
o fluxo real para os cinco formatos: cinco chamadas LLM GPU e cinco vetores por
ensaio, routing/SQL/REST/MCP verificados. A qualidade factual continua PARTIAL:
o candidato1.1.1 aceitou factos em quatro dos cinco formatos em duas inferências.
Cinco perguntas REST e uma MCP passaram com fontes; ausência de número de série
agora devolve unknown sem citações. Ver [FORMATS.md](FORMATS.md).
A NVIDIA voltou a estar operacional. Teste sintético Qwen8B e embedding1024
passou no runtime temporário isolado com GPU verificada. Não foi feito fallback
para CPU/cloud nem rescan ou alteração de drivers/firmware pelo agente.

Os ensaios de pesquisa semântica/híbrida, RAG local GPU, falhas de dependências e
isolamento entre domínios anteriores continuam registados no
[E2E_VALIDATION_REPORT.md](../E2E_VALIDATION_REPORT.md). São evidência QA anterior,
distinta da repetição sintética atual; não atribuir automaticamente a nova prova
às execuções privadas históricas.

## Plano aprovado e limites preservados

O plano offline está em `local/production/reviewed-plan-20261102/`: registry,
`create.sql`, `grants.sql`, `pif-grants.sql` e manifesto SHA-256. Foi gerado sem
ligação SQL. A descoberta de conflitos usa exatamente os nomes desse manifesto.

1. Criar no PostgreSQL **existente em 5432** apenas `paperless`,
   `knowledge_control`, `home_knowledge` e `personal_knowledge`, com nove roles
   dedicadas, sem privilégios superuser/CREATEDB/CREATEROLE/BYPASSRLS.
   Usar credenciais novas em ficheiros privados; nunca promover tokens QA.
2. Migrar o arquivo Paperless atual mediante nova janela coordenada: copiar os
   quatro diretórios para destinos novos, restaurar a base preservando IDs,
   utilizadores, password escolhida, ACL, originais e histórico. Arrancar um só
   arquivo principal após parar o anterior. O clone Office não é a fonte dessa migração.
3. Aplicar migrações apenas às novas bases Knowledge, inicialmente vazias.
   `home` usa o modelo da casa; `personal` usa o adaptador genérico. Nenhuma
   divisão ou equipamento sintético é promovido como realidade. Roteamento exige
   proprietário revisto e aprovação; revisão, sensível e KB/Sintetico vetam estas rotas.
4. Reutilizar o deployment PIF confirmado pelo responsável. `knowledge_pif_control`
   e `knowledge_pif_owner` são nomes reservados no plano, **não criados por estes SQL**.
   A resposta007 atualiza o estado: o owner PIF criou separadamente
   `ingestion_control`/duas roles e migrou001–007, estado CONTROL_READY. Knowledge
   não executou esse DDL. Não há API/worker de produção promovidos. A
   aplicação desse controlo e o endpoint definitivo dependem de aprovação própria;
   ver a coordenação
   [PIF-PRODUCTION-COORD-006](incidents/PIF-PRODUCTION-COORD-006.md).
5. Consolidar um único runtime do projeto com pesos existentes só de leitura,
   GPU obrigatória e sem saída de rede. A autorização anterior cobria um runtime
   temporário. Não modificar nem interromper Ollama/workloads de outros projetos.
6. Aplicar os Compose revistos com restart unless-stopped, serviços internos sem
   portas publicadas e API/MCP só em loopback. Usar apenas a rede já existente do
   PostgreSQL; não criar outro servidor. Converter ficheiros com Tika/Gotenberg locais.
7. Acrescentar os três listeners HTTPS Tailscale abaixo, após snapshot atualizado,
   fontes/procedimento em sysworkspace e autorização explícita do anfitrião.
   Commits continuam suspensos. Validar de outro dispositivo autorizado.

Os passos de bases, arquivo e API/MCP acima já foram aplicados no âmbito
autorizado. Tailscale também foi aplicado no seu âmbito autorizado. PIF de
produção e runtime definitivo mantêm gates próprios.
A autorização para bases não autoriza alterações à rede ou à autenticação do anfitrião.
O diagnóstico da GPU e uma eventual enumeração única estão em
[HOST-GPU-007](incidents/HOST-GPU-007.md). Não instalar drivers por tentativa.

## Acesso privado aplicado

Os três listeners abaixo foram aplicados pelo proprietário e conferidos no
daemon real. A configuração anterior e os serviços alheios foram preservados.

| HTTPS na tailnet | Destino local | Autenticação mantida |
|---|---|---|
| 8444 | 127.0.0.1:18080, Paperless | Login Paperless |
| 8445 | 127.0.0.1:18081, Knowledge API/portal | Bearer |
| 8446 | 127.0.0.1:18082, MCP | Bearer |

PAPERLESS_URL, hosts/CSRF, URL das fontes e origens MCP usam o nome HTTPS
exato aprovado. Loopback, autenticação e proteção contra DNS rebinding mantidos.
Os comandos revistos são `tailscale serve --bg --https=PORTA
http://127.0.0.1:DESTINO`; rollback remove apenas cada listener desta tarefa com
`tailscale serve --https=PORTA off`, após confirmar a sua identidade. Nunca reset
global nem Funnel. Sintaxe conferida na ajuda instalada e na
[referência oficial Serve](https://tailscale.com/docs/reference/tailscale-cli/serve).
Não alterar Proton VPN, firewall ou ACL globais para contornar uma falha.

## Recuperação e rollback

O arquivo v4 `pdkp-20261102T175711660390Z.enc` está no destino autorizado
`/mnt/sdisk-ssd-ext/personal-document-knowledge-platform/backups/` e conserva
cópia local. É o checkpoint conjunto QA v4. O checkpoint posterior à migração é
`pdkp-20261103T003136463766Z.enc`, com quatro bases, quatro diretórios e
configuração/identidades cliente cifradas, 186 ficheiros verificados. Os v3/complementos anteriores foram
preservados. O conjunto inclui segredos cifrados; não os extrair para relatórios.

O SQL foi restaurado em bases novas; o Paperless restaurado desse checkpoint
também passou login/API, três originais/OCR e recusa ao leitor sem ACL.
O clone QA v4 separado passou antes da adição de fixtures Office. As cópias
montadas por esse clone são agora um ambiente
ativo de ensaio, não um diretório imutável. O arquivo cifrado continua preservado.
A chave permanece privada no anfitrião; falta custódia independente para recuperar
após perda total deste. Não copiar a chave para junto do arquivo nem confundir
um SanDisk ligado com uma cópia geograficamente afastada.

Rollback do cutover: parar apenas os novos writers e listeners, regressar aos
containers/configuração/volumes anteriores preservados e confirmar autenticação
antes de retomar tarefas. Não executar DROP, pg_restore --clean, eliminação de
volumes ou mudança de passwords pessoais. Se necessário, restaurar o checkpoint
para novos destinos como no ensaio v4. Não executar pipelines restauradas contra
targets originais. Procedimento geral: [BACKUP_RESTORE.md](BACKUP_RESTORE.md).

## Gates ainda abertos

- PIF de produção confirmado e reconciler/bindings aplicados; não repetir a criação das quatro bases já autorizadas/aplicadas.
- Repetição da inferência GPU no deployment final (hardware já operacional).
- Revisão humana da qualidade semântica e dos factos propostos; plantas/tabelas
  conservam as limitações de [MODEL_ASSESSMENT.md](MODEL_ASSESSMENT.md).
- Coleção PIF com OCR deferred: PASS QA integrado SQL/REST/MCP; repetir no deployment final, mantendo recusa de runs parciais.
- API/MCP entre dispositivos, agenda/alertas e custódia independente da chave; Paperless/login remoto já confirmado.
- Office/EML: fluxo PIF/IA/SQL/consulta PASS nas fixtures; qualidade factual
  PARTIAL4/5 e avaliação humana completa pendente.

O código e o pacote QA podem ser entregues sem commits enquanto vigorar a
suspensão. O arquivo determinístico não equivale a uma release assinada.

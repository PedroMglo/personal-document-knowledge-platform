# Validação E2E — IA exclusivamente local

**Delta08-11:** commit diário `766528d` assinado/publicado, CI42430488112 PASS,
PR draft#1 aberto sem merge nem promoção de produção. Um único caso nativo novo
verificou versões no Paperless3.4.0: duas versões sintéticas, mesmo ID/OCR,
permissões preservadas e mudança de revisão detetada. Fixture QA retirada da
vista ativa; zero PIF/IA/produção nesse ensaio. Ver
[recibo](validation/paperless-versions-20261108.json). A alteração do consumidor
mantém o gate de reconciliação antes da adoção. PDF integral3h e Drive continuam
sem aprovação E2E no runtime final; a preparação dev PIF não é um PASS real.

A cadeia de manutenção foi alinhada com o perfil longo: drenagem4h, coordenador6h
e unidade de backup7h, com paragem sem SIGKILL por prazo. Plano/hashes oficiais
revistos e unidade aplicada sem iniciar captura/LLM. Quinze guardas dirigidos do
coordenador passaram. O novo destino HOME QA e o bundle mínimo foram entregues
à PIF, sem job; ver [budgets e estado efetivo](docs/LONG_DOCUMENTS.md). O registo
assinado da integração host é exigido antes do fecho.

**Fecho de repositório e interface, 07-11:** CI remoto completo e promoção da
mesma imagem para `v0.3.0-rc.1` passaram, com tag SSH verificada. Ver
[CI/CD](docs/CI_CD.md). A candidata não foi aplicada em produção. No Paperless,
14 exemplos foram movidos para a reciclagem recuperável e os três reais receberam
os nomes originais, mantendo OCR/IDs/ACL. A nova apresentação do portal permanece
em `develop`; a revisão visual foi sintética, com a janela e o servidor temporários
encerrados. O inventário Drive tem 31 ficheiros visíveis; recolha automática e
processamento desses ficheiros ainda NOT_RUN. Ver
[automação e origens](docs/AUTOMATION_AND_SOURCES.md).
O [registo Drive010](docs/incidents/KNOWLEDGE-DRIVE-010.md) distingue uma referência
raw cloud gerada na descoberta, sem texto/inferência, do percurso nativo local
ainda a implementar; não se certifica a retenção interna dessa referência.

**Delta2026-11-07:** recuperada uma recusa anterior à captura; o serviço diário
instalado concluiu um backup fresco PASS, cifrado e conferido no SanDisk, retomou
todos os serviços e devolveu READY. Ver [recibo](validation/coordinated-backup-20261107.json)
e [incidente](docs/incidents/PIF-OPS-008-003.md). Foram verificados apenas os guardas
alterados, sem repetir os restauros e pilotos anteriores. O documento real83páginas
foi cancelado na PIF0.6 final, run `f1be39601a9b406e9685914631c58b4c`,
após `llm_batch_timeout`1800s e retries até attempt3. Não passou a ativação/SQL
final. O proprietário aprovou orçamento configurável3h e retoma na PIF;
ver [incidente009](docs/incidents/KNOWLEDGE-AI-BUDGET-009.md). A release estável
fica bloqueada até nova execução aprovada. Não foi feita nova submissão integral.

**Delta de fecho04/05-11:** o novo hook oficial `pif-coordinated-backup/1`
passou uma captura real com callback SUCCEEDED, cópia SanDisk e retoma completas;
agenda novamente ativa. A recusa pré-admissão anterior foi preservada sob o mesmo
owner; não houve duas capturas. Ver [prova do percurso](docs/COORDINATED_BACKUP.md).
O proprietário confirmou também autenticação do portal/API noutro dispositivo.
A ficha real83páginas está preparada no clone QA para a única prova final0.6;
as identidades QA expiraram e a reposição foi pedida ao owner, sem ampliar scopes.

**Atualização2026-11-04:** produção autorizada; runtime GPU definitivo passou
isolamento e inferência sintética; API/MCP atualizados com SDK0.3.4 final e clientes
reais aprovados. PIF owner confirmou P1 central0.6.0. P2 integrado passou em dois
domínios sintéticos: cinco/uma entidades tipadas, nove/três destinos, vetores1024,
SQL e idempotência, auditoria oficial16/10eventos, REST/MCP com fontes e negações.
P3/controller está ativo: ambos os projetos de produção succeeded e continuam
sem fontes aprovadas por ACL. Backup final cifrado/SanDisk e restauro dos quatro
dumps passaram com todos os dados/sequências iguais; agenda/recovery ativos,
integração host no commit assinadofde99ad. Quatro credenciais renovadas/revogadas
foram verificadas e substituídas por referências RO por papel geridas pela PIF.
O recibo do owner confirma a rotação automática ativa, com registo assinado
sysworkspace c03ed15. A chave de produção foi guardada pelo proprietário no
KeePassXC. Software/modelos e configuração final têm cópias SanDisk verificadas.
A cobertura da extração é parcial e está separada da integração PASS.
Ver [estado de execução atual](docs/PRODUCTION_EXECUTION_20261104.md).
Os resultados datados abaixo pertencem aos checkpoints que identificam.

Estado: **deployment operacional; aceitação E2E integral PARTIAL**. A extração
estruturada não tem cobertura integral, o novo perfil final0.6 foi validado com
fontes sintéticas. Paperless e portal/API remotos foram confirmados pelo
proprietário; MCP num segundo dispositivo continua verificação adicional NOT_RUN.
Não se atribui aos testes históricos a certificação automática do deployment novo.

| Verificação de fecho | Estado e âmbito |
|---|---|
| Serviços, NVIDIA, modelos fixos e recorrência | PASS: consulta final `make production-status` devolveu READY, sem inferência |
| Paperless → PIF0.6 → IA GPU → Typed Outputs → PostgreSQL/pgvector → REST/MCP | PASS em dois documentos sintéticos, bases separadas, fontes/páginas e negações reais |
| Documentos reais, OCR português e fontes | PASS nos perfis QA históricos; arquivo/originais/ACL preservados na migração |
| Documento privado processado novamente na versão final0.6 | FAIL por orçamento1800s; cancelado na tentativa3, originais/ACL preservados; correção3h em coordenação |
| Qualidade de entidades/factos | PARTIAL; propostas com evidência, omissões reais e revisão humana necessária |
| Backup/recuperação | PASS: quatro bases restauradas/dados iguais, volumes/configuração autenticados, checkpoint PIF conferido e restauro nativo reportado pelo owner |
| Cópias externas | PASS: arquivo cifrado, complemento de configuração e software/modelos conferidos no SanDisk |
| Custódia das chaves | Produção confirmada pelo proprietário; chave QA antiga sem confirmação |
| Acesso remoto | Paperless e portal/API PASS por confirmação do proprietário; MCP noutro dispositivo e peer tailnet não autorizado NOT_RUN |

O recibo atual é [production-20261104.json](validation/production-20261104.json).
A comparação adicional do processor personal1.1.1 no core final não foi executada;
a candidata foi entretanto admitida apenas no catálogo QA. Mantém-se a avaliação Office anterior4/5,
sem alterar a seleção de produção ou enfraquecer contratos para aumentar contagens.

## Histórico dos checkpoints — não representa o estado atual de produção

Baseline real validado no laboratório: PIF0.4.0/SDK0.3.2,
**51propostas,144chunks e144vetores1024**, com GPU e fontes verificadas.
Comparações reais adicionais em PIF0.4.1: Gemma4 com39propostas e Qwen3-VL
com35, cada um numa base isolada e com os mesmos144chunks/vetores.
A integração PIF com IA local já foi executada com um documento real até SQL,
pgvector, pesquisa e respostas REST/MCP. Revogação/reprocessamento genéricos,
controlo negativo e restauro real de nove bases/controlo PIF passaram. Qualidade
semântica, formatos adicionais, capacidade por fonte da PIF e deployment final
mantêm gates próprios.
Atualização PIF 0.5: perfil por fonte validado no QA com dois documentos sintéticos,
288 vetores locais, recuperação após SIGKILL sem repetir IA, revogação/update
isolados e documento privado 51/144/144. REST/MCP passaram nos dois domínios.
Detalhes, hashes e limites: [PIF_0_5_VALIDATION.md](docs/PIF_0_5_VALIDATION.md).
O checkpoint conjunto QA v4 foi concluído e ambos os controlos foram restaurados
em PostgreSQL. Após autorização explícita, quatro bases/nove roles e Paperless/
API/MCP foram aplicados em5432 com mTLS. Conhecimento novo vazio, reconciler
desligado e PIF de produção ainda sem deployment aprovado. GPU recuperada e
HTTPS privado aplicado, com login Paperless confirmado noutro dispositivo da
tailnet. Ver a última atualização.
Este relatório distingue implementação, testes sintéticos e testes com documentos reais.

## Âmbito de produção

O objetivo é um arquivo Paperless único para documentos de qualquer tema suportado,
com bases de conhecimento independentes e configuráveis. A casa é o primeiro
domínio de validação; não é o limite funcional do núcleo. O segundo domínio
existente usa um adaptador genérico e uma base distinta. A preparação de produção
não autoriza alterações ao PostgreSQL pessoal, Tailscale, Proton VPN ou firewall.
O laboratório que contém estes testes não deve ser promovido automaticamente.

## Inventário documental privado

Inventário completo com nomes, tamanhos, páginas, SHA-256 e mtime:
`local/e2e_real/document_inventory.private.json` (0600, diretório 0700, fora do Git).
Os nomes pessoais e o texto dos documentos não são reproduzidos neste relatório.

| Documento | Formato | Bytes | Páginas | Texto nativo | Texto OCR Paperless |
|---|---|---:|---:|---:|---:|
| DOC-001 | PDF | 2 200 797 | 14 | 33 407 caracteres | 22 836 caracteres |
| DOC-002 | PDF | 5 617 964 | 10 | 0 caracteres | 13 415 caracteres |
| DOC-003 | PDF | 50 889 377 | 83 | 0 caracteres | 156 600 caracteres |

Total: 3 ficheiros, 58 708 138 bytes, nenhum duplicado SHA-256 na pasta original.
PDFs não encriptados. Importação exclusivamente por API a partir de montagem
read-only. Os três downloads originais do Paperless correspondem ao SHA-256
dos ficheiros de origem; páginas dos arquivos OCR: 14/10/83. Hash e mtime
originais voltaram a ser verificados no teste de duplicação.

A página interna 4 de 13 omitida intencionalmente não é classificada como falha.
As referências futuras usam páginas físicas reais, não a numeração impressa.
O campo content da API não contém separadores de páginas; inferir páginas a
partir dele seria incorreto. Há mapas privados extraídos dos PDFs arquivados.
Contagem de caracteres não comprova fidelidade de plantas, esquemas ou tabelas.

## Infraestrutura observada

| Componente | Versão / localização | Estado |
|---|---|---|
| Paperless | 3.4.0, API v10, loopback 18080 | operacional, OCR `por+eng`, native AI desativada |
| PostgreSQL do projeto já existente | 18.4, loopback 55439 | usado; nenhum servidor novo criado nesta missão |
| pgvector | 0.8.2 | extensão e restrições de dimensão verificadas por SQL |
| PostgreSQL pessoal | loopback 5432 | preservado |
| Knowledge REST / MCP | loopback 18081 / 18082 | autenticação obrigatória |
| Valkey | 8.1.3 | sem porta publicada |
| PIF atual | core 0.4.1, SDK oficial 0.3.2 | pré-release assinada, API de teste18765; documento privado validado em0.4.0 |
| Ollama existente | 0.24.0, loopback 11434 | preservado; testes iniciais apenas sintéticos |
| Ollama temporário | 0.24.0, container network=none, relay loopback 11435 | autorização explícita do proprietário |

Bases do projeto: paperless, knowledge_control, home_knowledge e sample_knowledge.
Na fase QA não foram modificadas bases pessoais. Em2026-11-03, após autorização
explícita, foram criadas apenas as quatro bases e nove roles do plano revisto.
As bases pessoais previamente existentes foram preservadas. As migrações 003
e 004 do domínio criam tabelas de entidades documentais propostas e contratos de
entrega do índice, separados do inventário fisicamente adotado.

Não existem metadados .git utilizáveis nesta workspace (na verificação mais
recente, diretório ausente; escrita de metadados não autorizada). Não existe
commit válido da Knowledge Platform aqui; commits estão suspensos por ordem do
proprietário até nova indicação.
Não foi usado GIT_DIR alternativo nem desativados hooks/assinatura.

## Modelos locais e seleção inicial

Inventário completo, digests, quantizações, capacidades e contexto:
`local/e2e_real/models.private.json`. Existem Qwen3 14B/8B/1.7B/0.6B,
Qwen3.5 4B com visão, Gemma3 4B com visão, TranslateGemma 4B,
Qwen2.5 Coder 7B, Selene Mini, DeepSeek R1 8B, Qwen3 Embedding 0.6B,
BGE-M3 e o Model2Vec já usado pela plataforma. Tags Selene duplicadas foram
identificadas como o mesmo digest. A bateria inicial não descarregou modelos;
os dois candidatos pedidos posteriormente foram descarregados, verificados e
comparados offline/GPU, incluindo o documento real através da PIF.

Hardware observado: Ryzen AI 9 HX370, 24 threads, cerca de 30 GiB RAM,
RTX 4060 Laptop com 8 GiB VRAM; cerca de 473 GiB livres inicialmente.
Não foram interrompidos workloads de outros projetos.

Primeiro benchmark preservado em synthetic_benchmark.private.json: instruções
insuficientes produziram falhas reais de schema/evidência. Segundo benchmark,
com o schema explícito e os mesmos três casos portugueses:

| Modelo | JSON válido | Evidência válida | Factos esperados recuperados |
|---|---:|---:|---:|
| Qwen3.5 4B Q4_K_M | 0/3 | 0/3 | 0/4 |
| Qwen3 8B Q4_K_M | 3/3 | 3/3 | 4/4 |
| Gemma3 4B Q4_K_M | 3/3 | 2/3 | 4/4 |

Qwen3 8B é o candidato inicial, não uma certificação de qualidade em documentos
reais. Latências por caso: 16,25 / 2,90 / 5,56 segundos, incluindo carga inicial.
Avaliação sintética pequena: não permite estimar precisão/recall em toda a ficha.

Visão Gemma3 4B: uma imagem sintética com tabela portuguesa foi efetivamente
processada na GPU (4 346 470 528 bytes VRAM), em 7,43 s, com JSON válido.
Os três campos esperados estavam incorretos. Operacionalidade de visão: PASS;
qualidade desta fixture: FAIL. Não foi usado para interpretar PDFs privados.
Resultado preservado em vision_benchmark.private.json; não é recomendado com
base neste teste para extrair valores de plantas/tabelas reais.

Comparação posterior na mesma imagem/schema, think=false: Gemma3 voltou a falhar
0/3campos (13,64s,GPU4,35GB); Qwen3.5 instalado passou3/3 (26,64s,GPU5,92GB).
vision_comparison.json contém métricas; outputs ficam privados. Qwen3.5 é candidato
de visão, não validação de plantas/PDFs privados nem integração VLM mediada na PIF.

| Embeddings locais | Dimensão | Primeiro resultado correto | MRR | Tempo do lote, com carga |
|---|---:|---:|---:|---:|
| Potion multilingual Model2Vec | 256 | 6/8 | 0,8750 | 3,70 s |
| BGE-M3 | 1024 | 7/8 | 0,9167 | 36,47 s |
| Qwen3 Embedding 0.6B | 1024 | 7/8 | 0,9375 | 11,26 s |

Corpus e perguntas são totalmente sintéticos e idênticos entre modelos.
Qwen usa o prefixo de consulta apropriado. A configuração funcional existente
não foi substituída com base apenas neste teste. Após a bateria real, a seleção
funcional recomendada é Qwen8B+QwenEmbedding0.6B já instalados. Alternativas foram
consultadas em fontes oficiais; não há vantagem demonstrada para substituir os
modelos validados. Os downloads posteriores foram autorizados para comparação.
Ver docs/MODEL_ASSESSMENT.md. Não se certifica superioridade universal nem qualidade
documental humana completa.

## Isolamento e GPU

O proprietário autorizou expressamente um runtime temporário isolado, utilizando
os pesos existentes em read-only. Não se alterou o daemon Ollama global.
O container tem network=none, apenas lo, nenhuma rota externa, root read-only,
capabilities removidas, no-new-privileges e OLLAMA_NO_CLOUD=true. Uma tentativa
de ligação TCP externa devolveu errno 101. A comunicação usa um socket Unix
privado; o relay não permite downloads, pull, modelos remotos nem gestão de pesos.

GPU é obrigatória por instrução posterior explícita. CUDA na RTX 4060 foi
observada, incluindo 37/37 camadas do Qwen3 8B e cerca de 6,1 GiB de memória
total de execução. O relay foi reforçado para pré-carregar sem dados privados,
forçar num_gpu positivo e verificar nome/digest/size_vram antes e depois de cada
inferência. Sem prova de GPU, falha fechado. Embedding Qwen: prova adicional
de size_vram=1 836 315 456 bytes. Métricas novas ficam no log privado de transporte.

Artefactos: inference_isolation.json, ipc/attestation.json e
inference_transport.private.jsonl. Estes ficheiros não contêm texto documental.
Não existe cliente de inferência cloud nem caminho de fallback no código adicionado.

## Paperless e segurança

Importações reais: PASS; OCR local: PASS; originais preservados: PASS.
Os dois documentos financeiros permanecem owner-only e excluídos da indexação.
DOC-003 recebeu aprovação privada explícita para o ensaio local: conserva a
classificação restrita, é lido por uma service account própria read-only e é
encaminhado para uma base isolada no servidor PG existente. Contas normais
sync/reader/outsider continuam a receber 403/404. A conta do extrator recebe
403/404 nos dois documentos financeiros. Nenhuma credencial pessoal foi redefinida.

Incidente de duplicação: a primeira repetição foi aceite pela configuração
CONSUMER_DELETE_DUPLICATES=false. Configuração corrigida para true no laboratório
e no Compose de produção. Reteste PASS: zero novos documentos e originais intactos.
A cópia criada pelo primeiro teste foi retirada do arquivo ativo depois de verificar
o hash e preservar o documento originalmente importado. Evidências privadas:
duplicate_initial.private.json, duplicate_cleanup.private.json e duplicate_test.private.json.
Esta opção atua nas cópias de consumo, não na pasta original read-only.

Os oito roles PostgreSQL deste laboratório receberam passwords aleatórias privadas.
O segredo de sessão Paperless foi substituído; a password pessoal do utilizador
não foi alterada. Recuperação e estado privados em local/lab.database.private.json
e local/lab.private.env (0600). O PostgreSQL pessoal não foi tocado.

Um diagnóstico pytest mostrou tokens sintéticos do laboratório. Os três tokens
Knowledge foram revogados/renovados; testes seguintes ocultam tracebacks com
credenciais. Não foram expostos textos reais nem credenciais bancárias.

## PIF e typed routing

Incidente reproduzível e comunicação efetivamente entregue:
docs/incidents/PIF-LOCAL-LLM-001.md. O agente PIF confirmou ownership e lacunas:
ausência de geração estruturada mediada, routing discriminado por tipo e
extração do PDF arquivado por página física. Nenhuma alteração ao core PIF foi feita
por este projeto. A versão inicial observada era 1ab5a54b4c0cc905c87f88e530ff5117999d32ff.

Contrato combinado: ProcessorContext.structured_outputs com alinhamento de índices,
identidade/revisão/hash de entrada, output JSON, modelo/digest/métricas; processor
sem rede nem segredos. Manifest fornece instructions/response_schema aprovados.
EmbeddingBatch fornece record_indexes. Contratos de destino fazem allowlist de
record_types e record_schemas. GPU é obrigatória e foi verificada nos providers PIF.

Primeira correção do proprietário (prova histórica0.3.2): core assinado `4eaf211136097836fd88e5613e7b874c2dc38017`,
wheel SHA-256 `48c0fdacfa52fdcecdb13785cb014c09b8da96a195b8a2705db37f52fbcb865c`.
SDK oficial 0.3.1, hash registado em vendor/pif-sdk/README.md. Execução congelada
a partir do wheel, sem importar código de um checkout mutável. O restore PIF
0.3.2 não é utilizado: o proprietário identificou uma vulnerabilidade, entretanto
corrigida e retestada na0.4.0 descrita abaixo.

PreparePages, AIExtractor e EmbeddingProjection foram publicados, aprovados e
deployed no registry de teste pelas interfaces oficiais. Processor 1.0.2:
wheel SHA-256 `b0e60ff1f5824ef68f0e093fdc8ea9a2ea72d4491ab9dfe9317122dcf9539a32`.
O modelo não escolhe SQL, base, schema, tabela, IDs de origem nem página física.

Run sintético `8ec0863ee1b84194a015b84c344bd48e`: 9 entidades, 1 chunk, 1 vetor,
9 recibos SQL, idempotência e pesquisas lexical/vetorial/híbrida PASS. Corrigiu-se
um trigger da Knowledge que usava vector_dims sem schema: a PIF restringe
search_path a pg_catalog; migrações novas qualificam public.vector_dims.

Run real **`a3ff149f7dab4209a74fa96f18839117`**, PIF API/SDK/worker reais:

| Prova | Resultado |
|---|---|
| Fonte real | DOC-003, arquivo de 83 páginas físicas, checksum e ACL verificados |
| Seleção IA | 8 páginas técnicas; as restantes continuam indexadas como texto |
| Inferência | Qwen3 8B local, 8 chamadas, 8 JSON válidos, GPU 6 559 502 464 bytes |
| Tokens extração | 12 262 entrada / 7 986 saída |
| Tempo | 195,81 s de extração; 212,84 s no percurso medido |
| SQL antes | zero entidades, chunks e vetores desta fonte |
| SQL depois | 24 propostas: 3 divisões, 6 materiais, 2 dados energéticos, 9 manutenção, 4 relações |
| Índice | 85 chunks e 85 vetores locais de 1024 dimensões |
| Ativação | sucesso PIF, auditoria de inferência/GPU, 9 recibos e evidência SQL exigidos |
| Repetição | mesmo run/idempotency key; contagens inalteradas |
| Pesquisa | lexical, vetorial e híbrida com fonte e página física |

Destino: `e2e_pif_home_136002e8`, no cluster já existente em 55439. Foi escolhido
para conter o ensaio privado e preservar home_knowledge em uso. Isto **não**
cumpre ainda a condição literal de publicar estes registos em home_knowledge.
Nenhum equipamento foi extraído neste subconjunto de páginas. Não se presume
que os equipamentos estejam ausentes do documento ou fisicamente instalados.
Todos os 24 registos continuam propostas; aprovação humana não é inventada.

Tentativas anteriores preservadas: uma excedeu os tokens de saída; outra extraiu
54 propostas em 16 chamadas/348 s mas excedeu o budget de embeddings da PIF
(144 × 1024 > 100 000 valores). Zero destinos ativados nesses casos. O segundo
incidente foi entregue ao proprietário, incluindo reprodução sintética, em
docs/incidents/PIF-ERROR-CODES-002.md. Não se implementou batching paralelo fora da PIF.

Batching144×1024, erros seguros e restore foram corrigidos pelo proprietário e
integrados através da release imutável0.4.0/SDK0.3.2; os retestes estão abaixo.
O owner confirmou a lacuna
original_pages para PDF nativo multipágina sem arquivo; não há fallback silencioso.

Reconciliação operacional real: sync --mode pif submete snapshot por domínio via
SDK, worker executa, ativação exige evidência, fonte pending fica invisível.
No ensaio histórico, SQL manteve24/85/85 e a reconciliação repetida submeteu zero
novos runs (211,85s). O artefacto pif_sync.private.json foi atualizado pelo reteste
0.4.0 seguinte; o run A3 e as suas auditorias continuam preservados. As contagens
atuais são51/144/144, ligadas ao run0.4.0, sem confundir gerações.

Controlo negativo real `442e2cfa23be481986a3b1c26f883863`, namespace sintético:
removido o processor IA,9entidades→0, mantendo1chunk/1vetor, zero chamadas LLM.
Ativação sem auditoria de inferência foi recusada e a base privada ficou intacta.
Evidência: negative_ai.private.json. Não foram usadas entidades hardcoded como
substituto de inferência neste teste de integração.

### Reteste efetivo com PIF0.4.0

Release assinada v0.4.0 verificada: commit
61f26d15462c9cc2fb4e540e1fc14d4c5e7b1a4b, core wheel SHA256
85d58b05f7e5ce92cd108364d6133ef57bc13175ac757ba30d6cb6717ed697ae,
SDK0.3.2 SHA256 fba55f56e30cc9486eac4a61194efa9bed7cb146ba39a9f3d8b21319e794a9d9.
Novos envelopes de conexão api_version=pif/connection/v1,kind=connection, refs
imutáveis novos e tokens restritos. Snapshot de rollback do controlo0.3.2 mantido.
Nenhum core PIF editado. O runtime de controlo continua SQLite de desenvolvimento,
com sandbox_enforced=true e production_ready=false, sem promoção implícita.

Run **49e08e1a88314b2f8da79b32aee88db6**, mesmo DOC-003 real, chunk_size1600:
83páginas→144chunks;16chamadas Qwen8B/16JSONválidos,17784tokens entrada,
13542saída,337,65s de geração, GPU6559502464bytes. Processor:51aceites/39rejeitados.
Embeddings:3batches/3chamadasGPU,52992tokens,16,34s,dimensão1024.
SQL85/85→**144chunks/144vetores**,24→**51propostas**:2divisões,5materiais,
4equipamentos,6energia,22manutenção,4relações e8pendentes. Nenhuma confirmação
física/humana automática. Gate de ativação, recibos, pesquisa e submissão repetida
sem novo run passaram;362,15s no ensaio. Idempotência refere-se à mesma chave de
submissão; não se promete geração bit a bit idêntica em nova execução do modelo.
Evidências:pif_sync.private.json e pif040_real_audit.private.json.

O proprietário confirmou um limite de produção ainda aberto:200000valores/4MiB
por resultado agregado e apenas snapshot completo por pipeline/target. Um ensaio
sintético288×1024 foi recusado antes de inferência. Batching de provider não resolve
crescimento ilimitado do domínio; snapshots parciais no mesmo namespace apagariam
outras fontes. Percurso seguro por fonte/janela com receipts/fences e manifesto
completo ainda não existe. Gap comunicado e reconhecido; não se aumentaram limites
nem se construiu ETL alternativo. É um gate para uso diário em maior volume.
O incremento0.4.1 publicado pelo owner trata original_pages/refs, sem alegar fechar
essa capacidade. O teste144chunks passou; não equivale a validar domínios arbitrários.

### Versões documentais e runtime reproduzível

Teste real em fixture nova: PDF substituído por update_version; texto antigo
oculto antes do sync, nova versão processada pela PIF e SQL sem texto obsoleto,
uma única fonte, download SHA256 da versão nova igual ao upload. A fixture ficou
retida sem aprovação de indexação. PASS em generic_version.json. Corrigiu-se um
bug Knowledge A→A+B→A: o snapshot antigo não pode reutilizar um run anterior ao
fence atual. Migração control004 e regressão mantêm idempotência por geração;
ver incidents/KNOWLEDGE-DISPATCH-003.md. O core PIF não foi alterado.

Durante QA, observou-se daemon global0.24.0 e executável disponível0.40.13; o
reinício do runtime temporário passou a exigir metadados manifests-v2 e não
encontrou os modelos no formato anterior. O guard GPU/modelo falhou fechado.
Recuperação: bundle oficial0.24.0, SHA256
15c5f8d66ba06e0d3b4719df8868612dbd66e14e82760929bb3552e1657cdcdb,
binário b2e45ade9cb754a079f74645e1183d613f582d98f7354b05f4f9a5bd81f8e0c9,
instalado apenas em local/runtimes. Bibliotecas/binário fixados read-only,
metadados privados graváveis, blobs originais read-only, network=none. GPU e
PIF voltaram a passar. Nenhuma alteração/reinício ao daemon global.

### Dois modelos novos: download, inferência e documento real

Ambos os downloads pedidos pelo proprietário terminaram no store do projeto.
O container de transferência ficou parado depois da conclusão: sem documentos,
sem portas e sem inferência. Não se alterou o daemon global. Os13blobs únicos,
7924373473bytes ao todo, passaram SHA256 e tamanho; receipts privados em
local/models/download-status. O SHA do manifesto local é registado separadamente
do digest devolvido pelo runtime, pois serialização/anotações locais podem diferir.

| Modelo | Digest efetivamente verificado no runtime | Bytes do pacote |
|---|---|---:|
| qwen3-vl:4b-instruct-q4_K_M | 84f7ed8042fa7cdbd902f7dcb7d0370e032095047cc3244179f263b77b5bc318 | 3337225651 |
| gemma4:e2b-it-q4_K_M | b37049369adfe3d2b653af0ab301a062ca5cbe96ace6aa0d3f2559ee9b563fc2 | 4587156505 |

Runtime de comparação0.40.13 fixado no projeto, network=none, só loopback interno,
sem rotas; tentativa externa errno101, OLLAMA_NO_CLOUD=true, blobs read-only,
root read-only, UID1000, capabilities removidas e GPU comprovada antes/depois.
O relay11436 permite apenas os dois pins; não aceita pull ou modelos remotos.
Logs/saídas permanecem privados. Não foi efetuado fallback para cloud.

Mesmo benchmark textual sintético: ambos3/3JSON,3/3evidência e4/4factos esperados.
Qwen3-VL:40,71/1,43/2,80s; Gemma4:136,61/0,74/1,48s. Primeiro caso inclui carga.
Mesma imagem/tabela sintética: Qwen3-VL3/3campos,14,11s; Gemma4 2/3campos,
24,04s, errou a referência do pavimento. No Qwen3-VL, API reportou3,57GBVRAM.
Em Gemma4, API reportou apenas0,33–0,47GiB, mas nvidia-smi observou3092–3194MiB
com este modelo e sem outro residente: não atribuir o total de memória ao valor
parcial da API. Comparações entre runtimes/caches não são throughput controlado.

Executou-se scripts/e2e_model_document.py com o mesmo DOC-003, mesmas oito
páginas/dezasseis janelas, mesmos processors home_ai1.0.2 e os144tuplos de
página/chunk/hash idênticos ao baseline. Conector, inferência, Typed Outputs e
nove targets são da PIF0.4.1 real. Cada candidato tem base/roles/bindings próprios,
no PostgreSQL55439 existente, sem escrita manual de entidades nem alteração ao
baseline51/144/144. Contagens SQL, dimensões1024, recibos, ACL e repetição sem
nova submissão foram verificados. A primeira publicação recusou requirements.lock
em falta no novo diretório do manifest; corrigiu-se a configuração Knowledge com
o lock imutável verificado, sem alterar a PIF nem enfraquecer a validação.

| Métrica real | Qwen3 8B baseline | Gemma4 E2B | Qwen3-VL4B |
|---|---:|---:|---:|
| PIF | 0.4.0 | 0.4.1 | 0.4.1 |
| Chamadas/JSON válidos | 16/16 | 16/16 | 16/16 |
| Tokens entrada/saída | 17784/13542 | 16288/6565 | 17656/7480 |
| Tempo geração | 337,65s | 58,51s | 147,50s |
| Aceites/rejeitados pelo processor | 51/39 | 39/23 | 35/19 |
| Divisões/materiais/equipamentos | 2/5/4 | 0/12/2 | 1/7/3 |
| Energia/manutenção/relações/pendentes | 6/22/4/8 | 5/18/0/2 | 5/12/6/1 |
| Chunks/vetores1024 | 144/144 | 144/144 | 144/144 |
| Embeddings locais | 3chamadas/16,34s | 3/62,96s | 3/8,44s |
| Tempo E2E | 362,15s | 141,28s | 174,56s |

Runs: Gemma4 **9e600ddb39e94221a5c72453a6d88746**;
Qwen3-VL **5663a1a40c7346ecb230f0a5f1188cf1**. Bases correspondentes:
e2e_model_gemma4_354ed658 e e2e_model_qwen3_vl_a508be0e. Auditoria com modelo,
digest, tokens, duração e GPU está em model-document/<modelo>/audit.private.json;
resultados e before/after SQL em result.private.json. Contagens de propostas e
schema válido não são precisão/recall nem confirmação física. Todos estes dados
continuam propostas, sem aprovação humana inventada.

Clientes reais com credenciais/DSNs separados por serviço e root read-only:
Gemma4 REST8/8HTTP200,6documentadas/2unknown; energia e pergunta financeira sem
resposta fundamentada. MCP descobriu9tools e executou4consultas; isolamento de
fonte/domínio passou. Qwen3-VL REST7/8HTTP200,4documentadas/3unknown; a pergunta
financeira devolveu503 porque o modelo declarou documented com citations=[]:
recusa correta do servidor, **falha de fiabilidade do modelo neste teste**. Não
se relaxou o guard. MCP9tools/4consultas e recusas de domínio passaram, mas a
bateria REST completa do candidato é FAIL. O harness agora exige todos os status
esperados, evitando confundir execução terminada com aprovação. Baseline Qwen8B
mantém8/8REST200 e resposta financeira unknown sem citações.

### Visão de uma página real: limitação demonstrada

scripts/e2e_real_visual_probe.py verificou ACL/fingerprint/checksum/tamanho do
arquivo antes/depois. A página física65 foi escolhida pelo mapa OCR existente
como página densa relevante, não como página em branco. Renderização local
Poppler num container network=none, PDF read-only e saída privada; nenhum pixel
ou texto privado foi enviado ao assistente. Qwen3-VL, imagem2000px idêntica em
duas tentativas: prompt conciso e schema explícito. Ambas GPU/JSONválido, mas
**zero entidades**,8,51s e8,73s. Artefactos em visual-probe/, sem escrita de domínio.

É um ensaio VLM local direto de avaliação, **não uma integração visual na PIF**.
O provider/SDK0.4.1 mediam texto, não imagens. A extração visual de tabelas densas,
plantas e83páginas não está aprovada. Não usar o sucesso da tabela sintética como
substituto desta falha real nem criar um motor paralelo de ingestão.

Decisão atual: manter Qwen3 8B e Embedding0.6B no perfil validado. Gemma4 é mais
rápido nesta seleção, com cobertura diferente; Qwen3-VL é candidato de visão com
limitações reais e uma falha RAG. Não promover automaticamente nenhum. Avaliação
semântica humana e ground truth completo continuam pendentes.

### PDF original multipágina, PIF0.4.1

Pré-release assinada v0.4.1 verificada:commit bb829aaabe83ff94593215f4dd3030941ff0811a,
core wheel d558e29c8054010d8da130ee24b949396b55e21f4d702e759ab9a052191e04b3,
83853bytes; digest igual ao asset publicado. SDK0.3.2 inalterado. Backup oficial
do controlo anterior guardado antes da troca. Nenhum código core PIF alterado.

Fixture nova, PDF nativo de duas páginas, original SHA256 igual ao upload e
metadata has_archive_version=false. Perfil explícito paperless-original-pages-ai-v1,
content_mode=original_pages, sem fallback/OCR na PIF. Base genérica descartável
nova no mesmo servidor, namespace independente. A coleção inclui também a fixture
astronómica de uma página:três páginas ao todo. Run6593c263df6b4c47833255d08c7bc256:
3chamadas Qwen8B GPU,3JSONválidos,1523tokens entrada/861saída,23,69s; embedding
1chamadaGPU149tokens. SQL0→5factos/3chunks/3vetores1024,3recibos, página2
confirmada em chunks/factos e nos três modos de pesquisa. Repetição5/3/3 estável,
sem nova submissão. Estado/metrics:native_pdf.json e auditoria privada.
Após a prova, --cleanup retirou aprovação da fixture nova e a PIF retraiu os seus
derivados:5/3/3→2/1/1, conservando a fonte astronómica anterior. O PDF sintético
fica retido em revisão, sem contaminar a coleção single-page de outros ensaios.
Evidência:native_cleanup.json. O resultado5/3/3 é a prova anterior à retração.
O domínio privado51/144/144 não foi alterado por este ensaio. A fixture e base
descartável foram criadas depois do checkpoint de seis bases; não são incluídas
retroativamente nesse arquivo.

Processor Knowledge document_ai1.0.2 publicado pelas interfaces oficiais, wheel
5f7af8dd91b271e663c7c4932aecc41c6c668c3104abcd70d9ca7190f3fae3c6.
Corrige a pressuposição página1 do antigo perfil single-page. Tentativa1.0.1
preservada/cancelada: quote com whitespace diferente foi recusada antes de ativar.
1.0.2 valida página/sujeito/valor e mapeia para um intervalo literal contínuo da
fonte no plugin isolado, antes de Typed Outputs. JSON/lineage/routing continuam
mediados pela PIF. Ver incidents/KNOWLEDGE-GENERIC-PAGES-005.md.

## Segundo domínio sem dependências da casa

Base isolada e2e_generic_5d2c7a06 no servidor PG existente, adaptador generic,
ausência de schema core verificada por SQL. Processors document_ai1.0.0 publicados,
aprovados/deployed; wheel SHA256
515bc29ea652b5b880eb197f7bedfba1ec580abb8f63bd372878f2df25cbf41a.
Fonte sintética de astronomia realmente importada no Paperless; perfil explícito
single-page-ai-v1 verifica page_count=1. Não se apresenta como teste de PDF nativo
multipágina nem como outro documento privado.

Run `7c3eb7e205594522817ac041e3988d97`: Qwen8B localGPU,1chamada/JSONválido,
474tokens entrada/480saída,14,49s; embedding1chamadaGPU,68tokens,2,12s.
SQL0→2factos/1chunk/1vetor1024,3recibos,ativação e repetição idempotente PASS.
A primeira execução do harness falhou ao serializar UUID depois de executar os
testes reais; corrigida a serialização e repetida sem nova inferência. O tempo
2,24s do reteste cached não é atribuído à extração inicial.

REST/MCP na imagem construída:401anónimo,403outrodomínio,fonte sem ACL→[],review
sem escopo→403,review humana→200,registo PIF permanece proposto em SQL e decisão
em tabela própria. RAG local com fonte PASS; cliente MCP oficial descobriu9tools,
consultou factos genéricos e negou inventário de domínio não autorizado.

Revogação/reprocessamento, apenas fonte sintética: retirar aprovação fecha leitura
imediatamente; PIF processa snapshot vazio, SQL2/1/1→0/0/0. Repor etiqueta e
processar novo run recupera2/1/1; a aprovação humana anterior não transita.
Artefactos: generic_run.private.json, generic_clients.json e generic_lifecycle.json.

## REST, MCP e RAG local

Regressão mais recente:19 testes selecionados PASS com PostgreSQL, REST HTTP,
clientes MCP oficiais e contratos SDK;34 testes unitários PASS (conjuntos
parcialmente sobrepostos, não somar). Um conjunto anterior de25 passou antes
destas alterações. A revisão documental foi ainda executada por HTTP/SQL
no domínio PIF sintético: escopos, auditoria, decisão humana e recusa de runs antigos.
Testes de contrato adicionais rejeitam destinos arbitrários, confirmação física
pelo LLM, páginas erradas, quotes inexistentes e campos sem evidência.

RAG com fontes sintéticas reais no Paperless/PostgreSQL: cinco respostas REST e
uma resposta MCP HTTP executaram Qwen3 8B local. Quatro perguntas factuais tiveram
citações verificadas; pergunta sem evidência devolveu unknown sem citações.
Uma consulta foi no domínio genérico de astronomia, com base distinta e identidade
sample-reader; não utilizou dados nem pressupostos do domínio da casa.
Cada chamada Ollama do reteste verificou GPU e digest, com 6 559 502 464 bytes
VRAM para Qwen3 8B. A versão atual MCP tem nove ferramentas, incluindo factos
genéricos, com autenticação e isolamento entre domínios.
As permissões são verificadas antes da recuperação e novamente após a inferência.
Primeira bateria privada na imagem construída: pesquisa, entidades e fontes via
REST/MCP PASS; 3/8 perguntas REST devolveram 200 e 5/8 falharam fechadas por
citações reescritas. A pergunta financeira devolveu unknown sem citações.
Uma resposta MCP falhou pela mesma validação. Resultados completos ficam privados.
Correção e reteste concluídos: modelo seleciona IDs de evidência e o servidor
anexa excertos originais, sem relaxar a correspondência ao texto da fonte.
**8/8perguntas privadas REST devolveram200**, sete documentadas e uma financeira
unknown sem citações; resposta MCP com fonte também passou. As51entidades atuais
continuam propostas, sem confirmação física. Prova operacional de fontes não
substitui uma avaliação humana semântica das respostas.

Incidente corrigido: maxLength=6000 excedia o limite de repetição da gramática do
runtime. Resposta limitada a 1600 caracteres e novamente validada. Durante a
falha o serviço devolveu 503, sem procurar outro fornecedor.

Corrigida ainda fuga potencial de factos derivados do inventário: antes eram
filtrados por domínio sem a ACL da fonte. Agora inventário e ranking de entidades
exigem origem/fingerprint/revisão/decisão atuais; teste real PG/Paperless confirmou
leitor autorizado e outsider sem acesso nem ranking pelo valor privado.

## Falhas e recuperação executadas

PNG sintético importado pela API nativa:OCR português pesquisável,200caracteres,
PDF arquivado gerado, original SHA256 igual e leitor não autorizado recusado.
Reupload recusado como duplicado com delta documental0. Fixture retida em revisão,
sem aprovação de conhecimento. Evidência:image_import.json. O checkpoint de seis
bases antecede esta fixture; a prova de restauro de documentos reais permanece.

Formatos adicionais reais com dados sintéticos: TXT UTF-8 importado,96caracteres
pesquisáveis, original SHA256 igual e reader sem ACL recusado; sem PDF arquivado
na configuração atual. TIFF RGB/300DPI: importação/OCR200caracteres, PDF arquivado,
original SHA256 igual e ACL recusada ao reader. Primeiro TIFF gerado tinha DPI1;
falha da fixture preservada e corrigida, reteste PASS. EML: upload aceite mas
tarefa assíncrona falhou ao converter para PDF (Connection refused); BLOCKED por
conversor local indisponível. Nenhuma destas fixtures foi aprovada para indexação
e não se alega PIF/IA nesta bateria. Script:e2e_format_import.py; evidência:
format-import/result.json e tarefas/logs privados. Criadas depois do checkpoint
v3, não incluídas retroativamente no arquivo. Matriz:docs/FORMATS.md.

doctor revisto verificou quatro domínios, catálogo, índices e modelos por digest
em serviços reais, sem chamadas de inferência (log inalterado). Modelos Ollama
instalados não são confundidos com ficheiros Model2Vec ou residência atual na GPU.
Evidência:doctor.private.json. A indisponibilidade é sanitizada por código.

Regressão detetada nos testes: o cleanup de um teste restrito substituía o catálogo
pela configuração legada de dois domínios e desativava os domínios AI. REST recusou
com403, sem expor fontes. Configuração revista reposta; teste e onboarding QA
passam a preservar outros domínios ativos. O teste corrigido passou e o reteste
completo privado8/8REST200,unknown0citações,MCP9tools voltou a passar na imagem
5b8ccf7fc0dee4516443e939e1a751988f2e309fb2d8c0d376efc46155029218.
Esse cenário era configuração de QA, não revogação dos documentos originais.

Sem parar serviços existentes, processos de consulta sintéticos apontaram para
endpoints loopback indisponíveis. LLM, embeddings e PostgreSQL indisponíveis
devolveram503 sem resposta/citações nem credenciais; pesquisa lexical continuou
operacional quando apenas IA falhava. SQL permaneceu intacto. Plano PIF válido
foi aceite; processor inexistente e routing não allowlisted recusados com403 e
códigos resource_not_found_or_forbidden/typed_target_contract_not_allowlisted.
Evidência: faults.json; diagnósticos completos ficam privados em faults/.
Contratos SDK também recusam JSON/evidência/linhagem inválidos. O cenário de interrupção real de worker foi executado depois, conforme abaixo;
não se simula falha de PostgreSQL pelo crash desse processo.

Interrupção real de worker: **PASS**, scripts/e2e_worker_recovery.py, PIF0.4.1
congelada, dados sintéticos e base nova no servidor55439. Controlo durável também
em PostgreSQL, sem promover/migrar o controlo de QA existente. Hook oficial
Worker.after_target envia SIGKILL ao próprio processo depois de o primeiro target
confirmar commit e antes de atualizar o ledger PIF. SQL0/0/0→2/0/1
(linhas primeiro/segundo target/recibos), run running/attempt1. Após expirar o
lease real3s, CLI oficial worker --once recuperou o mesmo run, attempt2 succeeded,
SQL2/2/2, sem duplicação e resubmit idempotente. Run9852f5bf7e394f028af52d812cb7f61f;
worker-recovery/result.json. Não se alteraram timestamps, receipts ou código PIF.
Este teste de transporte não usa IA e não prova atomicidade entre vários targets,
nem persistência do resultado de uma IA não determinística entre tentativas.
Essa última garantia continua a depender da evolução PIF0.5. O teste cria uma DB
descartável posterior ao checkpoint v3, sem a incluir retroativamente no arquivo.
A primeira preparação do harness recusou DSN libpq sem URI; configuração corrigida
e tentativa inicial preservada. Não foi falha do worker.

Backup/restauro mais recente: **PASS no QA**, nove dumps PG18 + quatro diretórios
Paperless + configuração/código por allowlist/wheels/controlo PIF0.4.1/evidência
privada dos novos modelos. AES-GCM e manifesto504entradas verificados; restauração
em bases novas no MESMO servidor. Todas as contagens coincidiram antes do arranque.
Paperless isolado:3originais SHA256 iguais, OCR/contagem/password preservados e
sanity checker aprovado. Roles SELECT-only recuperaram51propostas privadas,
2factos genéricos,2factos do perfil nativo e39/35propostas dos candidatos; três
modos de pesquisa passaram nos domínios baseline/genérico/candidatos com ACL live.
O controlo PIF correspondente restaurou7tabelas e cinco run IDs ligados às fontes
SQL ativas. Pipelines restauradas não foram executadas contra targets originais;
identidades PIF requerem reemissão. Resultado:restore_drill_v3/result.private.json.
Containers de restauro parados, bases/ficheiros preservados e serviços principais
ativos. Os checkpoints anteriores de seis e cinco bases continuam preservados.
Pesos públicos não estão no backup: ficam identidade/pins/receipts para reprodução.

O arranque inicial do clone revelou uma corrida: instalação por apt do idioma
português concorria com os checks Django e o serviço saiu. Corrigido por imagem
derivada com dados por verificados por SHA256, língua por+eng mantida e instalação
em runtime desativada. Imagem local b0b88ddeacb43620d0d69f9f59cf1c7e75e13b4ea05afb1855af1bf917faa930;
deploy/Containerfile.paperless-pt-offline e manifesto privado permitem reprodução.
Compose de produção exige uma imagem revista com português incluído.

Ensaio independente PIF0.4.0 também PASS: CLI oficial backup/restore,7tabelas
iguais, processor restaurado executado sem IA, identidades excluídas e manifesto
hostil com caminho absoluto recusado sem escrita exterior. Evidência:
pif040_restore.latest.private.json. Offsite, custódia separada da chave e agenda
de backups continuam pendentes; chave e arquivo juntos no QA não cumprem produção.

## Preparação de operação

Imagem de aplicação construída e executada com root read-only/caps removidas e
secrets separados. MCP não recebe DSNs; API não recebe migrator/writer PIF nem
credenciais do domínio privado quando serve só generic. Compose de produção usa
PostgreSQL externo e binds loopback. Bootstrap de fixtures foi protegido contra
arquivo com documentos reais; restauro antigo que criava segundo PG foi retirado
da execução. Plano de grants PIF é verificado contra tabelas das migrações reais.
Procedimentos atualizados:docs/PRODUCTION.md,OPERATIONS.md,PIF_INTEGRATION.md,
BACKUP_RESTORE.md,TAILSCALE.md. Isto prepara deployment; não o declara aplicado.
Compose validado sem arranque. Imagem de aplicação seguinte
6d866009de69ccde739467ebdbda2c0bd510f90ba16b0ae3847d588411ca3722 inclui a opção
operacional --archive-generation. Em Paperless3.4 o default auto omite arquivo
de alguns PDFs nativos; a preparação usa PAPERLESS_ARCHIVE_FILE_GENERATION=always,
com revisão da configuração UI/API que prevalece sobre ambiente. Nenhuma
preferência existente foi alterada automaticamente. Não usar a variável antiga
OCR_SKIP_ARCHIVE_FILE, sem efeito nesta versão.

## Matriz de aceitação atual

| Condição | Estado | Evidência / limite |
|---|---|---|
| Documento real no Paperless | PASS | três imports API e downloads SHA-256 |
| OCR utilizável | PASS parcial | texto disponível; fidelidade técnica/tabelas ainda a avaliar |
| PIF recupera documento real | PASS | archive_pages, 83 páginas e checksum |
| LLM local interpreta dentro da PIF | PASS | 16 chamadas GPU atuais, tokens, JSON e auditoria |
| Entidades reais verificadas e typed outputs | PASS parcial | 51propostas com evidência; cobertura semântica ainda a avaliar |
| Routing e persistência real por tipo | PASS | sete tipos em tabelas distintas,9recibos |
| Embeddings locais do documento real em pgvector | PASS | 144×1024, dimensão verificada por SQL |
| SQL antes/depois e idempotência PIF | PASS | 0→24/85/85 histórico;24/85/85→51/144/144 em0.4; repetição sem novas linhas |
| REST/MCP com fontes reais privadas | PASS | 8/8REST200 e MCP; qualidade semântica integral ainda pendente |
| Autorização dos documentos privados | PASS parcial | sourceDenied/domínio negado; revogação ativa testada em fonte sintética |
| Isolamento de inferência | PASS | runtime sem rede e transporte auditável |
| GPU obrigatória | PASS no QA e reteste sintético atual | NVIDIA recuperada; Qwen8B/embedding1024 offlineGPU; produção PIF ainda não ativada |
| Controlo negativo sem AI | PASS | PIF real:9entidades→0,zeroLLM; privado intacto |
| Falhas de IA/embedding/PG/routing/worker | PASS no alcance ensaiado | 503failclosed/403plan; SIGKILL recuperado; OCRdeferred real com SQL/REST/MCP, recuperação/idempotência/revogação PASS |
| Segundo domínio com IA sem casa | PASS | DBprópria,2factos,vetor,REST/MCP,revogação/reprocessamento |
| Backup/restauro após dados reais | PASS nos conjuntos ensaiados | QA v4:11DBs/4dirs/ambos controlos; produção:4DBs/4dirs/186ficheiros e SanDisk; custódia independente/agenda pendentes |
| Tailscale privado dos serviços Knowledge | PASS no alcance ensaiado | três listeners autorizados, TLS/login/Bearer/REST/MCP; login Paperless noutro dispositivo confirmado pelo proprietário; API/MCP remotos NOT_RUN |
| Comparação e decisão de modelos | PASS parcial | dois downloads verificados, sintético e PIF real medidos; QwenVL RAG/visão real falharam; qualidade humana pendente |
| PDF nativo multipágina sem archive | PASS | Paperless real, PIF0.4.1, processor1.0.2, SQL/vetores/página2/idempotência |
| PNG/TIFF/TXT no Paperless | PASS | OCR ou texto nativo, hash e ACL; archive PNG/TIFF; IA destas fixtures NOT_RUN |
| EML/Office | PASS fluxo/consulta; qualidade factual PARTIAL | Cinco formatos com PIF/IA local/Typed Outputs/SQL/vetores e fontes; melhor candidato4/5 com factos aceites |
| Produção diária multi-domínio | EM PREPARAÇÃO | não declarada pronta antes dos gates obrigatórios |
| Crescimento acima do antigo batch agregado | PASS no QA | PIF0.5 por fonte:2×144vetores1024,IAreal,crash/recovery,revogação/update; caps por documento mantidos |

## Trabalho ainda necessário

Rever qualidade/abrangência semântica e plantas/tabelas; ativar o deployment
central PIF aprovado com GPU operacional e repetir IA/
persistência/REST/MCP nas bases novas com a versão PIF corrigida e aprovada.
Office/EML já passaram arquivo, inferência e consulta no clone; cobertura factual
e qualidade semântica continuam parciais. Checkpoint conjunto v4 e cópia externa
passaram. Restam custódia independente da chave/agenda e certificação do
deployment central PIF. Não atribuir vetores/factos QA às bases novas vazias.

O bloqueio anterior de leitura do socket Tailscale foi ultrapassado pela consulta
autorizada fora da sandbox. Os três listeners foram depois aplicados pelo
proprietário e verificados; o procedimento atual está em docs/TAILSCALE.md.

Office/Tika/Gotenberg: o Compose oficial 3.4.0 fornece integração local para
documentos Office, com Gotenberg 8.37 e Apache Tika 3.3.1.0. Ver o
[Compose oficial da versão](https://github.com/paperless-ngx/paperless-ngx/blob/v3.4.0/docker/compose/docker-compose.postgres-tika.yml).
Esses conversores ainda não estão instalados/validados: o pull das imagens
públicas falhou no credential helper Docker desta sessão. Não foi acedido o
cofre nem alterada a configuração global para contornar a falha. Os formatos
Office não são declarados prontos neste estado.

## Coordenação PIF anterior à release0.5

Comunicação entregue à sessão responsável e resposta lida nesta continuação:
PIF0.5 está em desenvolvimento, com partições/fences, datasets duráveis e backup
revistos pelo owner. Ainda não foi disponibilizado wheel/tag imutável que permita
o reteste Knowledge. O owner pediu manter0.4.1 e evitar checkout mutável, snapshots
parciais ou ETL paralelo. Nenhum commit parcial foi integrado. Incidente
PIF-BOUNDED-SOURCE-004 mantém estado BLOCKED até release e teste real de duas
fontes144×1024, recuperação e revogação. Não confundir avanço comunicado com
validação efetuada neste projeto.

Reteste dos pulls Office: até com configuração Docker anónima restrita ao projeto,
sem credenciais, as duas imagens públicas foram recusadas pelo credential helper
da sessão (Operation not permitted). Nenhum cofre foi aberto e a configuração
global não foi alterada. Conversores e testes Office continuam BLOCKED; não
foram instalados serviços parcialmente validados.

Auditoria do handoff corrigiu a allowlist do arquivo de fontes: inclui os três
Containerfiles, exemplo de ambiente e locks dos processors, antes omitidos por
extensão; exclui metadados egg-info/build/dist. Verificação recusa um pacote sem
esses ficheiros obrigatórios. make sync usa agora PIF explicitamente; o percurso
local legado exige make sync-local e não é fallback de IA.

## Reteste PIF 0.5 concluído nesta continuação

A pendência de release descrita historicamente acima foi ultrapassada: tag assinada
v0.5.0, SDK0.3.3 e wheels com hashes publicados verificados, runtime novo sem
alterar o controlo0.4.1. Dois PDFs nativos sintéticos reais no Paperless produziram
288chunks/vetores1024 e5propostas por IA localGPU. SIGKILL após primeiro commit
recuperou attempt2 com apenas2chamadasLLM totais; resultado congelado reutilizado.
Revogação de A preservou B; nova versão de A retirou texto antigo e repôs288vetores.
Callback obsoleto foi recusado sem revogar a geração nova. O documento privado
passou separadamente com16chamadasGPU,51propostas/144chunks/vetores, nove targets.
REST privado8/8 e genérico3/3; MCP9tools/4consultas por domínio, ACL e isolamento.
Baseline anterior51/144/144 e hashes/mtime dos três originais reconfirmados.

Backup/restauro oficial pif-backup/3 passou com12tabelas e5datasets; identidades
excluídas. Não equivale ainda a um restauro conjunto atualizado das duas bases
novas e dos volumes Paperless.36testesunitários e Ruff passaram. Relatório detalhado
em docs/PIF_0_5_VALIDATION.md. Produção integral continua por aprovar.


## Organização e utilização diária — 2026-11-01

README e guias de utilização foram reorganizados, com arquitetura detalhada
SVG/PNG/Mermaid e explicação das nove tags Paperless observadas. O novo cliente
local usa perfis e referências privadas, REST e MCP sem expor tokens nos comandos.
51 testes unitários e Ruff passaram; ligações locais da documentação verificadas.
Clientes MCP reais pelo wrapper descobriram nove ferramentas nos perfis principal
e genérico, consultaram a API e recusaram domínio não autorizado. A pesquisa
lexical sintética passou por REST/MCP, sem nova inferência ou alterações de serviços.
Ver [validação da documentação](docs/DOCUMENTATION_VALIDATION.md) e
[rotinas diárias](docs/DAILY_USE.md). O principal mantém perfil legado; os perfis
AI continuam QA. Não houve promoção, alteração dos originais ou aprovação de produção.


## Continuação de fecho de produção — 2026-11-02

PASS no restauro complementar SQL/PIF 0.5: três bases restauradas com hashes dos
valores de todas as tabelas coincidentes; controlo oficial restaurado numa quarta
base PostgreSQL, 12 tabelas/cinco datasets e três run links ativos. Roles SELECT-only
recuperaram cinco factos genéricos/51 propostas privadas e pesquisa nos três modos.
Não foram executadas pipelines restauradas ou alteradas bases de origem.

PASS na cópia cifrada para o SanDisk autorizado: checkpoint completo v3 e
complemento 0.5, SHA-256 relido/confirmado, filesystem USB distinto; sem copiar
chaves. Isso resolve o destino externo destas cópias, não a custódia independente
da chave nem o checkpoint global atualizado com os volumes Paperless.

Correção Knowledge: um domínio falhado já não impede os seguintes no mesmo
ciclo. Regressão com PIF API/SQL reais passou e confirmou dados saudáveis intactos.
CLI sync usa PIF por defeito e só emite o resumo agregado de exceções próprias,
sem aproveitar campos summary arbitrários de dependências. A imagem existente
ainda não recebeu esta correção; precisa de rebuild/aplicação autorizados.

PASS nas falhas HTTP com processos API descartáveis: baseline semântica e resposta
local GPU com cinco citações; depois LLM/embeddings/PostgreSQL indisponíveis
produziram 503 sem resposta/credenciais. Identidade anónima e domínio indevido
recusados; hashes dos valores SQL da origem preservados. Nenhum serviço existente
foi interrompido.58 testes unitários/Ruff passaram; integração global antiga não
foi repetida contra o arquivo privado. Três originais reconfirmados por SHA-256,
tamanho e mtime. Diagramas incluem hash do modelo para detetar assets desatualizados.

A consulta Tailscale passou: nó online, Serve/Funnel vazios, 8444–8446 observadas
livres. Publicação e ensaio entre dispositivos não aplicados. Docker foi recusado
pela sandbox e a elevação rejeitada pela política; foi pedido acesso operacional
na sessão. Sem Docker, permanecem BLOCKED o rebuild/deployment, conversores e
checkpoint global. Git indisponível, custódia/agenda e decisão de runtime de
produção continuam pendentes. OCR deferred integrado continua NOT_RUN; o gate
unitário recusa runs parciais antes de conteúdo/SQL. Produção integral NÃO aprovada.

Estado e plano concreto: [PRODUCTION_CUTOVER.md](docs/PRODUCTION_CUTOVER.md).

## Aplicação delimitada em produção — 2026-11-03

O proprietário autorizou explicitamente quatro bases novas e nove roles no
PostgreSQL existente5432, com migração Paperless para destinos novos. Bases
pessoais pré-existentes, HBA, CA, servidor, VPN e firewall foram preservados.

- Criadas paperless, knowledge_control, home_knowledge e personal_knowledge;
  nove roles sem superuser/CREATEDB/CREATEROLE/BYPASSRLS, certificados próprios
  de300dias pela CA já confiada. TLS1.3/verify-full e recusa de outro certificado
  passaram. A chave da CA não foi copiada para serviços/backup da plataforma.
- Migrações canónicas home/generic e catálogo aplicadas, pgvector instalado.
  Fontes/chunks/vetores são zero nas duas bases novas; nenhum fixture promovido.
- Paperless:17documentos visíveis à identidade de verificação,35registos SQL preservados; todos os valores das tabelas iguais antes
  do arranque, três originais/OCR e passwords/tokens iguais. O primeiro arranque
  revelou idioma por ausente na imagem de origem; rollback recuperou o arquivo.
  Reteste com imagem portuguesa passou; só histórico de tarefas foi atualizado
  por COPY/UPSERT nativo para preservar alterações durante o rollback, sem DELETE
  ou DROP. PAPERLESS_DB_OPTIONS nativo usado para mTLS. Sequência conferida.
- Quatro contas técnicas/grupos de leitura explícitos, tokens Knowledge novos,
  zero partilhas dos documentos antigos. Todos os três originais privados foram
  recusados às quatro contas. Taxonomia adicionou KB/Conhecimento; nativeAIoff,
  geração de arquivos always para novas entradas.
- API/MCP pela imagem0bc5ec73ecc6a2e19a95e76edde137533e6aeae79593ccfe1a1cf7ea8cd1c640,
  fontes Python conferidos. Clientes reais owner/home/personal, nove ferramentas,
  domínio cruzado recusado. Runtime DDL recusado em SQL; MCP sem credenciais DB.
  Quatro serviços source050 QA também retestados com a imagem final.
- Reconciler não iniciado; perfil indexing exige bindings PIF e runtime GPU.
  Nenhuma inferência foi executada por estes ensaios de implantação.
- Backup novo pdkp-20261103T003136463766Z.enc:4DBs restauradas em nomes QA novos,
  hashes de todas as tabelas iguais,4diretórios/186ficheiros autenticados e cópia
  SanDisk relida SHA-256. Estado do ensaio web posterior em backup.latest privado.

A NVIDIA foi recuperada pelo proprietário: RTX4060 Laptop8188MiB,driver615.78.08.
Reteste sintético no runtime temporário networknone: Qwen8B,JSONválido,
56tokens entrada/29saída; Qwenembedding2vetores1024. GPU verificada em ambos,
loopback apenas, zero rotas e saída de rede recusada. Prova privada em
gpu-recheck.latest.private.json. Não foi feito rescan pelo agente nem alterados
PAM, passwords, drivers ou firmware. Sudo normal usa sudo-yubikey; askpass usa
o fallback sudo-password já existente, sem alterações de autenticação.

PIF-PRODUCTION-COORD-006 respondido pelo proprietário e receção efetivamente
confirmada pela CLI. Não existe deployment PIF de produção aprovado; demo0.4.0
não certifica source0.5. Pins0.5.0/SDK0.3.3 mantidos; controlo PIF reservado não
foi criado/autorizado. A receita deferred do núcleo não certifica o consumidor.

O proprietário aplicou os três listeners Serve8444/8445/8446. Após verificar o
daemon, URLs/CSRF/hosts/origens exatas e containers foram atualizados. TLS normal,
Paperlesslogin, BearerREST/MCP, nove ferramentas e recusa entre domínios PASS.
O proprietário confirmou login Paperless noutro dispositivo da tailnet; clientes
API/MCP nesse dispositivo e negação por ACL tailnet não foram ensaiados.
Funnel ausente, configuração alheia/Proton/firewall preservados. Journal privado
private-access-candidate-20261103/application/journal.private.json. Procedimento
registado em sysworkspace sem commits, pela suspensão vigente.

Aprovação E2E integral continua negada pelos critérios ainda não satisfeitos,
apesar das etapas reais PASS acima.

## Regresso da GPU, regressão de OCR incompleto e atualização — 2026-11-03

REST/RAG privado repetido:8/8respostas200 e quatro consultas MCP, com GPU local,
fontes/páginas e pergunta financeira desconhecida sem citações. Genérico:3/3REST
e quatro consultas MCP, outro tema/base e desconhecido sem citações. Anónimos,
fonte sem ACL e domínio cruzado recusados. Novas observações separadas das
baselines em `local/e2e_real/clients-recheck-20261103/`.

Defeito Knowledge reproduzido por SQL: esvaziar OCR sintético e preparar a fonte
apagava1chunk/1vetor antes do deferimento PIF. Corrigido preservando partições
PIF, mantendo fonte/rota pending e recusando adoção de namespace diferente.
Ver [KNOWLEDGE-DEFERRED-009](docs/incidents/KNOWLEDGE-DEFERRED-009.md).

| Fase real PIF0.5/Knowledge1.1 | Chamadas LLM GPU/JSON válidos | Chunks/vetores1024 no SQL | Resultado REST/MCP |
|---|---|---|---|
| Baseline D1/D2 | 2/2 | 2/2 | 2fontes,9propostas |
| D1 vazio anterior, D3 vazio novo, D2/D4 prontos | 2/2 | 3/3 | 0resultados/0factos; parcial recusado |
| OCR recuperado, scan/chave novos | 4/4 | 4/4 | 4fontes,13propostas; repetição SQL idempotente |
| D1 revogado e vazio | 3/3 | 3/3 | 3fontes,15propostas; D1 recusado |

São documentos sintéticos no clone, não resultados da casa. A alteração R2
deste teste foi feita no texto OCR pela API; o ensaio anterior de update_version
continua a prova separada de substituição nativa de PDF. Propostas variam entre
novas inferências e não representam precisão/validação humana. Todas as11saídas
LLM foram validadas pelo provider; modelo Qwen8B fixado e runtime0.24.0 com GPU
6559502464bytes. Embeddings também comprovaram GPU. O run parcial teve
errornull e dois source_deferred; SDK.wait devolveu parcial e CLIstatusexit0,
sem levar a ativação. Parcial não é rollback global.

Imagem corrigida aplicada apenas à API/MCP:
`sha256:2cc48658d28704a8a570b5b0b9373a4776bec9d304fa082a59866d374c04f656`.
Build de código sem rede, sobre imagem anterior revista, com lock/SDK iguais
verificados por hash; fontes Python conferidos. Clientes reais e HTTPS MCP
passaram. Credenciais/origens preservadas; Paperless não reiniciou, nenhuma
migração ou PIF de produção foi iniciada. Bootstrap repetido mantém a configuração.

Complemento cifrado da configuração HTTPS/imagem:
`pdkp-20261103T154303766382Z.enc`,36ficheiros autenticados, extração isolada e
cópia SanDisk relida com SHA-256. Não é novo snapshot das bases/volumes; liga-se
ao checkpoint completo anterior. Não inclui chave de recuperação nem CA privada.

## Fecho de consultas, Office e entrega — 2026-11-03

Office/EML foi efetivamente processado pelo conector Paperless, PIF0.5.0,
processor externo Knowledge, LLM local GPU, Typed Outputs e routing PostgreSQL.
Cada coorte produziu cinco chunks/vetores1024 e cinco chamadas JSON válidas.
Qwen8/processor1.1.0 e Qwen3.5/1.1.0 aceitaram factos em3/5formatos; Qwen8 com
candidato1.1.1 atingiu4/5 em duas inferências novas. Contagens2/2/0/1/2 para
DOCX/XLSX/PPTX/ODT/EML no candidato. A cobertura é PARTIAL, não precisão/recall
nem aprovação humana. Nenhum modelo ou processor foi promovido automaticamente.

Consumo posterior: cinco perguntas REST com fonte correta, GPU local e
physical_confirmation=false; MCP/PPTX também passou com fonte/página. Uma pergunta
negativa encontrou confusão de código documental com número de série. O guard
[KNOWLEDGE-RAG-010](docs/incidents/KNOWLEDGE-RAG-010.md) passou dez testes e o
reteste real devolveu unknown/zero citações/zero gerações. Os cinco positivos e
o MCP passaram; todos os valores SQL permaneceram iguais. O guard não certifica
semântica geral. Recibos completos privados e resumo em
[validation/current.json](validation/current.json).

Os dois domínios restaurados v4 passaram REST/MCP, pesquisa lexical/semântica/
híbrida e RAG GPU com três leitores SELECT-only:5factos genéricos/51propostas
home; hashes de valores de todas as tabelas dos três destinos iguais. Não se
executou qualquer controlo ou pipeline PIF restaurado.

Imagem corrigida `sha256:fe044317d9c4bc314e5d4ca07bfb60dbdc31ea84139244ae06ec67cc38081ce2`
construída sem rede/pull sobre a imagem anterior revista, lock e SDK iguais.
Aplicada aos quatro serviços QA e API/MCP de produção; arranque, autenticação,
REST/MCP e HTTPS passaram. Sem migrações, restart Paperless, alteração de
credenciais ou ativação PIF. Uma bateria privada adicional foi interrompida
quando o proprietário pediu para eliminar repetições; não é contabilizada PASS.
72testes unitários passaram/15integrações históricas excluídas. Drivers antigos
que usavam18080 agora recusam executar após a migração, antes de efeitos externos.

Complemento final cifrado: `pdkp-20261103T232341046536Z.enc`,36ficheiros,
manifesto autenticado e cópia SanDisk SHA-256
`6ce46478281e12e83c39544c2ebe36f4d545f52447d3a55087a77e0c766adf84`.
Não é um novo snapshot SQL/volumes. Chaves não copiadas; o proprietário fará a
custódia KeePassXC manualmente, ainda sem confirmação de cópia noutro dispositivo.

COORD-007 foi recebida/lida e ACK efetivamente entregue pela CLI:exit0,
queued=true, sem aviso de resume. Corrige o estado anterior: o owner PIF criou
separadamente ingestion_control/duas roles/migrações001–007, CONTROL_READY.
API/worker ainda não promovidos. A candidata0.6.0/SDK0.3.4 corrige
PIF-SEC-2026-001; não promover0.4/0.5 como sandbox segura de código/parser não
confiável. Novos processamentos dependem da candidata revista, sem alterar pins
automaticamente. Os ensaios anteriores permanecem provas históricas.

**Aprovação integral: BLOCKED.** Faltam promoção/onboarding PIF central e
compatibilidade do sandbox corrigido, runtime definitivo, fontes autorizadas e
recorrência, backup coordenado/agenda, custódia independente confirmada e
qualidade semântica/humana completa. As bases Knowledge de produção continuam
sem fontes/chunks/vetores QA. Commits/push suspensos; não declarar100%.

Recebida a proposta007 também diretamente no chat. Inventário de onboarding
preparado offline: dois domínios, doze destinos, quatro refs propostas por domínio
e três pacotes candidatos com hashes conferidos; nenhuma rede/SQL/inferência.
Handoff sanitizado efetivamente entregue ao agente PIF, exit0/queuedtrue e sem
aviso de resume. Leitura do código identificou um gate adicional Knowledge:
o reconciler chama plan/register, que exigem pipelines:write; o runner diário
proposto não tem esse scope. A adaptação para submissão efémera permanece por
implementar/validar; não ampliar permissões automaticamente. Detalhes em
[PIF_PRODUCTION_HANDOFF.md](docs/PIF_PRODUCTION_HANDOFF.md). Não se repetiram
baterias de testes nem se aplicou a proposta de produção.

## Extensão P2 completa e código candidato — após revisão007

A revisão estática PIF apontou corretamente que o primeiro inventário era uma
projeção parcial: não incluía schemas/mappings suficientes para o planner.
Foi preparada a [extensão v2](docs/PIF_ONBOARDING_V2.md), mantendo o v1 a5608d68...
inalterado. Doze datasets completos reconstruídos de schemas/fontes públicos,
com todos os contract_sha256 coincidentes; dois templates revision1/mappings e
metadata SQL/PK/DDL público. Nenhum ficheiro privado QA foi lido nesta geração.
Manifesto v2 SHA-256 e3ead7ca6d99c6d0caf496d2222dbb13727dbbc7890f5b945295e613bbf3704c.

Código candidato Knowledge implementa submissão efémera modeplan→submit com
template pin/TTL/chave estáveis, sem plan/register nem fallback; verificador de
auditoria separado e preflight da sua credencial; fonte sem archive fica pending,
sem truncar/submeter o scan nem apagar partições PIF. Revogação confirmada prevalece
após enumeração completa. has_archive_version passa a integrar metadata_revision,
exigindo reconciliação autorizada antes de implantar esta versão em índices antigos.

PASS estático:2templates/12schemas/12mappings/6args, hashes de artefactos, SDK0.3.3
com MockTransport e12testes novos; sete regressões diretamente relacionadas também
passaram. [Recibo local dirigido](validation/pif-onboarding-v2-consumer.json) e
[recibo estático](validation/pif-onboarding-v2-static.json). Não se repetiu a
bateria E2E, nem executou SQL, inferência ou PIF0.6. Não extrapolar estes checks
para compatibilidade real da sandbox corrigida, que permanece NOT_RUN.

O código preparado não foi aplicado aos serviços: imagem ativa fe044317... mantida,
reconciler desligado, pins e commits/push suspensos. A proposta de verificador
audit:read é separada do runner e ainda precisa de decisão do owner; nenhum token
foi emitido. Transporte/runtime/caller/TTL/backup e P1/P2/P3 continuam gates.

## Revisão independente v2 e delta de metadata v3

PIF reportou conferência independente dos oito ficheiros v2, doze hashes de
datasets, schemas/mappings, dois templates, seis argumentos e19origens DDL;
não foi uma execução runtime. A observação de proveniência da flag de arquivo
foi tratada no [delta v3](docs/PIF_ONBOARDING_V3.md): get_document consulta agora
metadata/ explicitamente com a mesma identidade/origem/API10. Falha de metadata
é SourceUnavailable, nunca ausência documental ou false presumido. Combina
somente has_archive_version booleana; v2 e os seus contratos foram preservados.

15testes novos de transporte sintético PASS, sem Paperless live/SQL/modelos ou
repetição E2E. Novo manifesto e301e11f2dfbb3a42b8379084805400d5a5770d62fcc7c7821689d9612fc2416;
[recibo e hashes novos](validation/pif-onboarding-v3-metadata.json). A alteração
continua só no candidato, sem deployment. A janela100eventos/audit:read requer
budget de piloto acordado ou transporte oficial de prova completa; não foi
relaxada, aumentada ou declarada certificada. Os gates P1/P2/P3 mantêm-se.

Parecer posterior PIF confirmou estaticamente o delta v3, preservação dos bundles
e hashes de código. Propôs piloto de uma fonte visível por projeto, namespace
fresco, attempt1, sem concorrência/retry e captura imediata:16eventos home ou10
personal no caminho estático, budget até20. Registado em
[PIF_PILOT_DECISION.md](docs/PIF_PILOT_DECISION.md). É desenho não executado;
janela live e piloto continuam NOT_RUN. Nenhum código/bundle/serviço foi alterado
nem se repetiram testes para registar este parecer. Próximo gate: autorização
P1 específica do owner, com checkpoint/risco/exceção sysworkspace delimitados.

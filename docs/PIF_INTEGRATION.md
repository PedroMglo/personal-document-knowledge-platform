# Integração PIF executada

Para o próximo onboarding, usar a [extensão P2 v2](PIF_ONBOARDING_V2.md), com
datasets completos/templates e adaptação efémera preparada apenas em código.
Não aplicar bindings de produção a partir do inventário parcial v1. A identidade
de verificação de auditoria é uma decisão separada do runner diário; não adicionar
scopes implicitamente. Runtime PIF corrigido e ativação continuam NOT_RUN.

**Gate atual:** os resultados0.5 abaixo são provas QA preservadas. COORD-007
recebida em2026-11-03 reporta uma correção de sandbox na candidata0.6.0/SDK0.3.4;
não promover0.4/0.5 para código/parser não confiável nem iniciar novo processamento
no sandbox antigo. Pins Knowledge não foram alterados automaticamente.
O owner PIF criou o controlo PostgreSQL autorizado, CONTROL_READY, mas ainda
não promoveu API/worker. A compatibilidade e o onboarding no deployment final
exigem revisão conjunta; ver [coordenação007](incidents/PIF-PRODUCTION-COORD-007.md).

Atualização: **PIF0.5.0/SDK0.3.3 validada em QA por fonte**, com duas fontes de
144vetores cada, IA localGPU, recuperação sem repetir IA, revogação/update isolados
e documento privado51/144/144. [Provas e hashes](PIF_0_5_VALIDATION.md).
Os parágrafos0.4 seguintes preservam a baseline, não o estado da release mais nova.

Para adotar source numa instalação autorizada: backup, migrações owner
home010/generic009, writer sem ownership de recibos/guard, datasets com
partitioning=source, processors1.1.0 e pipeline execution={profile:source,
units_per_claim:1}. Criar namespace/PIF_HOME novos; não converter silenciosamente
o namespace snapshot em source. Binding Knowledge continua versão1, com template
e referências revistos. O reconciler envia manifesto completo; PIF executa por
documento. Novos ambientes não recebem promoção automática a produção.


Baseline privado validado: core0.4.0, tag assinada v0.4.0, commit
61f26d15462c9cc2fb4e540e1fc14d4c5e7b1a4b. Wheel SHA256
85d58b05f7e5ce92cd108364d6133ef57bc13175ac757ba30d6cb6717ed697ae;
SDK oficial0.3.2 em vendor/pif-sdk, SHA256
fba55f56e30cc9486eac4a61194efa9bed7cb146ba39a9f3d8b21319e794a9d9.
Não instalar pacote homónimo não verificado. A prova0.3.2 é histórica.
O core pertence ao agente PIF; Knowledge não o modifica.

Runtime de QA atualizado depois para pré-release assinada0.4.1, commit
bb829aaabe83ff94593215f4dd3030941ff0811a, wheel SHA256
d558e29c8054010d8da130ee24b949396b55e21f4d702e759ab9a052191e04b3.
SDK0.3.2 inalterado; backup oficial anterior preservado. O percurso privado
51/144/144 foi medido em0.4.0. Em0.4.1 passou uma nova pipeline sintética nativa:
3chamadasLLM GPU,5factos/3chunks/3vetores1024,3recibos,página2 e idempotência.
Na mesma0.4.1 foram executadas as comparações reais Gemma4 e Qwen3-VL:16chamadas
GPU cada,39/35propostas e144chunks/vetores1024 por base independente.

Percurso real: ficha83 páginas → archive_pages → Qwen3 8B GPU → Typed Outputs →
9 destinos/recibos → SQL/pgvector → REST/MCP. Na0.4.0 passaram16chamadas LLM,
51propostas,144chunks e144vetores1024 em3batches de embeddings. Segundo domínio generic, sem schema
da casa: astronomia → 2 factos/chunk/vetor, revisão, revogação e reprocessamento.

## Processors e contratos

Knowledge fornece schemas, instruções, evidência, migrações, bindings e ativação.
PIF fornece conectores, registry, isolamento, providers, worker e router. Plugins
do SDK não têm rede, filesystem, SQL ou segredos.

- home_ai: PreparePages, AIExtractor e EmbeddingProjection1.0.2 foram publicados,
  aprovados, deployed e executados. 1.0.3 foi construída/verificada, com contrato
  de snapshot vazio; ainda não é apresentada como publicada.
- document_ai: Prepare, Extract e Embeddings1.0.0 foram publicados, aprovados,
  deployed e executados. Factos subject/predicate/value com evidência, sem casa.
  1.0.2 acrescenta validação física multipágina e foi publicada/executada no novo
  domínio sintético. 1.0.1 falhou fechado em whitespace da quote e foi substituída
  por nova versão imutável; não se reescreveu uma release aprovada.

ProcessorContext.structured_outputs inclui índice, source_id/source_revision,
input_sha256, JSON, modelo/revisão/métricas. O plugin preserva a linhagem PIF;
document_source_id é identidade canónica separada. EmbeddingBatch tem record_indexes.
LLM não escolhe origem, página física, DSN, base, schema ou tabela.

Cada dataset/target tem record_types e record_schemas explícitos, mappings e
identidades aprovados. A conta writer só escreve destinos e recibos; não ativa
sources, revê factos, altera inventário ou executa DDL.

Home: home.room/material/equipment/energy/maintenance/relation.v1 nas partições
core.documented_*; home.proposal.v1 em ingestion.ai_pending_entities. Generic:
document.fact.v1 em ingestion.proposals. Chunks e embeddings vão separadamente
para documents.chunks e search.chunk_embeddings. As migrações são a autoridade
dos nomes. public.pif_receipts permite verificar a geração de todos os destinos.

## Operação

KNOWLEDGE_PIF_BINDINGS_FILE aponta para JSON v1 privado, domains[domain_id] com
endpoint, token_env, paperless_token_env, project, pipeline_template,
processor_release e model_revision. Template pif/pipeline/v2 é um plano revisto
com conexões/targets aprovados na PIF; não um endpoint fictício.
O reconciler preenche source_refs, cria revisão imutável e chama plan/register/
submit/status pelo SDK. O worker PIF é operado separadamente.
Conexões0.4 usam api_version=pif/connection/v1 e kind=connection; novas referências
imutáveis e tokens foram criados para a migração, preservando os anteriores.
Usar referências compatíveis com o schema de pipeline (letras/dígitos/_/-);
a divergência de validação de pontos foi comunicada ao proprietário.

```sh
knowledge sync --mode pif --watch 60
```

Cada domínio ativo requer binding. A conta de fonte pode ser própria do domínio
restrito. Snapshot é completo; fonte/modelo/política/nonce alterados criam novo run.
Retry e cancelamento pertencem à PIF. Não ativar resultados por SQL manual.
Publicação segue build/publish/approve/deploy da CLI efetivamente instalada;
consultar --help. scripts/e2e_* são ensaios, não instaladores para bases pessoais.

## Limitações históricas0.4 e migração

- O batching0.4.0 corrigiu144×1024 e passou no documento real. Continua um limite
  agregado200000valores/4MiB, snapshot completo e selectors={all:true}. Duas fontes
  de144chunks excederiam o agregado. O ensaio288×1024 falhou fechado antes da IA.
  É necessário suporte oficial a partições/janelas, fences/recibos e manifesto
  completo; snapshots parciais no mesmo namespace apagariam outras fontes.
  Incidente PIF-BOUNDED-SOURCE-004 reconhecido; gate para crescimento diário.
- Não usar restore PIF0.3.2. O restore oficial0.4.0 passou:7tabelas iguais,
  processor restaurado executado, identidades excluídas/reemissão necessária e
  manifesto com caminho absoluto recusado. O checkpoint conjunto mais recente de nove bases
  restaurou o controlo0.4.1 e verificou os cinco run IDs ativos no SQL.
- archive_pages exige PDF arquivado. single-page-ai-v1 verifica uma página e usa
  OCR text explicitamente. original_pages existe na0.4.1 e passou com Paperless
  real/PDF nativo de duas páginas sem archive. Seleção é explícita por conexão;
  exige MIME/checksum/tamanho do original e texto extraível. Não faz OCR nem
  fallback entre variantes. Essa correção não fecha a capacidade agregada nem
  permite misturar formatos incompatíveis no mesmo snapshot por magia.

Incidentes e comunicações entregues: incidents/PIF-LOCAL-LLM-001.md e
incidents/PIF-ERROR-CODES-002.md. Fix só é integrado após commit/wheel/hash e reteste.

## Recuperação de worker e evolução coordenada

Teste sintético real em0.4.1, controlo PostgreSQL e dois targets PostgreSQL numa
base nova do cluster existente: SIGKILL após primeiro commit/antes do ledger,
lease expirado sem alterar timestamps, CLI worker recuperou attempt2. Contagens
0/0/0→2/0/1→2/2/2 (dois targets/recibos), sem duplicação e resubmit idempotente.
Hook oficial Worker.after_target; nenhum core editado. Evidência:
worker-recovery/result.json. Não usa IA, não prova atomicidade distribuída ou
preservação de resultados de IA não determinísticos entre targets.

A coordenação anterior manteve0.4.1 enquanto0.5 estava em desenvolvimento.
A release imutável0.5 foi entretanto verificada e os retestes passaram, conforme
o relatório ligado acima. A baseline0.4.1 foi preservada. Não usar commits parciais
ou snapshot parcial no mesmo namespace.

Visão: provider/SDK0.4.1 recebe texto, não imagens. O ensaio VLM direto local de
avaliação em página real não foi contado como pipeline visual PIF. Um contrato
visual mediado é requisito separado antes de integrar imagens em processors;
Knowledge fornece schemas/instruções, sem duplicar providers/worker/router.

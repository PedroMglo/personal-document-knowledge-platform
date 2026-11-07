# PIF-BOUNDED-SOURCE-004 — capacidade por fonte/janela

Componente: PIF0.4.0, commit61f26d15462c9cc2fb4e540e1fc14d4c5e7b1a4b.
Estado atual: **resolvido e retestado no QA por documento em PIF0.5.0**.
O texto seguinte preserva a reprodução inicial0.4; ver PIF_0_5_VALIDATION.md para
release, execuções reais, recuperação e limites restantes.
Comunicação efetivamente entregue à sessão responsável em01-11-2026.
Não foram enviados texto, PDFs, credenciais ou modelos privados.

O batching de provider corrigiu o cenário real144×1024:16chamadas LLM,
3batches de embeddings e51propostas/144vetores SQL passaram nesta release.
Mas o resultado agregado continua limitado a200000valores/4MiB. O engine só
aceita reprocessing=snapshot e source_selectors={all:true}. Namespace de target
é project:pipeline:target. O reconciler usa um snapshot completo por domínio.

Reprodução sintética pela função oficial dispatch_embedding:288textos públicos
com dimensão1024 devolvem Denied(embedding_batch_limit) antes de inferência.
Dois documentos com144chunks cada ultrapassariam o limite, apesar do batching.
Não é suficiente para uma base pessoal crescente com vários documentos extensos.

Esperado: percurso limitado por fonte/janela, com seleção de IDs/páginas,
partições e receipts/fences coerentes; manifesto completo de scan para revogação
e reconciliação, sem apagar outras fontes ao substituir uma partição. Manter
limites de memória/resultado e idempotência. Não duplicar o motor PIF no consumidor.

O proprietário confirmou que essa capacidade não existe atualmente e é gate
diário M3/M6. O incremento0.4.1 em preparação cobre original_pages e refs,
sem afirmar que resolve o volume multi-documento. A Knowledge mantém ativação
fail-closed e snapshots completos; não aplica snapshots parciais nem aumenta
limites para aparentar aprovação.

Regressões necessárias: duas fontes maiores que o antigo agregado, substituição
de uma sem apagar a outra, revogação durante execução, partição velha recusada,
crash/retry sem duplicação, API/MCP sem dados obsoletos e limites conservados.

Reteste consumidor: dois documentos Paperless reais/sintéticos de144páginas cada,
288vetores1024locais,2callsLLMGPU,crash/recovery sem repetir IA; revogação e nova
versão de A preservaram B. Documento privado também passou em perfil source.
Sem aumento dos caps e sem editar corePIF. Produção/dlt/TTL/offsite mantêm gates
próprios; a resolução deste incidente não é aprovação integral da plataforma.

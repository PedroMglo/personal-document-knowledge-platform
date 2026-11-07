# KNOWLEDGE-DISPATCH-003 — repetição de um snapshot antigo

Componente responsável: Knowledge reconciler, não core PIF. Detetado pelo teste
real de versões de um ficheiro sintético. Nenhum documento privado alterado.
Commit indisponível: esta workspace não tem metadados Git utilizáveis.

Reprodução: domínio com conjunto A; acrescentar fonte B, processar A+B; retirar
B e reconciliar A novamente. A chave derivava só do snapshot. O reconciler
selecionava a antiga execução de A, já anterior à execução A+B pedida pelas mesmas
fontes. bind_delivery recusava corretamente com Stale or ambiguous PIF dispatch.
Esperado: nova geração A, mais recente; repetir essa geração deve ser idempotente.

Impacto observado: consulta fechada/pending; sem bypass do fence de versões.
Um ensaio interrompido deixou derivados obsoletos inacessíveis até a nova entrega
completa. A proteção de ativação não foi relaxada para fazer o teste passar.

Correção: migração aditiva control004 separa snapshot_fingerprint de
idempotency_key. Só a geração mais recente pode ser reutilizada. Um snapshot que
volta após outro recebe chave derivada do fingerprint e da geração anterior.
Crash antes de persistir mantém a mesma chave na repetição, permitindo o ACK PIF
idempotente. Preparação/ativação monotónica continuam obrigatórias.

Regressão automatizada cobre A→A, A→B→A e crash/repetição. Teste real
scripts/e2e_generic_version.py cria apenas uma fixture sintética, substitui o
ficheiro pela API Paperless, executa PIF/LLM/embeddings e verifica SQL/pesquisa.
Resultado final e IDs de ensaio ficam privados em local/e2e_real/generic_version.json
e version_recovery.private.json. Não atribuir PASS antes de esse artefacto existir.

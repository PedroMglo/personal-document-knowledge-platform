# KNOWLEDGE-DEFERRED-009 — preparação apagava a projeção antes do deferimento

Componente responsável: Knowledge Platform, `pif_delivery.prepare_source`.
Não é um defeito atribuído ao núcleo PIF. Commits continuam suspensos.

## Reprodução e impacto

Quatro PDFs sintéticos, clone Paperless real em18090 e uma base QA nova no
PostgreSQL existente55439. PIF core0.5.0/SDK0.3.3 fixados, processors
Knowledge1.1.0 e modelos locais Qwen8B/embedding1024 na GPU.

Após a primeira indexação real de D1/D2, o OCR de D1 foi esvaziado pela API do
clone. A preparação Knowledge, antes de chamar a PIF, mudou as contagens de D1
de1chunk/6propostas/1vetor para0chunks/6propostas/0vetores. Esta eliminação
impedia a conservação da projeção que `source_deferred` garante no núcleo.
Nenhum documento pessoal ou ficheiro original foi alterado.

## Correção

A preparação elimina apenas chunks legados sem proprietário PIF. A substituição
e retração das partições PIF pertencem ao seu Data Router. Fonte e rota ficam
`pending`; os dados anteriores e os resultados parciais não entram na pesquisa.
A ativação continua a exigir `succeeded`, recibos atuais, auditoria GPU/IA,
evidência SQL e fonte/autorização atuais. Um namespace PIF diferente exige
migração explícita; não se adotam chunks de outro projeto/pipeline. Embeddings
também têm de pertencer ao namespace autorizado.

## Validação

O primeiro reteste integrado PIF/SQL passou:

- D1 com OCR vazio conserva os valores dos chunks, propostas e vetores.
- D3 novo e vazio não projeta. D2/D4 prontos são entregues.
- Run parcial não é ativado. Não se apresenta parcial como rollback global.
- OCR recuperado origina novo scan/chave, quatro fontes ativas e quatro
  vetores1024. Repetição não altera os valores das tabelas verificadas.
- Revogação com OCR vazio retrai D1; as restantes fontes continuam disponíveis.

Clientes REST e MCP stdio reais passaram nas quatro fases. No parcial, ambos
devolveram zero resultados/factos apesar de existirem três chunks/vetores no SQL.
Após recuperação, ambos recuperaram quatro fontes/13propostas; após revogação,
três fontes/15propostas e D1 recusado. Contagens de propostas variam entre novas
inferências; não são uma medida de precisão nem confirmação humana. Repetir a
mesma geração não voltou a escrever nem duplicou os valores verificados.
O cliente stdio interpreta todos os blocos de uma lista, incluindo zero blocos
para lista vazia. Descobriu nove ferramentas, exigiu autenticação REST e recusou
o domínio não autorizado. Os servidores temporários foram terminados no finally.

A última bateria fez11chamadas LLM GPU e11saídas JSON validadas nos quatro runs.
O SDK oficial `wait` devolveu `partially_succeeded`; a consulta CLI terminou com
exit0 e o mesmo estado. O consumidor recusou ativação. Resultados por fase em
`local/e2e_real/source050-deferred-20261103/`, incluindo `status-semantics.json`.

O teste regista falhas iniciais do próprio ambiente QA: URL base corrigida e
dependência pglast8.7 reposta a partir da cache. Não foram alterados ficheiros
internos PIF. A política conservadora suspende a publicação de todo o manifesto
desse domínio enquanto houver fontes diferidas; outros domínios são processados
independentemente. Esta limitação de disponibilidade é explícita.

Driver reproduzível: `scripts/e2e_source050_deferred.py`. Artefactos privados
incluem status/auditoria por fase, contagens SQL, hashes, repro e resultados dos
clientes; ficam fora do pacote de fontes e do Git.

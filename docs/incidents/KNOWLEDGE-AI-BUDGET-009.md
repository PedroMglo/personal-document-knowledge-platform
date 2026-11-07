# KNOWLEDGE-AI-BUDGET-009 — orçamento de extração de documento longo

O ensaio final DOC-003/83páginas produziu144janelas no prepare baseline1.1.0.
A configuração enviava todas para o modelo8B, num lote com limite1800s.
O tempo excedeu esse orçamento. O SDK terminou com `wait_timeout`; o status real
mostrou `attempt=3` e `llm_batch_timeout`. Não é um PASS de extração/persistência.

As primeiras observações confirmavam attempt1. Essa afirmação deixou de ser
válida durante a espera: o engine iniciou retries automáticos. A monitorização
do processo cliente e das chamadas GPU não identificou a mudança de tentativa
a tempo. A prova deve acompanhar também state/attempt/error do run, com paragem
do ensaio se houver repetição inesperada.

Cancelamento pedido pelo SDK oficial e confirmado como `cancelled/attempt3`.
Não se parou o worker, o runtime ou workloads alheios. As chamadas foram locais,
na GPU, sem fallback; os originais e as ACL de produção ficaram preservados.
O gate de ativação não aprovou este run. O backup diário anterior conserva PASS.

A configuração Knowledge ultrapassava o orçamento; isto não demonstra uma falha
do motor PIF. O owner PIF confirmou cancelamento, ausência de mediadores e os
limites efetivos. A proposta inicial de seleção de páginas foi substituída pela
decisão explícita posterior do proprietário: analisar as83páginas integrais com
orçamento inicial3h e política configurável por tarefa/etapa, fila separada,
chamada individual, heartbeat/progresso e retoma sem repetir IA já validada.
O contrato atual limita timeout_seconds a3600;10800 requer evolução oficial PIF.
Pedido de implementação entregue à sessão responsável; não se alterou o core
pelo consumidor, nem se submeteu outro lote com uma configuração inválida.

O monitor QA já distingue a espera do cliente (4h com margem) do orçamento do
job e cancela retries inesperados deste ensaio. O reconciler diário já trabalha
por submit/poll. A retoma/cache precisa de atestação oficial para preservar a
prova de modelo/GPU/inputs e separar chamadas novas de resultados reutilizados.

Estado: **FAIL do ensaio integral; correção em preparação**. Resultados históricos
e pilotos sintéticos não são anulados nem promovidos a prova desta execução.

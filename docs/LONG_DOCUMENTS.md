# Documentos longos: prazos, manutenção e próximo ensaio

O proprietário pediu análise integral das83páginas, sem selecionar apenas algumas
para caber num prazo curto. O run anterior foi cancelado depois de exceder o lote
de1800s; não deve ser repetido com a mesma chave ou nos destinos do piloto aceite.

## Limites separados

| Fronteira | Orçamento revisto | Responsável |
| --- | --- | --- |
| Pedido individual ao LLM local | 1800s | PIF e relay Knowledge |
| Lote de extração integral | 10800s | Nova conexão LLM PIF, imutável |
| Tentativas automáticas desse lote | 1 | Template PIF source/units1/max_attempts1 |
| Observação do run pelo cliente | 21600s | Consumer, mesmo run_id/chave |
| Drenagem PIF antes de backup | 14400s | Hook oficial PIF |
| Callback de captura já aprovado | 3600s | knowledge.daily@1, bytes preservados |
| Espera exterior do coordenador | 21600s | Knowledge |
| Arranque do serviço de backup | 25200s | Unidade systemd revista em sysworkspace |

O prazo máximo não garante duração nem qualidade. Não aumenta contexto, páginas,
registos ou memória. GPU, modelos/digests, validação JSON e evidência continuam
obrigatórios. Falha local não permite CPU/cloud ou entrega parcial pesquisável.

Uma espera do cliente expirada preserva o run para observação; não submete outra
chave. O hook PIF fecha admissão e pode parar a API durante a drenagem: o cliente
não deve interpretar essa indisponibilidade temporária como autorização de retry.
A lease/lock e a retoma pertencem à PIF. Knowledge não implementa outra fila.

O serviço de backup passa a TimeoutStopSec=infinity para não matar à força o
grupo em recuperação. Uma paragem que não termine exige diagnóstico do journal;
não resolver com kill de SQL/worker ou apagando locks. A unidade foi aplicada por
um único alvo do gestor sysworkspace e daemon-reload, sem reiniciar serviços.
O registo assinado do anfitrião é um gate de fecho separado; a aplicação não o
substitui.

## Estado efetivo

PIF produção permanece no core0.6.0 aceito anteriormente. A preparação do owner
em docs/LLM_BUDGET_3H.md distingue o dev0.6.1 e a candidata0.6.2; não se certifica
promoção ou processamento integral por ler esses ficheiros. O SDK final permanece
o0.3.4 já fixado. Os helpers de manutenção novos foram conferidos por hash e o
plano consumidor revisto, sem iniciar uma captura nova ou modificar o callback.

`scripts.prepare_pif_long_qa` preparou uma base HOME descartável nova no clusterQA
existente55439. O bundle privado entregue ao owner contém só quatro conexões,
template e dois valores de worker; nenhuma credencial owner/control é entregue.
Mantém a mesma única fonte autorizada de83páginas no clone Paperless18090,
sem novo upload, OCR, partilha ou alteração dos originais.

ProjetoQA `knowledge.qa009.home.bf817029`, pipeline `document-index-v1`, nove
destinos e contratos/processorHOME1.1.0 preservados. O inventário/registo no dev,
caller, perfis e hashes do runtime corrigido dependem do handoff PIF. A entrega
pela queue foi aceite; isso não é ACK de leitura nem job executado.

Próxima execução: uma submissão integral dirigida depois desse handoff, com
tentativa única, auditoria oficial completa e verificação SQL. Sem promover QA,
sem inferência repetida para medir o backup e sem repetir P2. Até existir prova
real, o resultado do PDF longo continua FAIL histórico/novo perfil NOT_RUN.

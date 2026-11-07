# PIF — decisão de promoção P1 e desenho do piloto P2

Estado: **proposta para decisão do proprietário; não autorizada nem executada**.
Regista o parecer PIF007 sobre o delta v3 e o budget do piloto, sem mudar código,
bundles, pins, credenciais, serviços, SQL ou rede. Não foram repetidos testes.

## Preparação conferida pela PIF

O parecer confirma por leitura a obtenção explícita de metadata com identidade,
origem e API10 comuns, flag booleana estrita e SourceUnavailable nas falhas.
V1/v2/v3 e os recibos anteriores permanecem intactos. Contratos completos e
transporte de metadata estão preparados; execução real corrigida permanece NOT_RUN.

## P2: orçamento proposto, ainda por medir e autorizar

| Condição | Limite do desenho proposto |
|---|---|
| Fontes Paperless | Exatamente uma visível no total ao token, sintética e explicitamente autorizada; não basta filtrar depois por eligible |
| Namespace | Projeto/pipeline QA novo atribuído, sem fontes ou partições anteriores |
| Execução | source, units_per_claim=1, snapshot, três processors baseline, sem staging; páginas/chunks completos dentro dos caps |
| Concorrência | Um worker central, uma run por projeto, attempt=1; zero outros produtores de eventos no projeto durante submissão/recolha |
| Estabilidade | Metadata/ACL estáveis; preflights/configuração/deploy/identidades concluídos antes da submissão |
| Operações excluídas deste piloto | Retry, cancel, crash/fault injection, POST duplicado, segunda run ou alteração administrativa durante a recolha |
| Runner | catalog:read/runs:read/runs:write nas quatro refs aprovadas |
| Verificador | Identidade separada runs:read/audit:read, sujeita à aprovação do acesso ao projeto |
| Auditoria | Captura imediata após succeeded, antes de outro job; limite HTTP100 mantido |

Contagem estática reportada pela PIF: home16eventos, personal10: run_submitted1,
processor_completed3, inference_completed/embedding_completed2,
source_target_confirmed9/3 e source_scan_completed1. Métricas são agregadas;
o desenho reserva **até20eventos da run e zero eventos concorrentes**. Não é uma
medição live nem garantia para coleções, retries ou unidades adicionais.

Aceitação futura exige succeeded/attempt1, prova completa da mesma run/projeto,
três processors, modelos/digests/GPU reais, todos os targets da única source_id,
nenhum recibo revogado e verificação SQL/ACL no namespace autorizado. Exceder20,
ter outra fonte/partição anterior, concorrência, retry ou faltar prova invalida
esse budget: manter pending, sem nova chave/manifesto truncado/rollback para
aparentar sucesso. Efeitos confirmados exigem reconciliação aprovada.

O gate só fecha operacionalmente após esse piloto no deployment autorizado.
Para crescer, falta transporte oficial por run com completude/paginação/snapshot;
não existe endpoint implícito nem foi criado um coletor paralelo Knowledge.

## Próxima decisão concreta: apenas P1

O procedimento do owner PIF está em
`/home/pmglo/_projects/personal-ingestion-framework-v0.2/docs/PRODUCTION_CUTOVER.md`;
risco e artefactos em `SECURITY_REVIEW_0_6.md` e `PRODUCTION_CANDIDATE.md` do mesmo
repositório. Esses documentos foram lidos nesta preparação. A aplicação pertence
ao agente PIF e segue a regra sysworkspace do proprietário.

Âmbito delimitado a propor:

1. Preflight da janela, igualdade dos artefactos e drenagem/checkpoint revistos,
   interrompendo se houver drift, jobs/leases/SQL ativos ou mudança concorrente.
   Backup oficial cifrado e cópia externa verificados antes da troca. O SanDisk
   já escolhido é o destino a coordenar; a chave Knowledge não será entregue à PIF.
   O checkpoint oficial deve ser entregue pelo seu owner por referência privada;
   não ler recursivamente estado/segredos PIF para produzir uma cópia improvisada.
2. Substituir apenas pif-api.service e pif-worker.service por Podman rootless,
   imagem local imutável
   `sha256:1472a7f03162c2b8cbd0ee47792b6ec8a90003a9ff5399c8731db3e2b05d69c7`,
   core0.6.0/SDK0.3.4. Usar ingestion_control e runtime mTLS já preparados, sem
   novo DDL/roles/migrações/importação da demo.
3. Preservar pif-tailnet.service, svc:pif/HTTPS443, backend127.0.0.1:8765, rede,
   Proton, firewall, SELinux global, serviços Knowledge e workloads de IA. Só
   diretórios privados novos PIF recebem os mounts/labels revistos pelo owner.
4. Fazer somente a aceitação sintética PIF própria prevista no cutover, com
   identidade curta nova e revogada no fim; sem documentos/modelos Knowledge.
   Essa aceitação do serviço usa um projeto separado do futuro piloto P2 e não
   consome a sua janela de auditoria. Não repetir as baterias E2E existentes.
5. Permitir **um único commit focado de integração em sysworkspace**, com hooks
   e assinatura YubiKey ativos, sem incluir alterações concorrentes. PIF/Knowledge
   commits, tags, push e releases permanecem suspensos. Não contornar uma falha
   de assinatura nem declarar concluído o registo enquanto faltar esse commit.
6. Em caso de falha, fechar admissão/parar só as duas units e preservar estado,
   bases e recibos. Não reativar automaticamente o worker0.4 vulnerável, fazer
   downgrade SQL ou alterar rede como rollback.

O scan revisto da candidata reporta zero CRITICAL/Python e **nove CVEs HIGH Debian
sem FixedVersion**,45ocorrências. Mitigações/aplicabilidade estão no advisory;
não é scan limpo nem waiver global. A decisão P1 deve considerar esse risco
residual e os preflights do owner; mudança dos bytes invalida esta proposta.

P1 não autoriza instalar o candidato Knowledge, registar os seus processors/
conexões, emitir identidades consumidoras, executar P2 ou ativar fontes pessoais/
recorrência P3. Caller/runtime/secrets/rotação/namespace/backup final continuam
decisões próprias. Não é declaração de produção integral pronta.

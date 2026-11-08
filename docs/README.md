# Documentação

Começa pelo [README principal](../README.md). Para usar o arquivo, lê primeiro o
[guia do Paperless](PAPERLESS_GUIDE.md); não precisas de conhecer SQL, PIF ou Docker.

## Utilização

| Objetivo | Guia |
|---|---|
| Importar, perceber tags/tipos/campos e gerir permissões | [Paperless](PAPERLESS_GUIDE.md) |
| Pesquisar, rever propostas e ligar agentes | [Rotinas diárias](DAILY_USE.md) |
| Entender a automação e adicionar origens Drive | [Automação e fontes](AUTOMATION_AND_SOURCES.md) |
| Saber os formatos e limites reais | [Formatos](FORMATS.md) |
| Entender o sistema completo | [Arquitetura](ARCHITECTURE.md), [diagrama com zoom](architecture/index.html) |

## Administração e desenvolvimento

| Objetivo | Referência |
|---|---|
| Encontrar cada módulo e a sua responsabilidade | [Mapa do repositório](REPOSITORY_MAP.md) |
| Criar outro domínio/base de conhecimento | [Domínios](DOMAINS.md) |
| Instalar e promover para produção | [Produção](PRODUCTION.md), [fecho e aplicação](PRODUCTION_CUTOVER.md) |
| CI, tags assinadas, releases e promoção dev → produção | [CI/CD](CI_CD.md) |
| Ver a execução autorizada e os resultados atuais | [Produção2026-11-04](PRODUCTION_EXECUTION_20261104.md) |
| Diagnosticar, sincronizar e administrar | [Operações](OPERATIONS.md) |
| Distinguir produção dos clones e provas QA | [Ambientes de validação](QA_ENVIRONMENTS.md) |
| Compreender a política de tags | [Taxonomia](PAPERLESS_TAXONOMY.md) |
| Integrar processors e contratos PIF | [Integração PIF](PIF_INTEGRATION.md), [extração local](LOCAL_AI_EXTRACTION_CONTRACT.md) |
| Rever o onboarding na PIF central | [Handoff de produção](PIF_PRODUCTION_HANDOFF.md) |
| Rever contratos completos e adaptação do consumidor | [Extensão P2 v2](PIF_ONBOARDING_V2.md) |
| Rever o transporte de metadata Paperless | [Delta P2 v3](PIF_ONBOARDING_V3.md) |
| Decidir a promoção PIF e o piloto limitado | [Decisão P1/P2](PIF_PILOT_DECISION.md) |
| Consultar o contrato REST | [OpenAPI v1](../contracts/knowledge-api-v1.openapi.json) |
| Escolher e avaliar modelos locais | [Modelos](MODEL_ASSESSMENT.md) |
| Backup e recuperação | [Backup/restauro](BACKUP_RESTORE.md) |
| Guardar as chaves no KeePassXC | [Chaves de recuperação](RECOVERY_KEYS.md) |
| Preparar HTTPS só na tailnet | [Tailscale](TAILSCALE.md) |
| Rever autenticação e fronteiras | [Segurança](SECURITY.md) |

## Evidência e contexto

O [relatório E2E](../E2E_VALIDATION_REPORT.md) contém os resultados e limitações.
Os [recibos sanitizados](../validation/README.md) acompanham o pacote de fontes
sem respostas, documentos ou credenciais.
A [validação PIF 0.5](PIF_0_5_VALIDATION.md) descreve os ensaios por fonte mais
recentes. [VALIDATION.md](VALIDATION.md) documenta a bateria inicial;
[incidentes](incidents/) conserva diagnósticos e coordenação com o proprietário PIF.
A [verificação destes guias](DOCUMENTATION_VALIDATION.md) regista o cliente diário.

A [missão integral](CODEX_FULL_IMPLEMENTATION_PROMPT.md), o [desenho multi-domínio](MULTI_DOMAIN_ARCHITECTURE.md),
a [auditoria M0](M0_AUDIT.md) e as [fases](IMPLEMENTATION_PHASES.md) preservam a
especificação/contexto. São distintos das provas de que uma funcionalidade correu.
O [handoff](AGENT_HANDOFF.md) apoia a continuação por outro mantenedor.

`history/` conserva versões anteriores à organização atual. Contém referências
relativas e propostas históricas que não são instruções operacionais correntes.
`architecture/` guarda apenas o diagrama público e o visualizador local.
Dados, OCR, tokens, resultados de inferência e inventários privados ficam em
`local/`, fora da documentação pública e do pacote de fontes.

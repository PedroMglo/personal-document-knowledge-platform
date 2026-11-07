# Auditoria M0 — 30-10-2026

A especificação integral é a autoridade; os documentos v1.2 ficam como histórico.
Foram lidos os ficheiros do starter, incluindo configuração oculta.

## Observado, sem alterar o anfitrião

- PostgreSQL existente: container `pmglo-postgresql`, imagem pgvector 0.8.2/PG18,
  publicado em loopback 5432. Não se leram credenciais nem tabelas pessoais.
- Porta 8000 ocupada por automation-stack: usar 18080 e 18081 no projeto.
- Sysworkspace limpo na branch delivery/security-center-20261026-reviewed;
  consultados contexto, AGENTS, AUTOMATION-SERVICES e domínio containers.
  PostgreSQL/workloads pertencem aos gestores externos, não a sysworkspace.
- PIF em ../personal-ingestion-framework-v0.2: contratos offline v1/v2;
  API, registry executável e workers ainda não disponíveis. Sem endpoint presumido.
- Pasta inicial sem Git; `git init -b main` falhou: `.git/hooks: Read-only file system`.
  O ambiente protege `.git`. Não desligar hooks ou assinatura para contornar.
- Docker permite containers descartáveis. Nenhuma intervenção em rede/VPN/serviços existentes.

## Correções necessárias

| Starter | Decisão |
|---|---|
| Paperless latest e Valkey major flutuante | fixar versões verificadas e registar digests do laboratório |
| Porta 8000 e sem healthchecks | portas próprias em loopback, healthchecks |
| Dois DBs e fila/registry acoplados à casa | knowledge_control separado; referências externas sem FK inter-DB |
| Motor genérico de ingestão previsto | retirar essa responsabilidade; contrato PIF e indexador documental limitado |
| Migração sem tracking/checksum/privilégios | conservar 001; acrescentar migrações transacionais verificadas e grants |
| Room slug permite pg_ e idempotência cruza propriedades | reservar schemas de sistema e validar property_id |
| Sensibilidade ativa por defeito e ausência de ACL real | deny por defeito, aprovação explícita e verificação live no Paperless |
| Sem API/MCP/testes | implementar e ensaiar com serviços descartáveis |

## Responsabilidades

Paperless: originais/OCR/classificação/permissões/versões. Plataforma: routing,
catálogo, modelos, propostas, pesquisa, proveniência, REST/MCP. PIF: execução ETL
genérica e processors. Sysworkspace: anfitrião. IAM global fica adiado.

## ADR 001 — catálogo separado

knowledge_control é uma terceira base lógica na instância existente em produção.
Conserva configuração, estado e histórico, sem texto documental. A operação exige
mais um backup e coordenação eventual entre DBs; em troca, o núcleo deixa de
depender do modelo da casa. A visibilidade exige autorização live e versão igual;
uma falha parcial não permite servir conteúdo antigo.

Paperless 3.4.0 verificado na release oficial de 29-10-2026:
https://github.com/paperless-ngx/paperless-ngx/releases/tag/v3.4.0.
API pública versionada: https://docs.paperless-ngx.com/api/.
SDK MCP 1.x fixado para a implementação; migração v2 deve ser explícita.

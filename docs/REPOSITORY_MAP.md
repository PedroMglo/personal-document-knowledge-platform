# Mapa do repositório

O README é a entrada de utilização. A documentação está organizada por tarefa em
[docs/README.md](README.md), mantendo os contratos, módulos e ensaios separados.
Nenhum diretório de documentos pessoais foi movido para organizar o projeto.

## Diretórios

| Caminho | Responsabilidade |
|---|---|
| `src/knowledge/` | Aplicação, API/MCP, políticas, consulta, integração e utilitários |
| `web/` | Portal de pesquisa e gestão de conhecimento; não replica o arquivo Paperless |
| `config/` | Exemplos públicos de registry, identidades e perfis do cliente; sem segredos |
| `contracts/` | JSON Schemas e OpenAPI versionados; limites entre componentes |
| `db/control/` | Migrações do catálogo e coordenação global |
| `db/migrations/` | Migrações do adaptador da casa, incluindo dados canónicos e views |
| `db/generic/` | Migrações do domínio genérico independente da casa |
| `processors/home_ai/` | Pacote PIF de extração especializada da casa e contratos tipados |
| `processors/document_ai/` | Pacote PIF de factos documentais genéricos |
| `vendor/pif-sdk/` | Wheel oficial fixado do SDK; não é uma cópia do motor PIF |
| `deploy/` | Containerfiles, Compose e lock de runtime, sem configuração ativa pessoal |
| `scripts/` | Preparação, diagnóstico, backups, geração de artefactos e ensaios |
| `tests/` | Testes unitários e integração marcada, com fixtures sintéticas |
| `docs/architecture/` | SVG/PNG, modelo JSON, grafo técnico DOT e visualizador sem CDN |
| `docs/history/` | Desenhos/readmes anteriores, preservados como histórico |
| `docs/incidents/` | Incidentes sanitizados e resultados de coordenação |
| `local/` | Estado/configuração privada, credenciais, OCR, resultados e caches; fora do Git/pacote |
| `dist/` | Pacotes QA gerados com manifesto; não são backups operacionais |
| `validation/` | Recibos sanitizados, sem conteúdo documental ou segredos |

## Módulos principais

| Ficheiro(s) em `src/knowledge/` | Responsabilidade |
|---|---|
| `operator.py` | Cliente de uso diário por perfis, REST e wrapper MCP; sem acesso SQL ou ingestão |
| `cli.py` | CLI administrativa: validar, migrar, sincronizar e servir |
| `config.py`, `adapters.py` | Registry validado, revisões, capacidades e adaptadores extensíveis |
| `paperless.py`, `paperless_admin.py` | Cliente Paperless e preparação explícita da taxonomia/workflow |
| `sync.py`, `pif_sync.py` | Políticas/reconciliação e dispatch pelo SDK PIF, sem novo executor |
| `pif_delivery.py`, `domain_delivery.py` | Verificação de entregas, recibos SQL, fonte/revisão e ativação |
| `indexing.py`, `embeddings.py` | Percurso local legado explícito e providers; não substituem perfis AI |
| `ai_contract.py`, `ai_grounding.py` | Schema de extração e validação de evidência/proveniência |
| `local_ai.py`, `ollama_gpu.py` | Providers locais, checks de modelo/digest/GPU e falha fechada |
| `query.py`, `answers.py` | ACL live, pesquisa FTS/vetorial/híbrida e RAG com evidência |
| `home.py`, `generic_facts.py`, `documentary_review.py` | Modelos específicos e revisão humana |
| `api.py`, `auth.py` | REST v1 e autenticação/domínios/escopos |
| `mcp_server.py` | Ferramentas de consulta sobre a mesma API autenticada |
| `db.py`, `runtime_secrets.py`, `backup.py`, `diagnostics.py` | Migrações, segredos por serviço, recuperação e diagnóstico |

## Pontos de entrada

```sh
make help
.venv/bin/python -m knowledge.operator --help
.venv/bin/knowledge --help
make test
make lint
make docs-check
```

`make` apresenta ajuda. `make setup` prepara só dependências do projeto pelo lockfile.
`make sync` é administrativo e exige configuração/autorizações, não é um botão
universal de importação. `lab-*` e `scripts/e2e_*` destinam-se a ensaios; não usar
como inicialização de um arquivo que já contém documentos pessoais.

## Fronteiras de manutenção

A PIF externa é dona do executor, registry, routing e controlo de runs. Este repo
fornece processors pelos SDKs oficiais e configuração de integração. Falhas do
núcleo PIF são coordenadas com o seu proprietário, não corrigidas internamente
por scripts alternativos aqui.

Dependências, venv e containers do projeto pertencem a este repo. Alterações
persistentes no Fedora, serviços globais, VPN, firewall ou Tailscale pertencem ao
processo `sysworkspace`, mediante o âmbito autorizado. Os dados pessoais e segredos
não entram em commits. A ausência atual de metadados Git é um gate de entrega,
não autorização para substituir o histórico por um novo repositório.

## Implantação inicial e ensaios de recuperação

- `scripts/prepare_production_plan.py` e `provision_plan.py`: planos offline,
  registry e SQL revistos; não se ligam ao servidor.
- `production_databases.py`, `prepare_production_tls.py` e
  `production_paperless.py`: aplicação delimitada autorizada, mTLS e cutover com
  journal/rollback. Bootstrap desta estação, sem DROP/limpeza de bases existentes.
- `prepare_production_apps.py`, `apply_production_apps.py` e
  `check_production_security.py`: credenciais por serviço, API/MCP e verificações
  reais de isolamento. Não iniciam o reconciler sem bindings PIF.
- `backup_production.py` e `verify_production_restore_web.py`: checkpoint da
  implantação inicial e restauro em destinos QA, sem outro PostgreSQL.
- `apply_private_access.py`: três listeners previamente autorizados, URLs e
  rollback; `update_production_apps.py`: atualização de imagem API/MCP com hashes,
  clientes reais e recuperação, preservando HTTPS/credenciais e sem migrações.
- `e2e_source050_deferred.py`: regressão sintética real de OCR incompleto,
  fonte anterior, execução parcial, recuperação, revogação e clientes.
- `e2e_private_restore_v4.py`, `e2e_restore_v4_pif.py`, `e2e_office_restore.py`,
  `check_restore_isolation.py` e `check_office_source_untouched.py`: evidências QA
  anteriores e regressões de formatos/isolamento. Não são instaladores globais.

`local/production/` contém configuração, journals e secrets privados; nunca
versionar esse diretório. Scripts de aplicação exigem o plano/autorização
específicos e não devem ser executados como rotina de consulta.

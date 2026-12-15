# Mapa do repositório

O [índice da documentação](README.md) organiza os guias por tarefa.

## Diretórios

| Caminho | Responsabilidade |
|---|---|
| `airflow/dags/` | DAGs de ingestão Drive, reconciliação Paperless e indexação por domínio |
| `airflow/contracts/` | Pedidos de recursos, Connections, acessos e runtime ao Airflow-Management |
| `airflow/dlt/`, `airflow/dbt/` | Ingestão e estado incremental, modelos SQL e testes de qualidade |
| `airflow/scripts/` | Publicação no Paperless, processamento por domínio, contratos de IA e SQL |
| `src/knowledge/`, `web/` | API, MCP, cliente local e portal de pesquisa e revisão |
| `config/`, `contracts/` | Exemplos públicos de configuração e contrato OpenAPI |
| `db/` | Bootstrap e migrações PostgreSQL do catálogo e dos domínios |
| `deploy/` | Containerfiles, Compose, lock do runtime e unidades de backup |
| `scripts/`, `tests/` | Operação, diagnóstico, CI, backup e ensaios |
| `docs/`, `validation/` | Guias, histórico e recibos sanitizados |
| `local/`, `dist/` | Configuração e estado privados, evidências locais e artefactos gerados |

## Módulos principais

| Ficheiro(s) em `src/knowledge/` | Responsabilidade |
|---|---|
| `operator.py`, `cli.py` | Perfis locais, validação, bootstrap e serviço HTTP |
| `catalogue.py`, `config.py` | Domínios autorizados, revisão da configuração e bases do catálogo |
| `paperless.py`, `paperless_admin.py` | Leitura Paperless por identidade e preparação explícita de taxonomia |
| `query.py`, `answers.py`, `api.py`, `mcp_server.py` | Pesquisa e consulta da geração publicada com ACL verificada no Paperless |
| `home.py`, `generic_facts.py`, `documentary_review.py` | Inventário, factos, proveniência e revisão humana |
| `inference_runtime.py`, `inference_relay.py` | Runtime local com GPU e canal aprovado para o worker |
| `airflow_backup_cycle.py`, `airflow_recovery.py` | Captura coordenada, cópia independente e restauro isolado |

## Pontos de entrada

```sh
make help
.venv/bin/python -m knowledge.operator --help
.venv/bin/knowledge --help
make test
make lint
make docs-check
```

O [runbook Airflow](../airflow/docs/runbook.md) descreve o registo no gestor,
a prova do índice e os procedimentos operacionais. O [CI/CD](CI_CD.md) documenta
a relação entre a revisão dos DAGs e os IDs das imagens.

## Fronteiras de manutenção

O PDKP mantém o código de negócio e as dependências. O Airflow-Management é
responsável pelas aprovações do runtime e dos acessos, pela separação DEV/PROD
e pela promoção do manifesto. Alterações persistentes ao anfitrião pertencem
ao sysworkspace. Os dados privados e segredos permanecem no ambiente autorizado.

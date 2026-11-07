# Desenvolvimento e promoção

Usa `develop` para integração e pull requests para `main`. O código do projeto,
venv, containers e dados locais são geridos aqui. Alterações persistentes do
anfitrião seguem sysworkspace; a PIF é um projeto separado.

```sh
make setup
make git-hooks
make lint
make test
make docs-check
```

O CI executa testes sem documentos privados e faz um smoke dev sintético com
PostgreSQL e clientes REST/MCP reais. Inferência local/GPU e dados pessoais
pertencem aos ensaios privados aprovados, não ao GitHub Actions.

Publica apenas a allowlist de fontes. `local/`, `.pif/`, modelos, credenciais,
cofres e resultados privados ficam excluídos. Mantém hooks e assinaturas ativos.
PRs devem descrever comportamento, validação e impacto em contratos/migrações.

Uma versão usa o mesmo arquivo de imagem testado em dev, sem rebuild de produção.
A tag assinada inclui o hash do manifesto do candidato. A promoção local valida
artefactos, backup e plano antes de trocar apenas API/MCP/reconciler. Migrações,
Paperless, PIF, modelos ou rede têm procedimentos próprios.

Consultar [CI/CD](docs/CI_CD.md), [operação](docs/OPERATIONS.md) e
[relatório](E2E_VALIDATION_REPORT.md). Não reexecutar baterias históricas para
atualizar documentação sem uma mudança ou falha que o justifique.

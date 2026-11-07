# Personal Document & Knowledge Platform

Arquivo único em Paperless-ngx, bases PostgreSQL independentes, pgvector, extração
e respostas com IA local na GPU, REST e MCP. Serve qualquer tema documental nos
formatos efetivamente suportados; a casa é um adaptador, não o limite do núcleo.

O percurso real Paperless → PIF → LLM local → Typed Outputs → PostgreSQL/pgvector
→ REST/MCP foi executado. A ficha de 83 páginas produziu 51 propostas, 144 chunks
e 144 vetores; um domínio genérico independente produziu factos sobre astronomia.
Gemma4 e Qwen3-VL foram descarregados e comparados com o documento real,
sem promoção automática; o restauro conjunto de nove bases passou.
O [relatório E2E](E2E_VALIDATION_REPORT.md) distingue PASS, FAIL, BLOCKED e NOT_RUN.
**A aprovação integral para produção ainda não foi dada.**

## Responsabilidades

- Paperless: originais, versões, OCR português, classificação e permissões.
- PIF: conectores, execução dos processors, modelos locais, validação, Typed
  Outputs e encaminhamento para destinos aprovados.
- PostgreSQL: catálogo, dados estruturados, evidências, chunks e vetores.
- Knowledge API/MCP: consultas autorizadas e respostas com fontes; verifica
  permissões e versão live no Paperless antes de recuperar conteúdo.

Os agentes usam API/MCP, sem receber passwords PostgreSQL. Os originais abrem no
Paperless sob a identidade do leitor. Uma fonte pode alimentar vários domínios.

## Ambiente atual e desenvolvimento

Requisitos do projeto: Python 3.11+, uv e Docker/Compose existentes. Não instalar
outro PostgreSQL de produção. Nenhum comando configura VPN ou firewall.

```sh
make setup       # venv local; lockfile e SDK PIF oficial vendorizado
make preflight   # diagnóstico sem alterações
make validate    # requer KNOWLEDGE_CONFIG ou config/domains.local.yaml
make test
make lint
```

O ambiente existente contém documentos privados. **Não repetir lab-import para
o reinicializar.** O bootstrap recusa arquivos com documentos fora das fixtures.
lab-up serve apenas o laboratório do projeto. lab-restore antigo foi desativado
porque criava outro servidor PostgreSQL; usar o procedimento revisto abaixo.

Paperless local: http://localhost:18080. Conta existente: labadmin; password
escolhida pelo proprietário. Para alterar, abrir **O meu perfil / My Profile**
no menu do utilizador. Não há password pública a usar.
UI/API local: http://localhost:18081, com Bearer obrigatório. Tokens privados do
ambiente em local/credentials.lab.json (0600); não os colocar em URLs.

## Instalar e operar

- [Plano de produção e recuperação](docs/PRODUCTION.md)
- [Importação, classificação, consultas e agentes](docs/OPERATIONS.md)
- [Formatos e limites verificados](docs/FORMATS.md)
- [Domínios e migrações](docs/DOMAINS.md)
- [Arquitetura executável](docs/RUNTIME_ARCHITECTURE.md)
- [Integração PIF](docs/PIF_INTEGRATION.md)
- [Modelos e avaliação](docs/MODEL_ASSESSMENT.md)
- [Backup/restauro](docs/BACKUP_RESTORE.md)
- [HTTPS privado Tailscale](docs/TAILSCALE.md)

Imagem reproduzível: deploy/Containerfile.knowledge. API/MCP/reconciler:
deploy/compose.knowledge.yaml. Paperless/Valkey contra PostgreSQL externo:
deploy/compose.yaml. Estes ficheiros não substituem serviços existentes
automaticamente. A missão e o starter foram preservados em docs/.

## Limites atuais

Inferência documental e RAG usam modelos locais com digest/GPU verificados, sem
fallback cloud. O runtime isolado atual é temporário e autorizado para QA;
não se promove uma segunda instância Ollama permanentemente sem decisão operacional.

PDFs/imagens e OCR português foram testados. Office tem overlay Tika/Gotenberg,
mas os conversores ainda não foram descarregados/validados. PDF nativo multipágina
sem arquivo OCR passou com o perfil explícito original-pages/PIF0.4.1. Plantas/tabelas
visualmente complexas não têm extração visual certificada.

Produção na base pessoal, tailnet, backup externo e revisão semântica completa
continuam pendentes. Esta workspace não dispõe de metadados Git utilizáveis nem
permissão de escrita para commits; hooks e assinatura não foram desativados.
O perfil por documento da PIF0.5 passou duas fontes/288vetores, recuperação e
revogação/update, mantendo caps por unidade. Ver [validação0.5](docs/PIF_0_5_VALIDATION.md).
Novo restauro conjunto atualizado e os restantes gates de produção continuam pendentes.

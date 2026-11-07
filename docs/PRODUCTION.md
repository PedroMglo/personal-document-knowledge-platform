# Preparação de produção

Estado em2026-11-04: Paperless, quatro bases/nove roles com mTLS, Knowledge API,
MCP, runtime NVIDIA e PIF central0.6.0 operacionais. O reconciler está ativo,
com fontes inicialmente vazias por ACL/opt-in. Backup diário cifrado, cópia
SanDisk, restauro SQL e rotação automática de credenciais passaram os respetivos
checks. O login Paperless foi confirmado noutro dispositivo da tailnet.
Os pilotos centrais sintéticos passaram; os dados QA permanecem separados e a
qualidade da extração continua parcial. Não equivale a aceitação E2E integral.
Estado, autorização e recuperação: [PRODUCTION_CUTOVER.md](PRODUCTION_CUTOVER.md).
Commits/tags/push dos projetos suspensos; integração do anfitrião registada em
commits focados assinados, conforme a autorização de produção.

## Componentes preparados

- deploy/compose.yaml: Paperless3.4.0 e Valkey fixados, volumes persistentes,
  OCRpor+eng, PostgreSQL externo, secrets por ficheiro, só loopback18080.
  PAPERLESS_IMAGE exige imagem revista com português incluído em build; instalação
  de idiomas em runtime está desativada. Ver procedimento abaixo.
- deploy/Containerfile.knowledge: base por digest, dependências com hashes,
  SDK PIF oficial vendorizado, utilizador1000, sem documentos/secrets na imagem.
- deploy/compose.knowledge.yaml: API18081, MCP18082 e reconciler PIF; root read-only,
  capabilities removidas, no-new-privileges, logs limitados, segredos por serviço.
- deploy/compose.office.yaml: conversores locais opcionais, sem portas no host;
  instalado na produção; DOCX/XLSX/PPTX/ODT/EML passaram no clone isolado.

A imagem pdkp-knowledge:e2e foi construída e executada em REST/MCP reais. Fixar
o digest da imagem final após os últimos testes; não promover uma tag mutável
como se fosse uma release assinada. Os commits estão suspensos pelo proprietário; os metadados Git utilizáveis desta
workspace não foram disponibilizados. Não contornar hooks/assinatura.

Para um handoff verificável enquanto o Git estiver indisponível, o operador pode
gerar um arquivo QA determinístico, com manifesto de cada ficheiro e SHA256:

```sh
.venv/bin/python scripts/package_candidate.py --output dist/pdkp-source-qa.tar.gz
```

Só inclui código, contratos, exemplos, documentação e SDK vendorizado por allowlist.
Exclui local/, modelos, venv, caches, segredos e artefactos privados. Não substitui
backup operacional nem assinatura/histórico Git; não é uma release de produção.

## Configuração e instalação revistas

1. Inventariar bases/roles e dependências no PostgreSQL existente. Não instalar
   outro servidor nem substituir bases pessoais. Obter autorização explícita para
   criar as bases/roles planeadas e guardar plano de recuperação/snapshot prévio.
   Na estação atual, o plano de quatro bases já foi autorizado e aplicado; não o recriar.
2. Preparar registry a partir de config/domains.ai.example.yaml; escolher nomes,
   owners reais, etiquetas de aprovação, modelo e domínios. Nunca inferir divisões
   reais de fixtures. Generic aceita qualquer tema autorizado sem schema da casa.
3. Gerar planos sem executar SQL:

```sh
.venv/bin/python scripts/provision_plan.py --config CAMINHO_REGISTRY --stage create
.venv/bin/python scripts/provision_plan.py --config CAMINHO_REGISTRY --stage grants
.venv/bin/python scripts/provision_plan.py --config CAMINHO_REGISTRY --stage pif-grants
```

4. Para uma instalação nova, o bootstrap delimitado usa
   `scripts.production_databases --stage create --apply`, depois
   `scripts.prepare_production_tls --authority CAMINHO_CA_EXISTENTE` e
   `scripts.production_databases --stage migrate --apply`; ambos os comandos de
   bases recebem `--plan CAMINHO_PLAN_PRIVATE_JSON`. A CA é confirmada contra
   a confiança real do servidor e não é criada/alterada/copiada para workloads.
   Rever e aplicar create no cluster autorizado. Aplicar migrações com a conta
   migrator apenas durante knowledge migrate --apply; depois grants. O writer PIF
   só recebe destinos tipados/recibos; API/reconciler não recebem migrator.
5. Configurar Paperless contra essa base e volumes aprovados, sem outro arquivo
   concorrente. Importação/migração do laboratório é operação separada e deve
   preservar IDs, originais, ACL, versões e password escolhida pelo utilizador.
   Construir deploy/Containerfile.paperless-pt, rever/fixar digest em PAPERLESS_IMAGE
   e confirmar tesseract --list-langs contém por. A variante
   deploy/Containerfile.paperless-pt-offline aceita apenas dados linguísticos/licença
   revistos num contexto separado e exige POR_SHA256; foi a usada no restauro real.
   Nunca enviar o diretório local/ ou PDFs como contexto de build.
   O Compose prepara PAPERLESS_ARCHIVE_FILE_GENERATION=always para criar PDFs
   arquivados também para PDFs nativos. Em3.4 o default auto omite arquivos de
   alguns PDFs nativos. Configuração na UI/API prevalece sobre o ambiente: rever
   o plano knowledge configure-paperless --owner-id ID --archive-generation always
   e só aplicar com --apply na instalação autorizada. Na instalação atual foi
   aplicada a geração always para novas entradas, conforme o plano aprovado.
   Este modo aumenta armazenamento; originais continuam preservados. Não usar
   PAPERLESS_OCR_SKIP_ARCHIVE_FILE, obsoleto/sem efeito nesta versão.
6. Usar PIF core/SDK/wheels imutáveis e compatíveis. Publicar processors pelos
   comandos oficiais, aprovar conexões/targets e criar binding revisto por domínio.
   Worker/registry/routing são PIF, não serviços duplicados desta plataforma.
7. Manter inicialmente Qwen3 8B Q4_K_M e Qwen3 Embedding0.6B1024 medidos.
   Gemma4/Qwen3-VL foram descarregados e testados com o documento real, com
   limitações de cobertura/visão/RAG; não promover automaticamente. Consultar
   MODEL_ASSESSMENT.md. Escolher endpoint local com GPU/digest e sem cloud. A autorização
   atual já inclui o runtime dedicado `pdkp-inference`: backend sem rede,
   relay loopback11435, modelos/digests fixos e pesos somente leitura. O Ollama
   global e os workloads de outros projetos foram preservados.
8. Criar local/production (0700), domains.yaml/identities.json e secrets0600:
   api.runtime.json contém DSNs runtime, tokens Paperless por identidade e endpoint
   local; sync.runtime.json contém DSNs runtime, referências SDK/PIF e credenciais
   de fonte; mcp.runtime.json só KNOWLEDGE_API_BASE e origens HTTPS aprovadas.
   O worker PIF recebe o writer DSN; API/MCP nunca o recebem. Não copiar os tokens
   de QA. Identidades levam hash de token, escopos/domínios mínimos e validade.
9. Fixar KNOWLEDGE_IMAGE, validar Compose e arrancar apenas os serviços aprovados
   sem colisões de nomes/portas. Healthcheck não substitui teste autenticado com
   SQL/IA e clientes. Aplicar [TAILSCALE.md](TAILSCALE.md) como alteração separada
   do anfitrião, versionada em sysworkspace.

## Validação e operação diária

- O perfil por documento0.5 passou duas fontes144×1024, saída congelada,
  crash/recovery e revogação/update. Escolher contratos de formato compatíveis
  com cada coleção e respeitar os caps por documento; continua pré-release QA.
  O owner PIF promoveu separadamente a candidata corrigida0.6.0/SDK0.3.4,
  com control PostgreSQL/mTLS e auditoria completa por run. Dois pilotos centrais
  passaram GPU/Typed Outputs/SQL/REST/MCP e idempotência. Não promover
  o sandbox0.4/0.5 para código/parser não confiável após PIF-SEC-2026-001.
  O backup diário final inclui o checkpoint oficial do novo controlo PIF;
  os checkpoints antigos conservam o respetivo âmbito.
- Office/EML: fluxo PIF/IA/SQL e consultas com fontes passaram no clone;
  qualidade de factos PARTIAL4/5 com candidato1.1.1. Não prometer qualquer binário.
- Rever qualidade semântica/propostas reais e limitações OCR/VLM de plantas/tabelas.
- API/MCP noutro dispositivo e negação por peer tailnet não autorizado continuam
  NOT_RUN. Paperless/login remoto passou; custódia da chave de produção foi
  confirmada pelo proprietário. Backup03:15 e rotação PIF5min estão ativos.
- A autorização de um documento exige tags, owner e ACL adequados. Não copiar
  dados QA para produção ou partilhar contratos bancários com leitores da casa.
  Começar por [DAILY_USE.md](DAILY_USE.md) e [PAPERLESS_GUIDE.md](PAPERLESS_GUIDE.md).
- Retomar commits assinados apenas quando o proprietário levantar a suspensão.

Rollback: parar apenas os novos writers/listeners; voltar à imagem e configuração
anteriores. Se houver migração incompatível, restaurar snapshot para bases/volumes
novos e mudar referências após validação; nunca DROP/--clean sobre dados pessoais.
O ensaio com nove bases e controlo PIF restaurados provou recuperação do projeto, não autoriza
nem executa um cutover no PostgreSQL pessoal.

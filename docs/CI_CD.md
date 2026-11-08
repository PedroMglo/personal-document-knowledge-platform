# CI/CD e versões

Repositório privado: [PedroMglo/personal-document-knowledge-platform](https://github.com/PedroMglo/personal-document-knowledge-platform).
Uma alteração entra em `develop`, passa CI e um deploy dev sintético. O arquivo
da imagem testada é promovido por hash; produção não reconstrói essa imagem.

## Estado real

O [CI 42424218599](https://github.com/PedroMglo/personal-document-knowledge-platform/actions/runs/42424218599)
passou lint, unitários e documentação em Python 3.11/3.14, build único e smoke dev
com PostgreSQL, REST e MCP reais. O healthcheck inicial foi corrigido para
`pg_isready` sem argumentos; a porta do serviço CI fica em loopback.

A tag SSH `v0.3.0-rc.1` foi verificada localmente e no GitHub. O
[workflow de release 42425049836](https://github.com/PedroMglo/personal-document-knowledge-platform/actions/runs/42425049836)
publicou a [candidata](https://github.com/PedroMglo/personal-document-knowledge-platform/releases/tag/v0.3.0-rc.1)
com os mesmos bytes testados. Produção ainda não recebeu essa imagem; a primeira
promoção estável continua dependente dos gates locais. Alterações posteriores à
tag seguem outro candidato/commit, sem reescrever a release.

O gate [release-gates.json](../validation/release-gates.json) bloqueia uma release
estável e a promoção de produção enquanto o ensaio integral longo não passar.
Uma candidata `-rc.N` pode ser publicada com esse limite explícito. O relatório
E2E e o incidente009 distinguem operação existente e aceitação ainda pendente.

## Fluxo e responsabilidades

```mermaid
flowchart LR
  A[develop / pull request] --> B[Lint + unitários + docs / Python 3.11 e 3.14]
  B --> C[Build único da imagem]
  C --> D[Dev sintético: PostgreSQL + REST + MCP]
  D --> E[Imagem comprimida + manifesto + hashes]
  E --> F[Tag assinada pelo proprietário]
  F --> G[Promote tested candidate / workflow_dispatch]
  G --> H[GitHub Release com os mesmos bytes]
  H --> I[Fetch e plano local / backup e migrações conferidos]
  I --> J[Aprovar hash do plano]
  J --> K[API + MCP + reconciler]
  K --> L[Readiness autenticada / rollback por journal]
```

GitHub executa só código e fixtures sintéticos. Não recebe documentos, segredos
de serviços, modelos locais ou acesso à tailnet/Docker do anfitrião. Não é
instalado um runner permanente nesta estação. A entrega contínua tem promoção
local explícita pelo proprietário; um push não troca produção.

O smoke dev prova arranque, autenticação, consulta de catálogo SQL e nove
ferramentas MCP. Não substitui OCR, IA GPU ou qualidade factual. Esses resultados
são privados e o gate sanitizado acompanha a candidata por hash.

## Criar uma versão

1. Integra a alteração em `develop` e espera pelo workflow **CI** bem-sucedido.
2. Descarrega o artefacto `candidate-COMMIT` do run correto para `local/releases/`.
   `RUN_ID`, `COMMIT` e `TAG` abaixo são os valores concretos dessa versão:

```sh
gh run download RUN_ID --repo PedroMglo/personal-document-knowledge-platform \
  --name candidate-COMMIT --dir local/releases/candidate-COMMIT
.venv/bin/python -m scripts.ci_candidate verify --directory local/releases/candidate-COMMIT
.venv/bin/python -m scripts.release_tag --directory local/releases/candidate-COMMIT --tag TAG --push
gh workflow run release.yml --repo PedroMglo/personal-document-knowledge-platform \
  -f candidate_run_id=RUN_ID -f tag=TAG
```

O comando de tag mantém hooks/assinatura YubiKey e verifica a assinatura local.
A tag contém o SHA256 do manifesto. O workflow confirma também a assinatura no
GitHub, o commit e o CI de origem, e confere os arquivos antes de publicar.
Uma release existente não é sobrescrita. Usa outra versão para bytes diferentes.

Os actions estão fixados por commit e o uv por versão. Dependências do projeto
seguem `uv.lock`; o runtime Docker usa a base por digest e requirements com
hashes. O candidato é guardado como artefacto CI por prazo limitado; a release
publicada conserva os bytes necessários à promoção e recuperação.

## Promover para produção

Na estação autorizada, sem copiar credenciais para o GitHub:

```sh
.venv/bin/python -m scripts.promote_application fetch --tag TAG
.venv/bin/python -m scripts.promote_application plan --tag TAG --directory local/releases/TAG
# Rever o plano concreto emitido e o seu SHA256:
.venv/bin/python -m scripts.promote_application apply --plan CAMINHO_DO_PLANO --approve-sha256 SHA256_DO_PLANO
```

O plano valida origem/assinatura e gate estável, carrega a imagem na cache,
confirma UID/ausência de volumes na imagem e compara os ficheiros de migração.
Uma migração diferente exige um plano próprio; não é aplicada por este comando.
O backup deve estar PASS, externo verificado e recente. Configuração, imagem
anterior e fontes de deploy são fixadas pelo plano.

A aplicação adquire o lock Knowledge, pausa só o reconciler, troca API/MCP,
confere autenticação/domínios/MCP e retoma o reconciler. Paperless, PIF, PostgreSQL,
modelos e rede seguem os seus procedimentos próprios. Um erro conserva a prova
privada e tenta repor as imagens anteriores, sem restaurar SQL automaticamente.

```sh
.venv/bin/python -m scripts.promote_application rollback \
  --plan CAMINHO_DO_MESMO_PLANO --approve-sha256 SHA256_DO_PLANO
```

O rollback recusa configurações ou containers substituídos por outro operador.
Os journals e cópias privadas de configuração ficam em `local/production/deployments/`.
Recuperação após interrupção deve começar pela leitura desse journal.

## Proteções do repositório

CODEOWNERS e templates acompanham os fontes. Hooks locais verificam a allowlist
e assinaturas permanecem ativas. O commit inicial tem assinatura SSH verificada
localmente e pelo GitHub. A tentativa de proteger `main` foi recusada com HTTP403:
o plano atual exige GitHub Pro ou repositório público. O repositório mantém-se
privado; proteção de branch/tag e revisores obrigatórios não são anunciados ativos.

Por isso a promoção mantém gates próprios de assinatura, digest, aceitação e
aprovação do plano local. Os princípios e limitações seguem a documentação
[de segurança Actions](https://docs.github.com/en/actions/reference/security/secure-use)
e [de environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments).

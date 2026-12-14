# CI/CD e versões

Repositório privado: [PedroMglo/personal-document-knowledge-platform](https://github.com/PedroMglo/personal-document-knowledge-platform).
O CI de `air-dev` e `main` testa a imagem da API e do MCP e verifica a imagem
de inferência da mesma revisão. Um só arquivo contém as duas imagens. O
manifesto regista os IDs imutáveis e os hashes do arquivo e dos ensaios. O
gestor Airflow valida e promove os DAGs da mesma revisão publicada.

## Estado real

O [CI histórico 42424218599](https://github.com/PedroMglo/personal-document-knowledge-platform/actions/runs/42424218599)
e o [workflow de release 42425049836](https://github.com/PedroMglo/personal-document-knowledge-platform/actions/runs/42425049836)
registam o percurso da [v0.3.0-rc.1](https://github.com/PedroMglo/personal-document-knowledge-platform/releases/tag/v0.3.0-rc.1).
O ensaio local da promoção da API e do MCP usou um candidato Airflow
`pdkp/candidate/v2`, PostgreSQL descartável e dados sintéticos. Num projeto
Compose descartável, a promoção confirmou o mesmo ID nos dois serviços e validou
a reposição do estado anterior. Os novos candidatos usam `pdkp/candidate/v3`.
O ensaio local desse formato criou, verificou e recarregou o arquivo com as duas
imagens e confirmou os mesmos IDs. A execução no GitHub e a publicação estão
pendentes.

O gate [release-gates.json](../validation/release-gates.json) mantém a release
estável pendente até haver execuções Airflow autorizadas em PROD, paridade e
restauro independente verificado. O processo permite uma release candidata
`-rc.N` enquanto decorre essa validação.

## Fluxo e responsabilidades

```mermaid
flowchart LR
  A[air-dev / main] --> B[Lint + unitários + docs / Python 3.11 e 3.14]
  B --> C[Build da API e do MCP]
  C --> D[Ensaio com PostgreSQL, REST e MCP]
  D --> M[Build e verificação offline da imagem de inferência]
  M --> E[Arquivo das duas imagens e manifesto v3]
  E --> F[Tag assinada pelo proprietário]
  F --> G[Promote tested candidate / workflow_dispatch]
  G --> H[GitHub Release com os mesmos bytes]
  H --> I[Recibo GitOps PROD e janela Airflow autorizada]
  I --> J[Verificar revisão e imagem local]
  J --> K[API + MCP]
  K --> L[Validação autenticada / reposição pelo journal]
```

GitHub executa só código e fixtures sintéticos. Não recebe documentos, segredos
de serviços, modelos locais ou acesso à tailnet/Docker do anfitrião. Não é
instalado um runner permanente nesta estação. A entrega contínua tem promoção
local explícita pelo proprietário; um push não troca produção.

O ensaio dev confirma a ausência do SDK PIF, o catálogo Airflow, a leitura de
uma geração, a exclusão de uma fonte do índice antigo, o isolamento de domínio
e a revogação em REST e MCP. Usa PostgreSQL e o protocolo MCP reais, com uma API
Paperless simulada. O ensaio de inferência valida o conteúdo da imagem, o ambiente
Python e a associação ao ID da aplicação e à revisão. Corre sem rede, GPU, modelos
ou dados privados. A validação do canal privado com GPU usa o ambiente dedicado
descrito no [runbook](../airflow/docs/runbook.md#canal-privado-de-inferência).
A aprovação estável usa as evidências de PROD.

## Criar uma versão

1. Aguarda pelo **CI** em `air-dev` para uma candidata DEV, ou em `main` para a
   revisão a validar em PROD. As releases estáveis usam `main`.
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

Na estação autorizada, verificar a assinatura e a origem do artefacto publicado
antes de carregar as imagens. `RUN_ID` é o CI associado à tag assinada.

```sh
gh release download TAG --repo PedroMglo/personal-document-knowledge-platform \
  --dir local/releases/TAG
.venv/bin/python -m scripts.verify_release_origin --run RUN_ID --tag TAG \
  --candidate local/releases/TAG --output local/releases/TAG/origin.json
docker load --input local/releases/TAG/knowledge-image.tar.gz
```

O `docker load` disponibiliza as imagens localmente para as janelas aprovadas.
Aplicar separadamente as migrações revistas. O [procedimento de corte](../airflow/docs/runbook.md#corte-para-airflow-e-retirada)
descreve o manifesto da aplicação, a janela Airflow e a reposição da API e do MCP.
O manifesto aponta para a diretoria absoluta do candidato. A promoção cruza o
commit e o ID verificados do artefacto com a imagem local e a janela do gestor.
Depois dos healthchecks, verifica dentro do container da API que a identidade
da aplicação lê o catálogo ativo e as vistas Airflow de cada domínio. Se a
verificação falhar, aplica o rollback previsto para aquela janela.
A instalação no ambiente GPU usa o ID `inference_image_id` do mesmo candidato
como `KNOWLEDGE_INFERENCE_IMAGE` depois da aprovação do canal privado.

```sh
.venv/bin/python -m scripts.promote_airflow_application rollback \
  CAMINHO_DO_MESMO_MANIFESTO CAMINHO_DO_MESMO_JOURNAL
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

# Operação da ingestão documental

1. Conferir os contratos do bundle e aprovar runtime, rede, Pools, Connections e volumes. Registar o projeto em `projects/dev` com o ambiente autorizado e o SHA completo do código. Usar `development` e a branch `air-dev` para DEV ou `conformance` e a branch `airflow` para um ensaio de conformidade.
2. Na base do ambiente de ensaio, a identidade administrativa aplica `scripts/sql/001_drive_publications.sql`, prepara os schemas raw e staging e concede os privilégios definidos para as duas Connections. Provisionar um Paperless dedicado ao ensaio e uma pasta de teste com documentos sintéticos. O volume de estado e o volume privado são distintos.
3. O gestor gera `pdkp_runtime` com o identificador do runtime, ambiente e caminhos dos executáveis. Carregar a variável operacional `pdkp_intake_activation` com `environment` e `drive_archive_enabled` quando os recursos estiverem verificados. No volume de credenciais só de leitura, entregar `intake.json` com `environment`, `drive` (`folder_id`, `oauth`) e `archive` (`paperless`, `policy`, `max_bytes`). Os campos OAuth são `client_id`, `client_secret` e `refresh_token`. A política Paperless contém `publisher_user_id`, `final_owner_id`, `review_tags` e `approval_tags`. As credenciais ficam no volume privado.
4. Testar a carga, a reconciliação assíncrona e os recibos no ambiente autorizado. Para um upload sem resposta, rever o UUID ou a correlação, o estado nativo do Paperless e a intenção SQL antes de qualquer ação manual. O DAG seguinte volta a consultar as tarefas pendentes. Se a transferência de proprietário tiver ficado pendente, o publicador confirma o documento e as permissões no Paperless. Repete a transferência apenas se o documento continuar privado e ao cuidado do publicador original. Se o proprietário final e as permissões já coincidirem com a política, regista o recibo da publicação sem novo pedido de alteração.
5. Promover por PR no Airflow-Management com `projects/prd/pdkp.json`, ambiente `production`, SHA completo da branch `main` e aprovações próprias de recursos. Confirmar o SHA efetivo e os cinco DAGs no recibo GitOps. Verificar os namespaces e os Assets no Marquez nas execuções agendadas com dados reais autorizados.

Num ensaio com Paperless 3.4.0, PostgreSQL 18 e um PDF fornecido por um Drive simulado, perderam-se três respostas. O Paperless aceitou o upload, a primeira tentativa de transferência foi interrompida antes do envio e a segunda perdeu a resposta depois de aplicar a transferência. A reconciliação registou um único recibo, com um único upload. A identidade do proprietário final recuperou o PDF original e confirmou o arquivo processado. A identidade de teste sem acesso recebeu uma lista vazia. O ensaio com falhas controladas em `tests/integration/test_drive_publication_postgres.py` também confirmou que uma permissão de grupo inesperada bloqueia a transferência.

Se a tarefa de consumo já não estiver disponível e o recibo indicar um documento Paperless conhecido, a reconciliação verifica a versão exata. Numa atualização, exige uma única versão corrente com a etiqueta de correlação. Numa criação cujo documento já ficou registado antes da transferência de proprietário, confere o original desse documento. Em ambos os casos, verifica o nome original com a correlação, o SHA-256, o PDF/A e as permissões. Sem um documento conhecido ou uma correlação confirmada, a intenção fica `unconfirmed` para revisão. [API de versões do Paperless](https://docs.paperless-ngx.com/api/)

Num ensaio com Paperless 3.4.0 e PostgreSQL 18 descartáveis, a API aceitou a segunda versão de um PDF sintético, o ensaio descartou a resposta e a reconciliação recebeu uma lista de tarefas vazia. O publicador confirmou a segunda versão pelo documento e o Paperless conservou dois originais, ambos verificados por SHA-256. A conta sem acesso continuou a receber uma lista vazia. No ensaio PostgreSQL com respostas controladas, um nome original incompatível ou uma revisão posterior manteve a intenção pendente.

No ensaio integrado do DAG Drive, o cliente OAuth e Drive usou ligações HTTPS locais que simularam a API oficial, e o dlt escreveu numa base PostgreSQL com TLS. O Airflow submeteu o PDF por agenda numa instância Paperless 3.4.0 descartável. Uma execução posterior confirmou o PDF/A, o texto OCR e o proprietário final. O coletor correlacionou os dois DagRuns com o inventário e a publicação observados no Marquez. A revisão seguinte, com o mesmo SHA-256, reutilizou o documento e a versão do Paperless sem criar uma nova tarefa de consumo. Quando o ficheiro deixou de ser listado na subpasta do Drive, o inventário passou a `unobserved` e o proprietário continuou a descarregar o mesmo original. Uma conta sem acesso continuou a receber uma lista vazia.

Um segundo ensaio agendado enviou uma revisão com conteúdo diferente pelo endpoint `update_version`. O Paperless aceitou o envio e o ensaio descartou a resposta. O Airflow recuperou a tarefa pela correlação e confirmou a nova versão no mesmo documento com um único upload. A identidade final descarregou ambos os originais pelos IDs das versões, verificou os SHA-256 e confirmou os dois PDF/A. A conta sem acesso continuou sem ver o documento depois de o ficheiro deixar de ser listado no Drive de teste. [API de versões do Paperless](https://docs.paperless-ngx.com/api/)

O publicador exige um PDF/A arquivado no Paperless antes de confirmar o recibo. No primeiro ensaio, a política predefinida poupou o PDF/A do documento nativamente digital apesar de ter concluído o OCR. O recibo ficou pendente. A repetição usou `PAPERLESS_ARCHIVE_FILE_GENERATION=always`, opção também definida no Compose do PDKP. [Configuração do Paperless](https://docs.paperless-ngx.com/configuration/)

A ingestão usa `files.export` para transferir os Google Docs em PDF e as Google Sheets em XLSX. O registo guarda o tipo de origem, o tipo e a política de exportação, o SHA-256 dos bytes transferidos e a versão confirmada no Paperless. O publicador confere o formato recebido antes de criar a intenção SQL. A API Google limita cada exportação por este endpoint a 10 MB. O Paperless usa os conversores locais Tika e Gotenberg para arquivar o XLSX. [Formatos de exportação da Google](https://developers.google.com/workspace/drive/api/guides/ref-export-formats) · [API de exportação](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/export)

No ensaio dos formatos Workspace, o Drive simulado devolveu um PDF e um XLSX para dois ficheiros de uma subpasta. O dlt gravou o inventário no PostgreSQL e o publicador confirmou os dois recibos, com tipos de origem e políticas de exportação distintos. Paperless 3.4.0, Tika e Gotenberg devolveram o texto, os dois originais com os SHA-256 esperados e os PDFs de arquivo. A passagem seguinte reutilizou os recibos. Quando a folha deixou de ser listada, o inventário passou a `unobserved` e o proprietário continuou a descarregar o XLSX original. A conta sem acesso continuou sem resultados.

Os contratos PostgreSQL deixam por preencher o host, a porta, a base e a identidade. Registar estes valores no gestor por ambiente com os mesmos `secret_ref`. Os caminhos internos dos certificados mantêm-se estáveis no bundle. O gestor resolve os ficheiros físicos e a identidade efetiva. Validar o parsing com o índice de recursos de cada ambiente antes de autorizar as tarefas.

Registar a chave `pdkp-paperless-api` em `environment_overrides.dev.network_destinations` e `environment_overrides.prd.network_destinations` da autoridade do gestor. Cada registo indica o nome físico do respetivo `container` e `ports: [8000]`. Ligar cada instância Paperless e o respetivo worker a uma rede privada própria, com `pdkp-paperless-api` como alias da instância nessa rede. Os leitores por domínio e o publicador devem usar o alias com as credenciais do próprio ambiente. Confirmar no worker a identidade da instância alcançada antes de ativar os DAGs. Os Assets Paperless incluem o ambiente no URI para distinguir as duas instâncias no lineage.

O Airflow-Management aceita destinos específicos dentro das raízes `/opt/airflow/project-state/<project>` e `/opt/airflow/artifacts/<project>` quando coincidem com os destinos autorizados. Confirmar os nove volumes físicos no ambiente em uso, incluindo a montagem só de leitura do relay. O egress HTTPS e a janela de manutenção por projeto já fazem parte do gestor. Cada ambiente continua a precisar dos seus próprios bindings e aprovações. [Egress HTTPS](https://github.com/PedroMglo/Airflow-Management/pull/231) · [Janela de manutenção](https://github.com/PedroMglo/Airflow-Management/pull/228)

Num ensaio com os nove contratos do PDKP e registos administrativos sintéticos, o Compose colocou cinco volumes de escrita e quatro de leitura no worker dedicado, com volumes físicos distintos em DEV e PROD. Retirar qualquer registo de volume da política de ensaio bloqueou a geração do Compose. Os registos e permissões reais continuam a precisar de aprovação no gestor.

O DAG Drive exige dois bindings `https_proxy` do gestor, um para o endpoint OAuth e outro para a API Drive. Cada listener aceita um único hostname em HTTPS, mantém a verificação do certificado de origem e só é acrescentado à ACL do worker com aprovação. A configuração privada guarda a pasta e a credencial OAuth. O DAG obtém o proxy a partir do bundle aprovado e exige ambos os bindings antes de ler a credencial.

O gestor registou a imagem `sha256:88ec77005fb5562787842d846d5651ddecdb8c6b39359f44c7199cd5277ce605` e o lock dlt do candidato para DEV. A análise Grype 0.122.1 registou zero findings no ensaio de 14 de dezembro. O stage local conferiu os três locks, leu os cinco DAGs com as Cluster Policies e confirmou o bloqueio por recursos pendentes. Passaram o parsing dbt, a leitura de PDF, os testes de recolha e os ensaios de recibos e checkpoints com PostgreSQL TLS descartável. O registo tem `production_allowed: false`. A aprovação do contrato de runtime e a provisão no worker seguem o manifesto DEV. [Registo do runtime DEV](https://github.com/PedroMglo/Airflow-Management/pull/226)

## Primeiro registo DEV

A preparação local no Airflow-Management reúne o registo DEV, o perfil do worker dedicado e o recibo da imagem endurecida. Validou os 30 contratos com bindings sintéticos. Registar os metadados físicos do PostgreSQL, Paperless, listeners HTTPS e volumes, incluindo o canal GPU, para gerar o candidato. Os pedidos de aprovação continuam separados e os DAGs aguardam a verificação dos recursos. Confirmar qual é a revisão publicada do gestor que inclui as montagens específicas do projeto, o egress HTTPS e a janela de manutenção.

Publicar o bundle assinado em `air-dev` e copiar o SHA completo verificado para `projects/dev/pdkp.json` no gestor. Substituir `SHA_PUBLICADO_DE_AIR_DEV` pelo SHA publicado dessa revisão antes de entregar o manifesto para revisão.

```json
{
  "contract_version": 1,
  "project_id": "pdkp",
  "repository": "PedroMglo/personal-document-knowledge-platform",
  "branch": "air-dev",
  "commit_sha": "SHA_PUBLICADO_DE_AIR_DEV",
  "bundle_path": "airflow",
  "environment": "development",
  "enabled": true
}
```

Adicionar `pdkp` a `policies/project-bindings.json` com a origem acima, a Connection Git `pdkp_git`, a referência `PDKP_SOURCE_READ_KEY` para uma deploy key só de leitura e `development` como ambiente autorizado. Declarar `criticality: medium` no registo central para validar as tags do bundle. Usar `pdkp-py312-v1`, os caminhos `/opt/airflow/runtimes/dbt` e `/opt/airflow/runtimes/dlt`, e os componentes, Connections, Pools e limites de armazenamento de `airflow/project.yml`. O perfil dbt gerado pelo gestor usa a Connection `pdkp_home_dbt` com schema `pdkp_models` e referência `DBT_ENV_SECRET_PDKP_PASSWORD`. Cada DAG de reconciliação ou indexação usa o perfil efémero e a Connection do próprio domínio.

Associar o PDKP a um worker e fila dedicados em `environment_overrides.dev.project_profiles` da autoridade do gestor. Propor um worker `worker-pdkp` com fila `pdkp`, 2 CPUs, 2048 MiB e concorrência de duas tarefas para o ensaio. Pedir `max_task_seconds: 11100` no registo do projeto para cobrir a execução da maior tarefa de indexação, incluindo a margem de encerramento. A inferência corre no relay privado separado. Limitar esse perfil a DEV até à revisão da capacidade e da identidade de PROD.

- **Connections.** Rever as 12 referências de credenciais. A carga e a publicação Drive usam contas distintas na mesma base de inventário. Para cada domínio, provisionar identidades diferentes para inventário dlt, dbt, escrita de candidatos e ativação na respetiva base. As duas identidades de catálogo ligam-se à base de controlo com acesso limitado ao domínio. Preparar e testar os grants e TLS em PostgreSQL antes de entregar as credenciais ao backend privado.
- **Pools.** Aprovar cinco pedidos em `airflow/contracts/resources/` com um slot por Pool. Ativar os DAGs só depois de o gestor confirmar os slots e a fila do worker.
- **Runtime.** Rever imagem e lock por digest, registar a disponibilidade do artefacto ao GitOps e obter a aprovação do pedido `pdkp-py312-v1`.
- **Rede.** Verificar no worker a instância Paperless, o PostgreSQL com TLS e os listeners aprovados para OAuth e Drive. Usar uma pasta Google de teste e um Paperless dedicado com documentos sintéticos. Confirmar que os leitores Paperless são distintos e que o publicador tem os grants revistos.
- **Armazenamento.** Registar em `environment_overrides.dev.volumes.pdkp` os volumes físicos dos nove contratos de volume. Usar a chave lógica, o destino e o modo declarados no bundle. Apenas os cinco diretórios de trabalho permitem escrita pelo worker. As três configurações privadas e o socket do relay são montados só para leitura.

Validar o SHA, os cinco DAGs, o parsing dbt, a admissão e a recuperação em DEV. Os pedidos de PROD usam um manifesto separado e autoridades próprias de runtime, rede, volumes, identidades e credenciais.

### Grants e isolamento PostgreSQL

Provisionar as quatro bases e doze identidades no PostgreSQL do ambiente em coordenação com postgres-ops. Rever HBA e autenticação TLS para ligar cada identidade somente à base da sua Connection. O helper de onboarding tabular do gestor admite uma única base por projeto. Para o PDKP, entregar ao gestor as referências e metadados das identidades aprovadas destas quatro bases. Os scripts abaixo aplicam os grants aos logins existentes e deixam passwords e certificados ao processo de provisão.

Para um ambiente Airflow novo, provisionar as bases vazias e inicializar os esquemas com a identidade proprietária aprovada. O comando pode ser repetido com o mesmo esquema e valida o histórico de migrações. O PostgreSQL de cada domínio precisa da extensão `vector` em `public`.

```sh
"$PDKP_APP_PYTHON" -B -m scripts.bootstrap_airflow_database control "$PDKP_CONTROL_DATABASE" --dsn-env CONTROL_MIGRATION_URL
"$PDKP_APP_PYTHON" -B -m scripts.bootstrap_airflow_database home "$PDKP_HOME_DATABASE" --dsn-env HOME_MIGRATION_URL
"$PDKP_APP_PYTHON" -B -m scripts.bootstrap_airflow_database personal "$PDKP_PERSONAL_DATABASE" --dsn-env PERSONAL_MIGRATION_URL
```

Para a migração de bases existentes, aplicar as migrações ainda pendentes do domínio e de `db/index`. Na base de controlo, aplicar as migrações de `db/control` até `007_airflow_webhook_receipts.sql`, preservando o histórico existente. Para um restauro, usar a base criada pelo dump verificado.

Aplicar `001_drive_publications.sql` na base Drive. Executar os scripts de grants com as variáveis psql do ambiente e uma identidade administrativa autorizada a gerir os privilégios das roles de carga.

Publicar o registo revisto dos domínios no catálogo antes de ativar os DAGs. Usar o mesmo ficheiro de registo na aplicação e preparar as políticas do Airflow com as mesmas revisões. O comando funciona em bases novas e em bases migradas com a estrutura de recibos Airflow. Repetir a configuração é idempotente. Mudanças na política, incluindo a desativação ou reativação de um domínio, exigem uma nova `route_revision`. As rotas e os recibos anteriores ficam disponíveis para auditoria, e a nova revisão aguarda a sua própria reconciliação.

```sh
"$PDKP_APP_PYTHON" -B -m scripts.register_airflow_catalogue "$PDKP_REVIEWED_REGISTRY" --dsn-env CONTROL_MIGRATION_URL
```

| Base | Ficheiro em `airflow/scripts/sql/` | Variáveis psql |
|---|---|---|
| Drive | `003_drive_data_grants.sql` | `drive_database`, `inventory_role`, `publisher_role` |
| Home e personal, uma execução por base | `004_domain_data_grants.sql` | `domain_database`, `inventory_role`, `dbt_role`, `index_role`, `activator_role` |
| Catálogo | `002_control_catalogue_grants.sql` | `catalogue_database`, `home_role`, `personal_role` |

O catálogo mantém os grants dos clientes existentes e aplica políticas PostgreSQL de acesso por linha aos dois novos logins. A identidade de inventário lê apenas `paperless_id` e `state` de `documents.sources`; a leitura das rotas registadas usa o login de catálogo do mesmo domínio. A mesma execução pode ser repetida com os mesmos logins. A troca de identidades ou de políticas existentes exige rever a migração. Confirmar no ambiente aprovado as operações permitidas e recusadas em ambos os domínios antes de ativar os DAGs.

Depois dos testes dbt obrigatórios, cada DAG de reconciliação confirma o scan corrente e grava a hora da observação, a carga dlt e a revisão da política no seu registo do catálogo. Só depois emite o Asset que dispara o índice. O catálogo preserva o recibo quando a mesma carga é repetida e recusa um recibo de uma observação anterior.

Quando o webhook do Paperless estiver configurado, a API regista o aviso em `public.webhook_hints`. O Airflow confirma o aviso quando todos os domínios ativos publicarem um scan validado para a política corrente com hora de início posterior à chegada do aviso. O limite temporal é lido no próprio catálogo antes de consultar o Paperless. Os avisos recebidos durante um scan aguardam um scan posterior. Os logins Airflow continuam limitados ao seu domínio e o backup inclui os avisos pendentes. Se o webhook estiver configurado em PROD, enviar um aviso de teste autorizado e verificar a transição até `processed_at`.

Em PostgreSQL 18 descartável, os logins do catálogo mantiveram escrita e auditoria no próprio domínio e tiveram acesso cruzado recusado. O cliente preexistente do catálogo manteve acesso aos dois domínios. No inventário e no índice, os cinco escritores dlt completaram a primeira carga e o merge repetido a partir de diretórios de trabalho novos. O publicador Drive atualizou os campos do recibo e recebeu recusa ao alterar o hash ou apagar o registo.

## Ensaio do DAG

Em 14 de dezembro foram executados quatro DagRuns pela CLI do Airflow 3.4.1 na imagem `25c87d08e09d`, com subprocessos sintéticos, SQLite e transporte OpenLineage local num container sem rede. Um recurso revogado produziu falha e zero eventos. Com a ativação desligada, ambas as tarefas foram ignoradas e houve zero eventos. A publicação pendente produziu apenas o evento de inventário. A publicação confirmada produziu três eventos, para inventário, arquivo e recibos. O provider OpenLineage emitiu os datasets físicos `pdkp_raw.drive_inventory` e `pdkp_archive.drive_publications` em PostgreSQL.

Num ensaio separado, Airflow 3.4.1 enviou por HTTP para Marquez 0.50.0 descartável 37 eventos de 19 jobs associados aos cinco DAGs. A API do Marquez devolveu as cinco execuções concluídas e as ligações entre a pasta lógica do Drive, o inventário e os recibos PostgreSQL, o arquivo Paperless e os dois domínios. As tarefas executaram os DAGs com respostas sintéticas de ingestão e indexação. [Integração OpenLineage com Airflow](https://openlineage.io/docs/guides/airflow-quickstart/)

No ensaio com o agendador Airflow 3.4.1, LocalExecutor, PostgreSQL 18 para os metadados e Marquez 0.50.0 em contentores isolados, as agendas de um minuto iniciaram três execuções. O Asset publicado por cada reconciliador iniciou a indexação do próprio domínio. O coletor consultou as duas APIs e associou as cinco execuções e 14 tarefas ao mesmo bundle de teste. Os subprocessos de negócio devolveram respostas sintéticas. [Agendamento por Assets no Airflow](https://airflow.apache.org/docs/apache-airflow/stable/authoring-and-scheduling/asset-scheduling.html)

Ao simular uma falha dbt em `home`, o inventário terminou e a validação falhou antes de emitir o Asset. A indexação de `personal` concluiu durante a falha. Depois de repor a resposta de qualidade, a agenda promoveu um novo scan `home` e o Asset desencadeou a respetiva indexação. O coletor validou a ligação pelos IDs dos DagRuns de origem devolvidos pela API do Airflow.

Quando o inventário corrente já pertence a um scan diferente da mesma política, a tarefa que dependia do scan anterior passa a `skipped`. A próxima execução usa o Asset do scan validado mais recente. Uma falha de dlt, dbt ou de acesso continua a seguir as regras de falha e repetição da tarefa.

No ensaio integrado do agendador com dlt, dbt, PostgreSQL 18 com TLS e os logins separados dos dois domínios, um scan novo ultrapassou deliberadamente a primeira tarefa de preparação de cada índice. As duas tarefas antigas ficaram em `skipped` à primeira tentativa. O Airflow publicou depois um documento e um registo tipado por domínio. A passagem seguinte manteve os dois lotes ativos, sem repetir pedidos de inferência. O coletor correlacionou os 14 jobs de tarefas pertinentes com os cinco DagRuns selecionados no Marquez. Os documentos, as respostas do Paperless e do relay de inferência e a publicação Drive foram sintéticos.

Num ensaio isolado com as APIs nativas do Airflow e do Marquez, o agendador iniciou o consumidor a partir de um Asset de rotas sintético. O coletor confirmou a referência `triggering` e associou as duas publicações a seis execuções de tarefas mapeadas. Cada associação conferiu o ID do lote e o ID da carga no evento Airflow e no outlet OpenLineage.

Para a prova em PROD, consultar no namespace aprovado as execuções selecionadas e os jobs filhos correspondentes. Confirmar a entrada `approved-root` e os outputs do inventário e da publicação Drive. O output Paperless de uma publicação confirmada é `api/documents` e deve constar como input dos dois reconciliadores. A validação de rotas lê os scans e as observações persistidas. Um scan sem alterações pode reutilizar `paperless_sources` de uma carga anterior. Confirmar os nomes físicos dos modelos e das tabelas de cada domínio até às publicações do índice. Registar os IDs OpenLineage das execuções correspondentes aos DagRuns do Airflow. [Consulta das execuções no Marquez](https://marquezproject.ai/docs/api/get-runs/)

A partir da raiz do PDKP, com o ambiente Python do projeto, recolher o relatório após escolher as execuções do ensaio com dados reais autorizados. Usar o recibo corrente de PROD do gestor e configurar `PDKP_PROD_AIRFLOW_URL`, `PDKP_PROD_AIRFLOW_TOKEN` e `PDKP_PROD_MARQUEZ_URL` para as APIs aprovadas. A identidade Airflow precisa de leitura dos DAGs, DagRuns e eventos dos Assets do projeto. Se o endpoint Marquez exigir um token, fornecê-lo através de `PDKP_PROD_MARQUEZ_TOKEN`. O ficheiro privado `selection.json` deve indicar `release` com o SHA completo e `runs` com os IDs destas cinco execuções.

- `pdkp.documents.drive_archive` com novo arquivo confirmado no Paperless.
- `pdkp.home.reconcile_paperless` e `pdkp.personal.reconcile_paperless`, executados por agenda.
- `pdkp.home.index_paperless` e `pdkp.personal.index_paperless`, desencadeados pelas rotas dos respetivos reconciliadores acima e com pelo menos uma publicação completada em cada domínio.

Se o primeiro DagRun Drive apenas submeter o arquivo e a confirmação ocorrer num scan sem alterações, usar o DagRun de confirmação em `runs` e indicar o DagRun que carregou `drive_inventory` em `drive_inventory_run_id`. O coletor confirma o SHA e a ordem das duas execuções, bem como a escrita do inventário e a sua leitura pelo publicador.

```bash
python scripts/airflow_production_evidence.py "$PROD_DEPLOYMENT_RECEIPT" "$PROD_SELECTION" "$PROD_EVIDENCE_OUTPUT"
```

O relatório privado guarda o SHA, os IDs das execuções, dos jobs OpenLineage e dos dois eventos marcados pela API Airflow como desencadeadores da indexação. Regista também as versões dos datasets observados. Para cada lote aceite, liga o evento de publicação do Airflow ao mesmo item mapeado nas três tarefas do Marquez. Confere `batch_id` e `candidate_load_id` no evento Airflow e na faceta OpenLineage da tarefa que publicou o lote. Os mesmos campos permitem conferir a publicação em `ingestion.index_publications`. A identidade de auditoria precisa de ler os eventos dos Assets e os DagRuns de origem e destino. Os destinos físicos PostgreSQL são obtidos das aprovações do gestor no próprio recibo. O relatório deve acompanhar as provas de autorização dos dados, paridade, idempotência, isolamento, revogação e restauro. [API Airflow](https://airflow.apache.org/docs/apache-airflow/stable/stable-rest-api-ref.html)

### Confirmar a cobertura do arquivo Drive

Executar a auditoria no ambiente autorizado que alcança os endpoints do relatório de produção. O ficheiro privado `PDKP_DRIVE_AUDIT_POLICY` contém `drive_folder_id` com o ID da pasta autorizada, `paperless` com `base` e, se necessário, `certificate_bundle`, e `policy` com a política ativa do arquivo. Usar uma ligação PostgreSQL aprovada para leitura de `pdkp_raw.drive_inventory` e `pdkp_archive.drive_publications` e um token Paperless autorizado a descarregar os originais e a ler as permissões completas. Usar os mesmos endpoints que o gestor registou no recibo de deployment efetivo.

```sh
PYTHONPATH="$PDKP_CHECKOUT/airflow/scripts:$PDKP_CHECKOUT/airflow/dlt" \
  "$PDKP_DLT_PYTHON" -B -m pdkp_intake.audit_drive \
  "$PROD_EVIDENCE_OUTPUT" "$PROD_DEPLOYMENT_RECEIPT" \
  "$PDKP_DRIVE_AUDIT_POLICY" "$PDKP_DRIVE_AUDIT_OUTPUT" \
  --dsn-env PDKP_PROD_DRIVE_AUDIT_DSN --token-env PDKP_PROD_PAPERLESS_AUDIT_TOKEN
```

O relatório liga o inventário e os recibos ao SHA e ao DagRun selecionados. `PASS` exige a versão corrente arquivada de cada ficheiro observado e elegível, a validação do arquivo e das permissões no Paperless, pelo menos um recibo corrente confirmado durante o DagRun e zero publicações pendentes ou outros casos por resolver. A auditoria confere a ligação de cada recibo à pasta autorizada e descarrega a revisão original sem a guardar em disco, verificando o tamanho e o SHA-256. A mesma verificação confirma a preservação dos originais com recibo cujas fontes estão não observadas, restritas ou têm formato fora do âmbito atual. O código de saída `1` indica prova incompleta. O código `2` indica que a recolha falhou ou que o inventário ou deployment mudou durante a verificação. Os identificadores com problemas ficam no relatório privado.

No ensaio integrado com PostgreSQL por TLS e Paperless 3.4.0 descartáveis, a identidade de leitura confirmou a revisão corrente do documento e o original da folha que já não aparecia no Drive simulado. Depois de o inventário avançar para uma revisão do documento ainda por arquivar, a auditoria devolveu prova incompleta e identificou a revisão no ficheiro privado. O ensaio usou um recibo de deployment e um DagRun sintéticos.

## Inventário Paperless de conhecimento

O módulo `pipelines.paperless_inventory` recebe a política, o leitor Paperless do domínio, a conexão PostgreSQL dedicada e um diretório de trabalho aprovado em stdin. A política contém `domain_id`, `database`, `route_revision`, `processing_profile`, `sensitivity`, `allow_restricted` e a regra `route`. Usar a mesma revisão da política ativa na aplicação. O estado dlt é restaurável pela base do domínio.

O domínio `home` usa a política técnica. O domínio `personal` usa a sensibilidade registada no catálogo. A política técnica de `personal` mantém o veto a `Sensivel/Restrito`. A política restrita exige uma revisão aprovada, opt-in explícito e uma etiqueta de aprovação própria. O inventário confere a política com o catálogo antes de consultar o Paperless.

Os DAGs `pdkp.home.reconcile_paperless` e `pdkp.personal.reconcile_paperless` começam em pausa. A cadência proposta para conformidade é de 15 minutos. Cada domínio usa um Pool de um slot, as suas próprias Connections PostgreSQL e volumes separados de estado e credenciais. A publicação Drive segue o seu DAG de arquivo.

1. Aplicar os contratos aprovados pelo gestor para o domínio. Configurar a variável de ativação `pdkp_<domain>_runtime` com `environment` e o sinal `paperless_reconcile_enabled`. Ativar só depois de a rede, as identidades e os volumes estarem verificados. O DAG usa os executáveis do runtime aprovado.
2. No volume só de leitura, entregar `policy.json` com `environment` e `policy` e `reader.json` com `environment` e `paperless`. O objeto `paperless` contém `base` e `token`. A tarefa dbt lê apenas a configuração de política e a Connection `pdkp_<domain>_dbt`. A tarefa de inventário usa `pdkp_<domain>_inventory`. Ambas as Connections exigem a base e a identidade do contrato, com PostgreSQL TLS `verify-full`.
3. Comparar a primeira observação completa com as fontes canónicas existentes no domínio. O `dbt build` usa o profile `pdkp`, gerado para a base a partir da respetiva Connection. Os testes comparam o digest e a contagem do inventário e confirmam o domínio e a política correntes. Consultar a saída do dbt e o seu `run_results.json` na pasta privada `dbt/<hash-da-execução>/attempt-*` do volume de estado. O DAG emite o Asset das rotas só depois de confirmar os resultados obrigatórios.
4. No registo do projeto, aprovar uma Connection e schema de referência para o perfil de validação GitOps. Os DAGs invocam o dbt com perfis de execução derivados separadamente de `pdkp_home_dbt` e `pdkp_personal_dbt`.

No ensaio de 14 de dezembro, três bases PostgreSQL descartáveis e uma API simulada cobriram os domínios `home`, `personal` e um inventário vazio. A recolha restaurou os checkpoints, reteve a última revisão perante uma listagem parcial e registou a revogação depois de a leitura individual confirmar a perda de acesso. Os três `dbt build` passaram. Uma alteração artificial ao digest de uma revisão fez falhar `paperless_scan_reconciles` com a contagem de documentos intacta. Um leitor de teste verificou ainda a versão mais recente e o arquivo na API nativa do Paperless 3.4.0 e excluiu um documento com proprietário fora da política.

Num primeiro scan sintético com um checkpoint vazio, uma fonte que já existia no domínio continuou elegível após uma leitura individual, apesar de estar ausente da listagem. A seleção para indexação reutilizou o UUID canónico. Uma fonte sem acesso e uma rota que só existia no catálogo ficaram revogadas após confirmação no Paperless. O scan não leu o ID registado apenas no outro domínio. Repetir o scan antes de aplicar a revogação conservou a mesma decisão.

O executor dbt concluiu sete testes por base em PostgreSQL descartável com TLS `verify-full`. O teste `paperless_scan_expected_scope` rejeitou tanto uma revisão de política mais recente do que o inventário como um recibo da mesma política carregado fora da execução Airflow. Num ensaio Airflow isolado com subprocessos sintéticos, revogar o volume privado de `personal` bloqueou esse DAG com zero eventos de Asset, enquanto `home` terminou com três. Depois de repor a autorização no ensaio, `personal` terminou com três eventos. O OpenLineage local registou os datasets PostgreSQL nas duas bases.

O módulo `pdkp_knowledge.paperless_pages` prepara páginas em memória a partir de uma observação pronta. Para perfis de IA, configurar os tipos Paperless autorizados em `policy.route.document_type_ids` e rever a revisão da política ao alterar a lista. A preparação PDF foi ensaiada com o `pypdf` 6.21.4 usado no percurso de referência. O processo recebe o ficheiro por stdin, com limites de memória, tempo, páginas e saída. O ponto de entrada `enrich_pages.process_source` liga a preparação, a extração tipada, os embeddings e a reverificação da fonte.

Num Paperless 3.4.0 descartável, um documento sintético com duas versões foi preparado a partir do PDF arquivado e do PDF original da segunda versão. O ensaio verificou o checksum e a numeração física. Os testes locais cobriram uma página em branco entre páginas com texto, a recusa de um tipo de documento fora da política e a mudança de permissão entre a leitura e o fim da preparação.

## Canal privado de inferência

Carregar a imagem de inferência verificada da release candidata conforme o [processo de CI/CD](../../docs/CI_CD.md#promover-para-produção). O manifesto `pdkp/candidate/v3` regista o seu ID e a prova `inference-smoke.json` liga-a à imagem da aplicação e à revisão. O build do [Containerfile.inference-airflow](../../deploy/Containerfile.inference-airflow) reutiliza o ambiente Python da aplicação e inclui apenas o supervisor Ollama, o relay e a política dos modelos. Os pesos e o binário Ollama entram nas montagens só de leitura previstas no Compose. Na instalação aprovada do canal privado, usar o ID `inference_image_id` como `KNOWLEDGE_INFERENCE_IMAGE`.

Quando o gestor aprovar o volume e a identidade do worker, juntar `deploy/compose.inference-airflow.yaml` ao Compose de inferência do projeto. Provisionar o volume externo para o UID do relay e o grupo aprovado. O diretório deve deixar o relay escrever e o grupo do worker atravessar. Configurar `PDKP_AIRFLOW_SOCKET_VOLUME`, `PDKP_AIRFLOW_WORKER_UID` e `PDKP_AIRFLOW_SOCKET_GID` com os valores aprovados. Montar o volume só de leitura no worker e usar esse caminho do socket no cliente com o UID revisto do relay. Montar apenas o socket do relay no worker. O socket do Ollama, os modelos e as credenciais ficam nos respetivos containers. O backend Ollama usa a configuração offline existente.

Em 14 de dezembro, três containers descartáveis sem rede completaram um ensaio com Ollama 0.24.0 numa RTX 4060. O backend recebeu os pesos da cópia local de recuperação em modo só de leitura, com os SHA-256 confirmados. O cliente sem GPU obteve uma entidade `home` e dois factos `personal`, com citações da página selecionada e embeddings de 1024 dimensões para os dois chunks de cada fonte sintética. Os testes locais também cobrem UIDs incorretos, ausência de prova GPU, respostas incompletas e revogação depois da inferência. O ensaio repetível está em `tests/integration/test_private_gpu.py` e usa `PDKP_GPU_FIXTURE_SOCKET` e `PDKP_GPU_FIXTURE_RELAY_UID` do ambiente isolado.

A imagem de inferência construída com o lock revisto repetiu o ensaio dos dois domínios. O build confirmou a ausência do SDK legado e a inspeção encontrou apenas o supervisor, o relay e a política dos modelos no código da aplicação. Os dois manifestos e os sete ficheiros associados aos modelos passaram a verificação de SHA-256 antes de serem montados em modo só de leitura. O worker autorizado recebeu prova de memória GPU para as extrações e os embeddings. Um segundo cliente com acesso ao ficheiro do socket, mas com um UID diferente, recebeu `403`.

## Entrega dos candidatos ao índice

O módulo `pipelines.paperless_index` recebe os IDs de carga do inventário validados pelo dbt, o ID Paperless, o UUID canónico da fonte e o nonce de reindexação, quando existe. Pedir ao gestor uma Connection TLS de escrita por domínio para `pdkp_index_raw`, com leitura da vista `pdkp_models.paperless_current_routes`. A Connection dbt do domínio precisa de leitura do novo schema raw. O diretório de trabalho é privado e guarda os pacotes dlt pendentes. A identidade de entrega usa o carregamento da última alteração do documento para evitar repetir a inferência a cada observação.

O módulo `pdkp_knowledge.index_selection` lê `paperless_current_scan` para confirmar a carga validada, mesmo com inventário vazio. A seleção consulta as fontes e recibos do domínio e os marcadores do catálogo. Reutiliza o UUID de uma fonte existente e inclui trabalhos pendentes de publicação ou revogação. A lista contém identificadores internos do Paperless e deve permanecer no worker autorizado.

Os DAGs `pdkp.home.index_paperless` e `pdkp.personal.index_paperless` recebem o evento de rotas do reconciliador do mesmo domínio. A preparação confirma a carga na base, aplica as revogações e grava as referências privadas no volume do domínio. O Airflow mapeia a preparação dlt, o teste dbt e a publicação para cada referência. Os XComs contêm apenas referências aleatórias e recibos de carga. A seleção de cada execução respeita `max_index_documents` e volta a considerar os restantes documentos na observação seguinte.

Autorizar os recursos dos DAGs no gestor antes de definir `paperless_index_enabled` no perfil de ativação de cada domínio. O perfil indica `environment`, `gpu_relay_uid` e `max_index_documents`. A preparação do índice e do PDF usam o Python dlt aprovado. O volume de credenciais do domínio entrega também `index_policy.json` com a política de páginas revista.

`stage_timeout_seconds` em `index_policy.json` ajusta o orçamento da preparação até 10800 segundos. A leitura do PDF e cada chamada ao relay mantêm os seus próprios limites. Para uma extração integral, omitir `extraction_pages` em `page_policy`. O log Airflow apresenta contagens de janelas processadas e recuperadas. As respostas validadas ficam em `dlt/inference/<delivery_key>` dentro do volume privado do domínio. A retoma reutiliza a resposta quando o pedido e a prova de modelo/GPU coincidem. Uma revisão diferente ou um novo pedido explícito de reindexação produz outra entrega. O período de retenção deste estado privado segue a política do volume aprovada com o gestor.

O ensaio com texto sintético de 83 páginas produziu 144 janelas. Uma interrupção ao fim de 72 extrações e outra após o primeiro lote de embeddings preservaram o trabalho validado no relay simulado. Num PostgreSQL com TLS e dbt descartáveis, um scan mais recente da mesma revisão terminou durante a inferência. O evento seguinte validou e publicou o candidato já carregado sem repetir a inferência. Ainda falta repetir o percurso integral com o documento autorizado em produção.

Depois de confirmar a carga, passar os recibos devolvidos pelo módulo para `index_receipts` no executor dbt, juntamente com os mesmos IDs de carga do inventário validados pelo DAG. A vista `pdkp_models.paperless_index_deliveries` expõe os candidatos completos associados à revisão corrente. O módulo `pdkp_knowledge.index_activation` publica o recibo validado e confirma novamente a autorização no Paperless. Na operação `revoke`, exige uma revogação da observação corrente e verifica que a autorização continua retirada.

No ensaio de 14 de dezembro, PostgreSQL descartável com TLS `verify-full` confirmou dois domínios com identidades distintas, sem acesso cruzado às entregas. O dbt excluiu uma carga incompleta e um registo com citação alterada. A revogação escondeu as projeções e a reautorização gerou uma nova entrega. Recriar o diretório do worker depois do commit conservou o recibo. Uma resposta perdida depois do commit e uma interrupção antes da carga também foram recuperadas sem repetir a inferência simulada.

No ensaio Airflow 3.4.1 com subprocessos sintéticos, um evento do reconciliador `home` alimentou duas entregas mapeadas. A publicação com validação bem-sucedida avançou e a outra ficou bloqueada pela falha de qualidade. O transporte OpenLineage local registou os datasets de candidatos, entregas validadas, publicações e rotas do catálogo. No ensaio separado em PostgreSQL TLS, repetir a preparação preservou a referência de trabalho e uma mudança da política de páginas invalidou a referência anterior.

## Ativação e revisão

Aplicar as migrações em `db/control` e `db/index` às bases correspondentes e conceder os privilégios revistos. A identidade de ativação do catálogo lê `domains`, atualiza `document_routes` e escreve em `audit_events` para o domínio atribuído. A identidade de ativação do domínio lê as projeções dbt, pode atualizar as fontes canónicas e insere recibos e gerações na base desse domínio. A identidade da aplicação lê as vistas atuais e escreve somente as decisões humanas e as ligações autorizadas aos inventários no âmbito desta etapa. Os DAGs pedem identidades separadas por domínio para a carga dlt, o dbt e a publicação. O gestor ainda tem de aprovar as identidades, o runtime e a ligação ao relay antes da ativação.

Um catálogo ainda pendente mantém a nova geração fora do REST e MCP. Para recuperar de uma falha depois do commit do domínio, executar de novo a ativação com o mesmo recibo e a rota dbt corrente. As interfaces de revisão das novas gerações recebem `index_batch_id`. Uma revisão associada a um recibo antigo permanece no histórico.

## Preservar revisões humanas no corte

Depois de aplicar as migrações e fechar a admissão de publicações e revisões antigas, arquivar as decisões antes de publicar o primeiro índice de cada domínio. Usar a identidade de migração do domínio e um leitor Paperless autorizado. O JSON privado contém `policy`, `paperless`, `database`, `control_database`, `control_database_name` e a confirmação `quiesced`. A ferramenta trabalha apenas nas bases e no Paperless.

```sh
PYTHONPATH=airflow/dlt:airflow/scripts "$PDKP_INDEX_PYTHON" -B -m pdkp_knowledge.archive_reviews \
  < "$PDKP_REVIEW_ARCHIVE_INPUT"
```

A captura preserva a decisão, o autor, a data e as referências originais mesmo quando já não consegue recuperar a janela revista. A primeira publicação do índice pode transportar a decisão mais recente de cada registo quando houver uma correspondência única na mesma fonte, versão, metadados, política, página, excerto, janela e valores documentais. As decisões da nova geração registadas por um revisor mantêm a sua prioridade. Conceder à identidade de publicação `SELECT` sobre `ingestion.documentary_review_history`, `SELECT` e `INSERT` sobre `ingestion.index_documentary_reviews` e `EXECUTE` sobre `ingestion.carry_documentary_reviews(uuid)`.

Confirmar a contagem com a identidade de migração de cada domínio. O histórico inclui também revisões ultrapassadas. Antes de retirar a integração anterior, reconciliar os casos atuais sem correspondência e entregar as divergências à revisão humana com acesso ao documento. Retirar a ferramenta de captura das árvores suportadas após verificar esta migração de dados. A publicação normal consulta o histórico neutro.

```sql
with latest as (
    select distinct on (h.origin_key) h.*
    from ingestion.documentary_review_history h
    order by h.origin_key, h.created_at desc, h.id desc
)
select (select count(*) from ingestion.documentary_review_history) as archived,
       count(*) filter (where h.paperless_version_id is not null) as latest_with_verified_evidence,
       count(*) filter (where exists (
           select 1 from ingestion.index_documentary_reviews r where r.history_id = h.id
       )) as latest_carried
from latest h;
```

No ensaio local em PostgreSQL TLS, uma confirmação `home` foi recuperada com o autor e a data originais. A revisão anterior do mesmo registo e a decisão sobre um excerto diferente ficaram no histórico. Em `personal`, o REST mostrou a confirmação preservada e uma extração de outra revisão do documento ficou fora da geração ativa. A leitura MCP continuou sujeita à autorização ao vivo.

No ensaio de 14 de dezembro, PostgreSQL TLS com pgvector e identidades distintas no catálogo e no domínio recuperou de uma falha depois do commit da geração. A repetição reutilizou o recibo e um pedido de reindexação antigo foi rejeitado. No REST e no MCP stdio em loopback, as fontes sintéticas de `home` e `personal` só apareceram na geração ativa. A revisão exigiu o identificador certo e o REST e MCP ocultaram a fonte após a retirada do acesso no Paperless.

## Backup e restauro da aplicação Airflow

O backup lógico do cluster em postgres-ops protege as bases e os objetos do cluster segundo a política própria. A captura coordenada do PDKP reúne os dumps do Paperless, catálogo, `home`, `personal`, inventário Drive e registo de publicação Drive. Quando os dois últimos usam a mesma base, o manifesto aponta para a mesma identidade de backup e o pacote guarda um único dump. O arquivo inclui a configuração, os quatro volumes de documentos do Paperless, o broker Valkey e os cinco volumes de trabalho Airflow. Os schemas raw preservam os checkpoints confirmados no PostgreSQL. Os volumes preservam os pacotes dlt e ficheiros de trabalho locais. O registo de publicação conserva a reconciliação de pedidos Paperless pendentes. [Coordenação com postgres-ops](https://github.com/PedroMglo/postgres-ops/issues/1)

Provisionar no postgres-ops um login dedicado à captura, com HBA e TLS limitados às bases PDKP aprovadas e ao executor de backup. Aplicar `airflow/scripts/sql/005_backup_capture_grants.sql` em cada base com as variáveis psql `backup_database`, `backup_role` e `object_owners`. A última é um array JSON com os proprietários autorizados a criar objetos, incluindo as identidades dlt relevantes. Repetir a revisão ao introduzir schemas ou proprietários. O login de captura usa `SELECT` para o dump, `MAINTAIN` para os locks `SHARE` e `BYPASSRLS` para captar também as linhas que os leitores da aplicação não veem. A restauração usa a identidade administrativa do cluster isolado. [Privilégios de LOCK](https://www.postgresql.org/docs/18/sql-lock.html) · [Segurança por linha no pg_dump](https://www.postgresql.org/docs/18/app-pgdump.html)

Antes de capturar, abrir a janela do PDKP com a ação `enter` de `scripts/project_maintenance.py` no Airflow-Management. Usar `--environment dev` ou `prd`, `--release` com o SHA efetivo e `--operation-id` com o identificador da operação. O gestor verifica a drenagem dos DAGs. Confirmar a drenagem de uploads e OCR. Suspender as escritas REST/MCP, alterações de schema e manutenção que atualize as bases ou os volumes. Parar primeiro o Paperless e por fim o seu broker de forma graciosa. Confirmar que os volumes correspondem ao release e ao ambiente em manutenção.

O comando de captura toma locks PostgreSQL sobre as tabelas da aplicação e aborta se uma escrita ativa os impedir. A opção `--quiesced` confirma a manutenção dos serviços verificada pelo operador. A captura confirma a mesma janela Airflow antes de começar e antes de publicar o arquivo e grava a identidade no recibo cifrado. Voltar a ligar a aplicação e verificar a disponibilidade antes de chamar `leave` com os mesmos argumentos. A execução agendada da rotina completa e o ensaio com dados autorizados continuam pendentes.

Para executar a sequência pelo anfitrião de operações autorizado, acrescentar ao manifesto `services` com quatro entradas `broker`, `paperless`, `api` e `mcp`. Cada entrada indica o `name` do container, o `project` Compose e o `image_id` local completo. Os quatro serviços precisam dos healthchecks do deployment. Os diretórios Paperless, Valkey e Airflow no manifesto devem corresponder aos `Source` que o Docker apresenta nos containers do ambiente aprovado. O ciclo cruza os contratos de volume no recibo do gestor com a configuração Compose gerada, a imagem do worker e as montagens efetivas antes de parar os serviços e volta a conferi-los antes de publicar o arquivo. Quando o executor não consegue ler diretamente um destes volumes, o ciclo usa `docker cp` sobre o container e a montagem verificados dentro da janela de manutenção. Nesse caso, reservar também espaço temporário para a cópia privada. [Cópia a partir de containers Docker](https://docs.docker.com/reference/cli/docker/container/cp/)

```sh
python -m scripts.airflow_recovery cycle "$PDKP_RECOVERY_MANIFEST" "$PDKP_BACKUP_DIR" \
  --key "$PDKP_RECOVERY_KEY" --journal "$PDKP_BACKUP_JOURNAL"
```

O ciclo cria a janela Airflow, suspende os serviços REST e MCP, confirma a drenagem do Paperless e volta a verificar a fila depois de parar o Paperless. Captura com o broker parado. Na retoma, inicia o broker antes do Paperless, verifica os healthchecks e só então repõe as pausas dos DAGs. A cópia independente corre depois da retoma. O journal deve ficar no diretório privado do operador. Se houver uma interrupção, executar `python -m scripts.airflow_recovery resume "$PDKP_RECOVERY_MANIFEST" --journal "$PDKP_BACKUP_JOURNAL"` com o manifesto original.

Para copiar o arquivo exato do ciclo, usar o journal do mesmo executor. O comando verifica o nome e o SHA-256 registados antes de publicar a cópia.

```sh
PYTHONPATH="$PDKP_CHECKOUT/src" storage-governance external-run -- \
  "$PDKP_RECOVERY_PYTHON" "$PDKP_CHECKOUT/scripts/airflow_recovery.py" \
  copy-cycle "$PDKP_BACKUP_JOURNAL" "$PDKP_BACKUP_DIR" "$PDKP_OFFSITE_MOUNT" \
  --filesystem-uuid "$PDKP_OFFSITE_UUID" --project-directory "$PDKP_OFFSITE_PROJECT_DIRECTORY"
```

As fontes em `deploy/systemd/` fornecem `pdkp-backup.service` e `pdkp-recovery.service`. A integração no anfitrião pertence a sysworkspace e reutiliza o timer e o serviço de alerta depois de validar a rotina e o destino independente aprovados. Preparar o `airflow-backup.env` privado com o manifesto, o diretório de saída, o journal, o caminho da chave, o mountpoint, o UUID e `PDKP_OFFSITE_PROJECT_DIRECTORY=personal-document-knowledge-platform/backups` para usar o diretório de backups registado do PDKP. O ficheiro também fornece as variáveis de DSN. O serviço de recuperação verifica o journal antes de cada disparo. A cópia arranca após o ciclo repor a aplicação e grava o recibo no mesmo journal sob o lock da operação. Se o destino independente estiver indisponível, a captura local fica registada com o seu SHA-256 para a próxima cópia. A agenda pode continuar a capturar localmente. Quando o destino regressar, `copy-cycle` verifica a captura mais recente e retoma as cópias anteriores pendentes. Reservar cada arquivo pendente até confirmar a cópia. `make production-status` consulta o journal `local/production/airflow-backup.json`, o recibo efetivo do gestor e a saúde local. Para outros caminhos, passar `--backup-journal` e `--deployment-receipt` a `python -m scripts.production_status`.

Preparar um manifesto JSON privado com `release`, `databases`, `files` e `maintenance`. Em `maintenance`, indicar os paths absolutos `manager_checkout` e `manager_python`, o `environment` e o `operation_id` da janela em uso. As chaves de `databases` são `control`, `paperless`, `drive_raw`, `drive_archive`, `home` e `personal`. Os valores são os nomes das variáveis de ambiente com as DSNs de backup já provisionadas. `files` indica os diretórios absolutos da tabela abaixo. Preparar a configuração da aplicação com `domains.yaml`, `paperless.compose.private.env` e o recibo `airflow-deployment.json` com `project_id` e `commit_sha`. Usar as referências de custódia para as credenciais do gestor e a chave de recuperação. Os temporários privados podem ocupar várias vezes o tamanho do pacote cifrado durante a verificação.

| Chave em `files` | Conteúdo |
|---|---|
| `configuration` | Configuração preparada e recibo GitOps do PDKP |
| `paperless_media`, `paperless_data`, `paperless_consume`, `paperless_export` | Diretórios do Paperless |
| `paperless_broker` | Volume `valkey_data` do broker Paperless, incluindo o manifesto AOF e os segmentos |
| `airflow_drive_state` | Volume aprovado pelo contrato `pdkp_intake_state` |
| `airflow_home_reconcile_state`, `airflow_home_index_state` | Volumes dos contratos `pdkp_home_reconcile_state` e `pdkp_home_index_state` |
| `airflow_personal_reconcile_state`, `airflow_personal_index_state` | Volumes dos contratos `pdkp_personal_reconcile_state` e `pdkp_personal_index_state` |

```sh
python -m scripts.airflow_recovery capture "$PDKP_RECOVERY_MANIFEST" "$PDKP_BACKUP_DIR" \
  --key "$PDKP_RECOVERY_KEY" --quiesced
PYTHONPATH="$PDKP_CHECKOUT/src" storage-governance external-run -- \
  "$PDKP_RECOVERY_PYTHON" "$PDKP_CHECKOUT/scripts/airflow_recovery.py" \
  copy-offsite "$PDKP_ARCHIVE" "$PDKP_OFFSITE_MOUNT" \
  --filesystem-uuid "$PDKP_OFFSITE_UUID" --project-directory "$PDKP_OFFSITE_PROJECT_DIRECTORY"
```

O primeiro comando só publica depois de autenticar e verificar o arquivo. O segundo confirma o UUID do filesystem aprovado e publica a cópia cifrada após comparar o SHA-256. Guardar o recibo da cópia com o UUID e o SHA-256. A chave fica em custódia separada. Validar o recibo de cópia independente e o restauro antes de avançar com o corte. O comando de cópia recusa um destino sobre o mesmo filesystem.

Para o ensaio de restauro, provisionar um cluster isolado com as extensões e identidades revistas do postgres-ops. Obter o identificador desse cluster com `SELECT system_identifier FROM pg_catalog.pg_control_system()`. Usar o identificador como `PDKP_TARGET_CLUSTER` e a release do arquivo como `PDKP_RELEASE`. O restauro mantém os nomes das bases, de modo que os bindings do dlt possam ser reavaliados. O `pg_restore --create` aplica os donos, grants e configuração do dump a cada base nova. Aprovisionar as roles e confirmar os grants antes de ligar qualquer aplicação.

Apontar `PDKP_OFFSITE_ARCHIVE` para a cópia no volume independente. Usar o SHA-256 do recibo dessa cópia em `PDKP_OFFSITE_SHA256` e o ambiente capturado em `PDKP_CAPTURE_ENVIRONMENT`. O restauro confirma o SHA-256 dos bytes autenticados e a identidade do ambiente antes de criar bases. Guardar o recibo que regista o SHA-256, a release e o identificador do cluster isolado.

```sh
python -m scripts.airflow_recovery restore "$PDKP_OFFSITE_ARCHIVE" "$PDKP_RESTORED_FILES" \
  --key "$PDKP_RECOVERY_KEY" --admin-dsn-env PDKP_RESTORE_ADMIN_DSN \
  --target-cluster "$PDKP_TARGET_CLUSTER" --release "$PDKP_RELEASE" \
  --expected-sha256 "$PDKP_OFFSITE_SHA256" --environment "$PDKP_CAPTURE_ENVIRONMENT"
```

Para arrancar o Paperless isolado, usar `deploy/compose.restore.yaml` seguido de `deploy/compose.restore-airflow.yaml` e apontar `RESTORE_FILES` para a extração verificada. Para voltar a processar Google Sheets, juntar `deploy/compose.office.yaml` com as imagens revistas em `config/office-images.example.env`. A composição mantém Tika e Gotenberg na rede interna do restauro. Usar o UID e o GID do dono dos ficheiros em `RESTORE_FILE_OWNER`. O broker carrega o AOF e recusa segmentos truncados. Arquivos v1 geram um broker vazio e recuperam o estado dlt a partir dos checkpoints confirmados no PostgreSQL.

Verificar documentos e originais no Paperless isolado, o domínio e os acessos REST/MCP, os recibos Drive e a retoma dlt a partir dos volumes restaurados. Usar bindings de teste autorizados ao executar os DAGs restaurados. O backup do postgres-ops cobre o cluster. Para este release, confirmar com o gestor o procedimento autorizado de captura e restauro da configuração, do histórico de execuções Airflow e do catálogo Marquez. Registar o recibo de cada componente no ensaio final.

No ensaio local com dois clusters PostgreSQL descartáveis, a captura recusou uma escrita em curso e uma alteração aos ficheiros durante a janela. A cópia para um segundo filesystem conservou o SHA-256 e foi reutilizada na repetição do comando. Um restauro declarado como PROD recusou o arquivo DEV autenticado antes de publicar os ficheiros ou criar bases. O restauro do arquivo DEV no cluster isolado conservou a autorização de ligação à base de `home` e a recusa em `personal` para a mesma identidade de leitura. O dlt retomou os inventários Drive, `home` e `personal` em diretórios novos. O publicador reconciliou um upload Drive já aceite pela API simulada sem enviar o documento de novo.

Ao repetir o ensaio com o login dedicado, o dump recuperou uma linha protegida por RLS que o leitor do domínio continuou sem ver. O restauro incluiu uma tabela e um objeto grande criados depois da configuração dos grants. O PostgreSQL recusou ao login de captura escritas na tabela Paperless, criação de tabelas e remoção do objeto grande.

No ensaio com duas instâncias reais descartáveis do Paperless 3.4.0, a segunda arrancou com o utilizador PostgreSQL original e recuperou as identidades da aplicação, o texto extraído, o PDF original e o mesmo SHA-256 do PDF arquivado. Pela API, o documento continuou visível ao leitor autorizado e o outro leitor recebeu `403` no download. O broker restaurado disponibilizou a entrada pendente do ensaio, e o dlt retomou a partir dos diretórios restaurados.

O ensaio do ciclo completo usou Paperless 3.4.0, Valkey com AOF, dois clusters PostgreSQL 18 descartáveis e cinco volumes Docker num worker isolado. O recibo do gestor, a janela Airflow e os serviços REST/MCP eram sintéticos. O ciclo conferiu as montagens do worker, copiou os cinco volumes com `docker cp`, confirmou o arquivo cifrado e voltou a colocar os serviços em estado saudável antes de libertar a janela. Os diretórios temporários da captura foram removidos.

O restauro usou uma cópia com o mesmo SHA-256 num segundo sistema de ficheiros e recuperou a base com o dono original, as marcas dos cinco volumes e a chave guardada no AOF do Valkey. O Paperless restaurado devolveu o mesmo original, PDF/A e texto extraído à conta autorizada. A conta sem acesso continuou sem ver o documento e recebeu `403` no download. Os testes de falha cobrem uma fila que recebe trabalho durante a drenagem, uma paragem com resposta perdida e a substituição de um container no meio da janela.

O ensaio com a API nativa Airflow confirmou a pausa por projeto, a deteção de um disparo manual tardio e a reposição das pausas anteriores. Um ensaio separado de captura recusou publicar quando o identificador da janela mudou. A cópia para o destino independente aprovado e o restauro com dados autorizados de PROD continuam pendentes.

No ensaio integrado do Drive, o gestor confirmou a janela de manutenção pela API do Airflow depois de o Paperless aceitar uma versão cuja resposta se perdeu. A captura cifrada guardou cinco bases e os volumes da aplicação com o recibo Drive ainda pendente. Uma cópia verificada num segundo sistema de ficheiros alimentou o restauro num cluster PostgreSQL com outro identificador. O Valkey restaurado devolveu a chave de teste gravada no AOF. O Paperless restaurado serviu os dois originais com os SHA-256 esperados e continuou a omitir o documento para a conta sem acesso.

O Airflow de destino arrancou com metastore próprio e o volume dlt restaurado. A primeira execução agendada confirmou o recibo pendente a partir da tarefa Paperless restaurada. O inventário manteve os carregamentos anteriores, sem novos downloads do Drive nem uploads para o Paperless. O ambiente estava isolado e os documentos eram sintéticos.

Num ensaio separado, o Airflow 3.4.1 e o Marquez 0.50.0 de origem foram parados depois de pausar e drenar os cinco DAGs. Uma cópia cifrada e verificada em outro sistema de ficheiros alimentou o restauro do metastore e do catálogo num cluster PostgreSQL 18 distinto. Pelas APIs restauradas, o coletor voltou a obter os IDs, estados e versões das dez execuções, incluindo uma falha controlada, os dois eventos de origem dos Assets e o lineage dos cinco DAGs e 14 tarefas selecionadas. O agendador restaurado manteve os cinco DAGs pausados durante um ciclo completo da agenda de teste. Os dados e a configuração eram sintéticos. O procedimento para o ambiente efetivo continua sujeito à aprovação do gestor.

## Corte para Airflow e retirada

Construir a imagem candidata da API e do MCP com [Containerfile.knowledge-airflow](../../deploy/Containerfile.knowledge-airflow). O lock é exportado com `uv export --locked --offline --extra embeddings --no-dev --no-emit-project --format requirements.txt --output-file deploy/requirements.knowledge-airflow.txt`. A imagem usa o ponto de entrada `knowledge.serving` e a [composição Airflow](../../deploy/compose.knowledge-airflow.yaml) contém os dois serviços HTTP. A API só apresenta fontes com uma geração ativa associada tanto à rota como ao documento do domínio. O MCP usa a API para manter as mesmas regras de autorização.

A lista de ficheiros da imagem é explícita em [Containerfile.knowledge-airflow.dockerignore](../../deploy/Containerfile.knowledge-airflow.dockerignore). O teste de CI abre a imagem construída com rede desativada e confirma os diretórios da aplicação e da interface, a ausência do SDK e a indisponibilidade dos módulos do orquestrador anterior e das ferramentas de operação. Depois usa a mesma imagem no ensaio REST e MCP. As imagens dos workers Airflow e do serviço de inferência têm contratos de build próprios. [Contexto de build Docker](https://docs.docker.com/build/concepts/context/)

Na API Airflow, uma revisão documental de `home` usa o `index_batch_id` da geração apresentada pelo serviço. O esquema OpenAPI publica esse campo como obrigatório. A imagem exclui o módulo de consultas, decisões e estados da versão anterior. A verificação da imagem confirma a ausência do módulo e verifica o contrato de revisão servido pela API.

Depois das migrações `db/index`, aplicar [006_knowledge_runtime_grants.sql](../scripts/sql/006_knowledge_runtime_grants.sql) com `domain_database` e `runtime_role` em cada base de domínio. O script acrescenta leitura das gerações e a possibilidade de inserir decisões humanas. As permissões das rotinas de ingestão e ativação pertencem às identidades Airflow. Usar a composição candidata na janela autorizada, depois de drenar o reconciliador e reconciliar os documentos e decisões. Registar o ID da imagem aprovada e o resultado dos testes REST e MCP.

A imagem de ensaio `sha256:46fb0ba607263e4d272dff035223a4014d94cbba3294b4d857e2124f183010f1` passou os testes REST e MCP em PostgreSQL 18 descartável. As contas da aplicação pesquisaram e leram excertos e registaram decisões em `home` e `personal` com acesso restrito às vistas e tabelas de gerações Airflow. O ensaio repetiu a captura de proveniência dos dois factos adotados de `home` e conservou as duas referências. A API e o MCP respeitaram a revogação no Paperless simulado. No inventário, a revogação ocultou o facto que dependia do documento e conservou o facto registado manualmente.

Usar [promote_airflow_application.py](../../scripts/promote_airflow_application.py) para trocar a API e o MCP entre releases Airflow numa janela ativa do gestor para `pdkp` em `prd`. O manifesto privado inclui `release`, `image` com o ID Docker imutável, `candidate_directory` com a diretoria absoluta do artefacto CI Airflow, `maintenance` com a referência à janela e `backup_journal` com o caminho absoluto do journal do backup Airflow. A imagem aprovada tem a etiqueta OCI `org.opencontainers.image.revision` com o SHA publicado. O comando confere a revisão, o ID da imagem, o lock do backup e os serviços ativos no projeto Compose. Guardar o journal numa diretoria privada. Para repor a release Airflow anterior, executar `rollback` com o mesmo manifesto e journal numa janela válida. Confirmar depois o REST e o MCP com as identidades autorizadas. `SERVICES_HEALTHY` regista os healthchecks e a imagem carregada.

```sh
"$PDKP_APP_PYTHON" -B -m scripts.promote_airflow_application apply \
  "$PDKP_APP_CUTOVER_MANIFEST" "$PDKP_APP_CUTOVER_JOURNAL"
```

No ensaio com Docker Compose, a primeira imagem arrancou os dois serviços num projeto descartável. Após uma falha provocada depois de a segunda imagem arrancar, a reposição recuperou os dois serviços saudáveis com o ID da primeira imagem. A promoção seguinte instalou a segunda imagem.

1. Depois de validar DEV, instalar o bundle aprovado em PROD com os DAGs em pausa. Confirmar os cinco IDs e o SHA do recibo GitOps. Guardar a referência para o release que pode ser reposto e os identificadores dos recursos efetivamente verificados.
2. Na janela autorizada, fechar a admissão e drenar os escritores atuais do PDKP. Capturar o inventário de referência descrito abaixo antes de ativar os novos escritores. Reconciliar cada publicação pendente com a revisão e o resultado no Paperless. Arquivar as revisões humanas dos dois domínios e comparar as contagens com as decisões de origem. Em `home`, executar [007_home_fact_provenance.sql](../scripts/sql/007_home_fact_provenance.sql) com `home_database` igual à base aprovada. Conferir `proposal_backed_facts` e `preserved_provenance`. A consulta Airflow dos factos adotados confirma a referência preservada, a revisão da fonte e a geração autorizada. As tabelas antigas permanecem disponíveis para auditoria até à retirada.
3. Executar a captura e o restauro isolado descritos acima, com cópia independente e a retoma dos checkpoints confirmada. Antes de retirar a agenda antiga, confirmar a primeira captura agendada pelo mecanismo aprovado em coordenação com postgres-ops e o gestor.
4. Ativar os DAGs, confirmar as primeiras gerações e trocar a API e o MCP numa janela de manutenção do projeto. O estado administrativo passa a apresentar o último scan confirmado para a política atual de cada domínio a que o operador tem acesso. Consultar tarefas e falhas no Airflow. O pedido administrativo de reindexação guarda o nonce e fica elegível na próxima reconciliação Airflow. A reconciliação normal corre por agenda. O webhook opcional do Paperless continua sem ligação validada em produção. Guardar os IDs das execuções, dos carregamentos e dos eventos no Marquez. Comparar IDs/revisões/hashes e ACL do arquivo, inventários e gerações ativas de ambos os domínios. Incluir no primeiro scan as fontes já registadas que deixaram de estar visíveis e as rotas do catálogo que ficaram pendentes sem uma fonte canónica. Confirmar que uma repetição reutiliza os recibos, que a revogação se reflete no REST e no MCP e que nenhum domínio recebe resultados do outro.
5. Comparar o inventário de referência com a primeira geração verificada dos dois domínios. Assim que os recibos de PROD, a paridade e o restauro estiverem confirmados, avisar o proprietário antes de retirar a PIF do PDKP. Usar a lista concreta de integrações aprovada na issue [PDKP #2](https://github.com/PedroMglo/personal-document-knowledge-platform/issues/2). Coordenar os recursos do gestor em [Airflow-Management #20](https://github.com/PedroMglo/Airflow-Management/issues/20). Preservar os originais, o histórico Git e os recibos de auditoria.
6. Fechar a migração após confirmar o SHA publicado do PDKP sem dependências nem componentes executáveis PIF. Incluir na verificação a CLI, os builds, o CI, o deployment, o backup e as unidades do anfitrião no âmbito do PDKP. Registar o recibo GitOps que liga esse SHA aos DAGs ativos de PROD.

### Auditar a release depois da retirada

Executar o [inventário de retirada](../../scripts/audit_airflow_retirement.py) sobre a árvore exportada do SHA publicado e sobre cada árvore de distribuição suportada com as definições de build Airflow. A análise inclui executáveis sem extensão, Dockerfiles, dependências e pontos de entrada dentro dos wheels. Guardar o identificador da release e o relatório JSON, que contém os caminhos e as linhas das referências, além do SHA-256 do inventário. O código de saída é `0` se `references` estiver vazio, `1` se houver referências e `2` se a análise não terminar. Rever também as migrações e ferramentas assinaladas em `retirement_procedures` e conservar o resultado da revisão no recibo de fecho.

```sh
"$PDKP_APP_PYTHON" -B -m scripts.audit_airflow_retirement "$PDKP_EXPORTED_TREE"
```

Inspecionar as imagens efetivamente instaladas da API, MCP e workers do projeto. Conferir os pontos de entrada, os pacotes instalados, os módulos importáveis e os ficheiros estáticos servidos. Confirmar no anfitrião quais são as unidades instaladas, ativas e agendadas. Juntar estas observações ao SHA efetivo e aos IDs dos DAGs no recibo de PROD.

### Reconciliar os recibos antes da retirada

Executar o [relatório de corte](../../scripts/airflow_cutover_report.py) depois das migrações para Airflow e antes da remoção das tabelas antigas. O manifesto privado indica o `release` que será instalado e um objeto `databases` com `control`, `home` e `personal` a apontar para os nomes das variáveis de DSN. Usar identidades de auditoria aprovadas, com leitura integral das tabelas abrangidas em cada base. O relatório recusa leituras filtradas por RLS. Executar cada recolha numa janela sem escritores ou sobre uma cópia consistente. Cada ligação abre uma transação local só de leitura e os três snapshots são independentes.

```sh
"$PDKP_APP_PYTHON" -B -m scripts.airflow_cutover_report \
  "$PDKP_CUTOVER_MANIFEST" "$PDKP_CUTOVER_BASELINE"
"$PDKP_APP_PYTHON" -B -m scripts.airflow_cutover_report \
  "$PDKP_CUTOVER_MANIFEST" "$PDKP_CUTOVER_COMPARISON" --baseline "$PDKP_CUTOVER_BASELINE"
```

Executar o primeiro comando com os escritores anteriores drenados. Executar o segundo depois de confirmar a primeira reconciliação Airflow de ambos os domínios e de suspender novamente as escritas durante a observação. O relatório privado contém as referências dos despachos e recibos, o estado das rotas e os identificadores das gerações. O terminal recebe contagens e o SHA-256 do relatório. Guardar os relatórios no local privado aprovado junto da evidência de corte.

O campo `retirement_catalogue` lista, por base, os objetos antigos esperados, a sua presença, os objetos que deles dependem e os privilégios diretos dos objetos inventariados. Em `home`, preservar a ligação entre `core.facts` e as propostas adotadas enquanto se valida a proveniência em `core.fact_source_provenance`. Rever as vistas de compatibilidade `documents.readable_chunks` e `search.readable_embeddings` e as dependências que o catálogo encontrar sobre elas. As vistas usadas pelo Airflow têm os nomes `documents.airflow_chunks` e `search.airflow_embeddings`. Completar a revisão com as roles herdadas, os consumidores externos e o SQL executado dentro das rotinas. [Registo de dependências no PostgreSQL 18](https://www.postgresql.org/docs/18/ddl-depend.html)

Para a comparação em PROD, acrescentar `--production-evidence "$PROD_EVIDENCE_OUTPUT"`, `--deployment-receipt "$PROD_DEPLOYMENT_RECEIPT"` e `--drive-audit "$PDKP_DRIVE_AUDIT_OUTPUT"` aos argumentos do relatório. No manifesto privado, incluir `approved_drive_folder_id` e `approved_sources` com uma entrada `home` e outra `personal`. Cada entrada indica o `paperless_id` e o `paperless_version_id` autorizados para o ensaio. A comparação exige que a auditoria Drive confirme a pasta aprovada e o mesmo DagRun de PROD. Exige também que os dois lotes estejam ativos, correspondam ao evento do Airflow e pertençam às cargas confirmadas de dlt do DagRun selecionado. A retirada em PROD exige esta comparação aprovada e volta a verificar os ponteiros ativos do catálogo.

`generation_matches` exige a observação dbt corrente, a rota ativa, a publicação Airflow da revisão de referência e as contagens publicadas de chunks e registos documentais. `revocation_recorded` exige uma observação corrente de revogação e o fecho da rota e da fonte registadas. Resolver os restantes estados com evidência do Paperless, incluindo mudanças legítimas na revisão de metadados. Uma alteração num digest de `legacy_unchanged` indica atividade ou alterações a investigar. Rever também as execuções legadas sem fonte ou sem despacho registado e confirmar a drenagem externa com os recibos operacionais. Confirmar separadamente ACL no Paperless, revogação em REST e MCP, lineage no Marquez e restauro da cópia independente. Retirar a ferramenta de recolha das árvores suportadas após preservar o relatório e fechar a reconciliação.

Na janela autorizada, usar [airflow_archive_control.py](../../scripts/airflow_archive_control.py) para arquivar os despachos, a fila e o histórico de reconciliações do catálogo. O manifesto privado inclui `release`, `maintenance`, `control_dsn_env`, `backup_role`, `runtime_role` e o `comparison_sha256` do relatório revisto. Rever e aceitar os casos `revision_requires_review` antes de fixar esse SHA-256. A operação bloqueia as tabelas durante a comparação integral e guarda o recibo em `knowledge_history.catalogue_retirement`. As rotas, a auditoria partilhada e os avisos do Paperless continuam no catálogo ativo. Confirmar a captura e o restauro do arquivo na janela aprovada. [ALTER TABLE no PostgreSQL 18](https://www.postgresql.org/docs/18/sql-altertable.html)

O relatório lista as reconciliações que ainda constam como `running` em `running_reconciliations`. Confirmar a drenagem dos executores antigos e rever cada execução antes de arquivar. Quando o operador confirmar uma interrupção, declarar no manifesto privado `reviewed_interrupted_reconciliations` com o ID e a justificação verificada de cada registo. O arquivo exige o conjunto exato dos IDs do relatório e conserva cada linha com o estado original. A decisão fica no recibo do arquivo.

```sh
"$PDKP_APP_PYTHON" -B -m scripts.airflow_archive_control \
  "$PDKP_CATALOGUE_ARCHIVE_MANIFEST" "$PDKP_CUTOVER_COMPARISON"
```

Na janela autorizada de retirada, depois do aviso ao proprietário e de fechar a reconciliação, usar [008_home_archive_proposals.sql](../scripts/sql/008_home_archive_proposals.sql) com `home_database`, `backup_role` e `runtime_role` do ambiente. O procedimento arquiva a tabela em `knowledge_history.proposals`, incluindo propostas por adotar. O PostgreSQL mantém a chave estrangeira dos factos e os índices no mesmo objeto. A transação só confirma o movimento se a proveniência coincidir, se a conta da aplicação ficar sem acesso ao esquema de histórico e se a conta de backup mantiver leitura e acesso aos locks de captura. Comparar as contagens e confirmar a leitura da aplicação e a captura após a alteração. Antes de reverter o movimento, rever os consumidores e manter a janela de manutenção. `ALTER TABLE knowledge_history.proposals SET SCHEMA ingestion` recoloca a mesma tabela no esquema anterior. [ALTER TABLE no PostgreSQL 18](https://www.postgresql.org/docs/18/sql-altertable.html)

Na mesma janela, depois de confirmar as cópias das decisões humanas e as vistas nativas nos dois domínios, executar [009_archive_domain_history.sql](../scripts/sql/009_archive_domain_history.sql) com `domain_database`, `domain`, `backup_role` e `runtime_role`. Em `home`, executar depois de 008. A transação guarda as referências de ativação das fontes e desloca para `knowledge_history` os recibos, execuções, decisões, filas antigas e dados do índice anterior, incluindo as partições documentais de `home`. Guarda também as definições das chaves estrangeiras que ligavam o arquivo a tabelas ativas, para que alterações posteriores nessas tabelas não propaguem eliminações nem apaguem referências históricas. A chave dos factos e os vínculos internos do arquivo são preservados. Uma decisão por arquivar ou uma vista dependente interrompe a transação. Após o passo 009, qualquer reposição da estrutura anterior usa a recuperação verificada da janela. [Dependências e RESTRICT no PostgreSQL 18](https://www.postgresql.org/docs/18/sql-dropview.html)

O arquivo do catálogo e o passo 009 registam o respetivo esquema Airflow em `public.knowledge_migrations`, na mesma transação que arquiva os dados. O registo anterior de migrações permanece disponível. As atualizações SQL seguintes identificam o esquema Airflow correspondente ao catálogo ou domínio e usam os scripts de atualização da release.

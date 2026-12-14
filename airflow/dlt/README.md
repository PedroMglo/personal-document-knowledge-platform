# Inventário Google Drive

O recurso `drive_inventory` percorre as pastas reais abaixo de uma única raiz configurada. A conta Google aprovada deve ter acesso de leitura à raiz e aos descendentes. A tarefa recebe a referência da pasta e as credenciais OAuth pelos recursos privados do ambiente. A API recebe apenas pedidos de leitura para a árvore aprovada. Os atalhos ficam fora do inventário.

O dlt mantém o estado em PostgreSQL. `pdkp_raw.drive_inventory` guarda a última observação por `file_id`, com a versão nativa, tipo MIME, checksum quando disponível e indicação de acesso a download. Uma alteração ou reaparição atualiza a observação. Uma enumeração completa que deixe de observar um ficheiro regista `unobserved` e conserva a última revisão conhecida. Uma página incompleta, falha de transporte ou pasta indisponível faz falhar a captura. `unobserved` serve para reconciliação e revisão de acesso, sem autorizar alterações ao arquivo.

O publicador confirma a pertença à raiz, a revisão e a permissão de download antes e depois de cada transferência. Nomes de ficheiros, texto documental e tokens ficam fora da tabela. A decisão de autorização do Paperless continua a usar a política documental do PDKP.

O módulo `pipelines.drive_inventory` recebe a configuração privada em stdin pelo runtime dlt. A saída contém apenas IDs de carregamento ou o tipo da falha. O scheduler deve serializar as execuções para a mesma identidade dlt. Testar com o Python dlt aprovado, a partir da raiz do projeto.

```sh
PYTHONPATH=airflow/dlt:airflow/scripts:src python -m unittest discover -s airflow/tests/runtime -v
PYTHONPATH=airflow/dlt:airflow/scripts:src python -m unittest discover -s airflow/tests/integration -v
```

O teste de integração precisa de um PostgreSQL descartável em loopback, base `pdkp_inventory_fixture`, utilizador `pdkp_fixture` e variáveis `PDKP_DRIVE_FIXTURE_PORT` e `PDKP_DRIVE_FIXTURE_PASSWORD`. Confirma a escrita incremental, a recuperação do checkpoint com diretórios locais novos e a preservação da última versão quando uma listagem falha.

## Publicação no Paperless

O módulo `pdkp_intake.publish_drive` recebe por stdin a raiz, as configurações privadas de Google, PostgreSQL e Paperless, a política de owner/grants/tags, `staging_dir` e `max_bytes`. Reserva a publicação em `pdkp_archive.drive_publications` antes do upload. A conta que executa esta tarefa precisa de leitura de `pdkp_raw.drive_inventory` e de leitura, inserção e atualização do registo de publicações. A migração do schema em `airflow/scripts/sql/001_drive_publications.sql` pertence à identidade administrativa aprovada.

O documento novo é consumido com as tags de revisão. A tarefa nativa, o ID raiz, a revisão, o checksum e a presença do arquivo produzido pelo Paperless são verificados antes de transferir a propriedade para a conta humana. Uma atualização usa a API de versões no mesmo ID raiz. Os mesmos bytes sob uma nova revisão Drive reutilizam a versão existente. O upload e a transferência de propriedade têm intenções duráveis distintas. Quando a resposta se perde, a tarefa consulta o estado pelo UUID ou pela correlação exata e confirma as permissões e o resultado. Um caso sem prova continua pendente para revisão. A perda de acesso no Drive conserva o arquivo Paperless.

O teste do publicador usa um PostgreSQL descartável com base `pdkp_archive_fixture`, utilizador `pdkp_fixture` e variáveis `PDKP_ARCHIVE_FIXTURE_PORT` e `PDKP_ARCHIVE_FIXTURE_PASSWORD`. A API simulada testa respostas perdidas antes e depois da escrita, transferência de propriedade, deduplicação e criação de versão no mesmo documento.

[API Google Drive Files](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/list) · [API Paperless](https://docs.paperless-ngx.com/api/) · [Estado incremental dlt](https://dlthub.com/docs/general-usage/incremental/advanced-state)

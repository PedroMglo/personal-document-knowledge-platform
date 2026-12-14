# Inventário Google Drive

O recurso `drive_inventory` percorre as pastas reais abaixo de uma única raiz configurada. A conta Google aprovada deve ter acesso de leitura à raiz e aos descendentes. A tarefa recebe a referência da pasta e as credenciais OAuth pelos recursos privados do ambiente. A API recebe apenas pedidos de leitura para a árvore aprovada. Os atalhos ficam fora do inventário.

O dlt mantém o estado em PostgreSQL. `pdkp_raw.drive_inventory` guarda a última observação por `file_id`, com a versão nativa, tipo MIME, checksum quando disponível e indicação de acesso a download. Uma alteração ou reaparição atualiza a observação. Uma enumeração completa que deixe de observar um ficheiro regista `unobserved` e conserva a última revisão conhecida. Uma página incompleta, falha de transporte ou pasta indisponível faz falhar a captura. `unobserved` serve para reconciliação e revisão de acesso, sem autorizar alterações ao arquivo.

O publicador terá de confirmar que cada ficheiro ainda está dentro da raiz e que a revisão e permissões continuam válidas antes de transferir o documento. Nomes de ficheiros, texto documental e tokens ficam fora da tabela. A decisão de autorização do Paperless continua a usar a política documental do PDKP.

O módulo `pipelines.drive_inventory` recebe a configuração privada em stdin pelo runtime dlt. A saída contém apenas IDs de carregamento ou o tipo da falha. O scheduler deve serializar as execuções para a mesma identidade dlt. Testar com o Python dlt aprovado e `PYTHONPATH=airflow/dlt`, a partir da raiz do projeto.

```sh
python -m unittest discover -s airflow/tests/unit -v
python -m unittest discover -s airflow/tests/integration -v
```

O teste de integração precisa de um PostgreSQL descartável em loopback, base `pdkp_inventory_fixture`, utilizador `pdkp_fixture` e variáveis `PDKP_DRIVE_FIXTURE_PORT` e `PDKP_DRIVE_FIXTURE_PASSWORD`. Confirma a escrita incremental, a recuperação do checkpoint com diretórios locais novos e a preservação da última versão quando uma listagem falha.

[API Google Drive Files](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/list) · [Estado incremental dlt](https://dlthub.com/docs/general-usage/incremental/advanced-state)

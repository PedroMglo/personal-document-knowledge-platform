# Operação da ingestão documental

1. Conferir os contratos do bundle e aprovar runtime, rede, Pools, Connections e volumes. Registar o projeto em `projects/dev` com o ambiente autorizado e o SHA completo do código. Usar `development` e a branch `air-dev` para DEV ou `conformance` e a branch `airflow` para um ensaio de conformidade.
2. Na base do ambiente de ensaio, a identidade administrativa aplica `scripts/sql/001_drive_publications.sql`, prepara os schemas raw e staging e concede os privilégios definidos para as duas Connections. Provisionar um Paperless dedicado ao ensaio e uma pasta de teste com documentos sintéticos. O volume de estado e o volume privado são distintos.
3. O gestor gera `pdkp_runtime` com o identificador do runtime, ambiente e caminhos dos executáveis. Carregar a variável operacional `pdkp_intake_activation` com `environment` e `drive_archive_enabled` quando os recursos estiverem verificados. No volume de credenciais só de leitura, entregar `intake.json` com `environment`, `drive` (`folder_id`, `oauth`) e `archive` (`paperless`, `policy`, `max_bytes`). Os campos OAuth são `client_id`, `client_secret` e `refresh_token`. A política Paperless contém `publisher_user_id`, `final_owner_id`, `review_tags` e `approval_tags`. As credenciais ficam no volume privado.
4. Testar a carga, a reconciliação assíncrona e os recibos no ambiente autorizado. Para um upload sem resposta, rever o UUID ou a correlação, o estado nativo do Paperless e a intenção SQL antes de qualquer ação manual. O DAG seguinte volta a consultar as tarefas pendentes.
5. Promover por PR no Airflow-Management com `projects/prd/pdkp.json`, ambiente `production`, SHA completo da branch `main` e aprovações próprias de recursos. Confirmar o SHA efetivo e os cinco DAGs no recibo GitOps. Verificar os namespaces e os Assets no Marquez nas execuções agendadas com dados reais autorizados.

Os contratos PostgreSQL deixam por preencher o host, a porta, a base e a identidade. Registar estes valores no gestor por ambiente com os mesmos `secret_ref`. Os caminhos internos dos certificados mantêm-se estáveis no bundle. O gestor resolve os ficheiros físicos e a identidade efetiva. Validar o parsing com o índice de recursos de cada ambiente antes de autorizar as tarefas.

Registar a chave `pdkp-paperless-api` em `environment_overrides.dev.network_destinations` e `environment_overrides.prd.network_destinations` da autoridade do gestor. Cada registo indica o nome físico do respetivo `container` e `ports: [8000]`. Ligar cada instância Paperless e o respetivo worker a uma rede privada própria, com `pdkp-paperless-api` como alias da instância nessa rede. Os leitores por domínio e o publicador devem usar o alias com as credenciais do próprio ambiente. Confirmar no worker a identidade da instância alcançada antes de ativar os DAGs. Os Assets Paperless incluem o ambiente no URI para distinguir as duas instâncias no lineage.

O registo depende das seguintes capacidades do Airflow-Management. No estado publicado em 14 de dezembro, o renderer Compose aceita apenas os destinos exatos `/opt/airflow/project-state/<project>` e `/opt/airflow/artifacts/<project>`. O ensaio offline do renderer rejeitou os nove destinos mais específicos pedidos pelo PDKP, mesmo com entradas equivalentes numa política de teste. Os pedidos de rede para `oauth2.googleapis.com` e `www.googleapis.com` também precisam de um mecanismo aprovado para HTTPS externo. O runtime precisa de incluir dlt, o adaptador PostgreSQL, `jsonschema`, a versão fixada de `pypdf` e dbt com PostgreSQL. As imagens dlt publicadas estão limitadas à conformidade. Confirmar o runtime e a montagem só de leitura do relay antes de ativar o índice.

A alteração local do gestor na branch `platform/project-volume-targets` admite destinos separados dentro das raízes do projeto. Num ensaio com os nove contratos do PDKP e registos administrativos sintéticos, o Compose colocou cinco volumes de escrita e quatro de leitura no worker dedicado, com volumes físicos distintos em DEV e PROD. Retirar qualquer registo de volume da política de ensaio bloqueou a geração do Compose. A alteração e as permissões reais precisam de aprovação no gestor. A imagem dlt limpa publicada tem o adaptador PostgreSQL. O seu interpretador ainda precisa de `jsonschema` e `pypdf`.

O DAG Drive exige dois bindings `https_proxy` do gestor, um para o endpoint OAuth e outro para a API Drive. A branch local `platform/scoped-https-egress` no gestor inclui a receita Squid e a verificação de rede por ambiente. Cada listener aceita um único hostname em HTTPS, mantém a verificação do certificado de origem e só é acrescentado à ACL do worker com aprovação. A configuração privada guarda a pasta e a credencial OAuth. O DAG obtém o proxy a partir do bundle aprovado e exige ambos os bindings antes de ler a credencial.

O contrato do PDKP pede a imagem candidata `sha256:c0b55faf91581b770a4e7ece6a44ec9c879751b8009ae27bb2b5475a25b8f9d2`. A branch local `platform/document-runtime` no gestor inclui a receita para a construir a partir da base limpa e o recibo de validação. O build verificou o lock no runtime e o ensaio executou o parser PDF, a ingestão incremental sintética, a reconciliação Paperless e a validação e entrega com PostgreSQL TLS e dbt. O stage do worker criado pelo GitOps leu os cinco DAGs e verificou a revogação por domínio e o bloqueio de publicação por falha de qualidade. O audit dos 50 pacotes Python do ambiente dlt teve zero avisos conhecidos na PyPI. O registo candidato continua com `production_allowed: false`, pendente de revisão do gestor.

## Primeiro registo DEV

Publicar o bundle assinado em `air-dev` e copiar o SHA completo verificado para `projects/dev/pdkp.json` no gestor. Substituir `SHA_PUBLICADO_DE_AIR_DEV` pelo SHA publicado antes de entregar o manifesto para revisão.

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

Associar o PDKP a um worker e fila dedicados em `environment_overrides.dev.project_profiles` da autoridade do gestor. Propor um worker `worker-pdkp` com fila `pdkp`, 2 CPUs, 2048 MiB e concorrência de duas tarefas para o ensaio. A inferência corre no relay privado separado. Limitar esse perfil a DEV até à revisão da capacidade e da identidade de PROD.

- **Connections.** Rever as 12 referências de credenciais. A carga e a publicação Drive usam contas distintas na mesma base de inventário. Para cada domínio, provisionar identidades diferentes para inventário dlt, dbt, escrita de candidatos e ativação na respetiva base. As duas identidades de catálogo ligam-se à base de controlo com acesso limitado ao domínio. Preparar e testar os grants e TLS em PostgreSQL antes de entregar as credenciais ao backend privado.
- **Pools.** Aprovar cinco pedidos em `airflow/contracts/resources/` com um slot por Pool. Ativar os DAGs só depois de o gestor confirmar os slots e a fila do worker.
- **Runtime.** Rever imagem e lock por digest, registar a disponibilidade do artefacto ao GitOps e obter a aprovação do pedido `pdkp-py312-v1`.
- **Rede.** Verificar no worker a instância Paperless, o PostgreSQL com TLS e os listeners aprovados para OAuth e Drive. Usar uma pasta Google de teste e um Paperless dedicado com documentos sintéticos. Confirmar que os leitores Paperless são distintos e que o publicador tem os grants revistos.
- **Armazenamento.** Registar em `environment_overrides.dev.volumes.pdkp` os volumes físicos dos nove contratos de volume. Usar a chave lógica, o destino e o modo declarados no bundle. Apenas os cinco diretórios de trabalho permitem escrita pelo worker. As três configurações privadas e o socket do relay são montados só para leitura.

Validar o SHA, os cinco DAGs, o parsing dbt, a admissão e a recuperação em DEV. Os pedidos de PROD usam um manifesto separado e autoridades próprias de runtime, rede, volumes, identidades e credenciais.

## Ensaio do DAG

Em 14 de dezembro foram executados quatro DagRuns pela CLI do Airflow 3.4.1 na imagem `25c87d08e09d`, com subprocessos sintéticos, SQLite e transporte OpenLineage local num container sem rede. Um recurso revogado produziu falha e zero eventos. Com a ativação desligada, ambas as tarefas foram ignoradas e houve zero eventos. A publicação pendente produziu apenas o evento de inventário. A publicação confirmada produziu três eventos, para inventário, arquivo e recibos. O provider OpenLineage emitiu os datasets físicos `pdkp_raw.drive_inventory` e `pdkp_archive.drive_publications` em PostgreSQL.

## Inventário Paperless de conhecimento

O módulo `pipelines.paperless_inventory` recebe a política, o leitor Paperless do domínio, a conexão PostgreSQL dedicada e um diretório de trabalho aprovado em stdin. A política contém `domain_id`, `database`, `route_revision`, `processing_profile`, `sensitivity`, `allow_restricted` e a regra `route`. Usar a mesma revisão da política ativa na aplicação. O estado dlt é restaurável pela base do domínio.

Os DAGs `pdkp.home.reconcile_paperless` e `pdkp.personal.reconcile_paperless` começam em pausa. A cadência proposta para conformidade é de 15 minutos. Cada domínio usa um Pool de um slot, as suas próprias Connections PostgreSQL e volumes separados de estado e credenciais. A publicação Drive segue o seu DAG de arquivo.

1. Aplicar os contratos aprovados pelo gestor para o domínio. Configurar a variável de ativação `pdkp_<domain>_runtime` com `environment` e o sinal `paperless_reconcile_enabled`. Ativar só depois de a rede, as identidades e os volumes estarem verificados. O DAG usa os executáveis do runtime aprovado.
2. No volume só de leitura, entregar `policy.json` com `environment` e `policy` e `reader.json` com `environment` e `paperless`. O objeto `paperless` contém `base` e `token`. A tarefa dbt lê apenas a configuração de política e a Connection `pdkp_<domain>_dbt`. A tarefa de inventário usa `pdkp_<domain>_inventory`. Ambas as Connections exigem a base e a identidade do contrato, com PostgreSQL TLS `verify-full`.
3. Comparar a primeira observação completa com as fontes canónicas existentes no domínio. O `dbt build` usa o profile `pdkp`, gerado para a base a partir da respetiva Connection. Os testes comparam o digest e a contagem do inventário e confirmam o domínio e a política correntes. Consultar a saída do dbt e o seu `run_results.json` na pasta privada `dbt/<hash-da-execução>/attempt-*` do volume de estado. O DAG emite o Asset das rotas só depois de confirmar os resultados obrigatórios.
4. No registo do projeto, aprovar uma Connection e schema de referência para o perfil de validação GitOps. Os DAGs invocam o dbt com perfis de execução derivados separadamente de `pdkp_home_dbt` e `pdkp_personal_dbt`.

No ensaio de 14 de dezembro, três bases PostgreSQL descartáveis e uma API simulada cobriram os domínios `home`, `personal` e um inventário vazio. A recolha restaurou os checkpoints, reteve a última revisão perante uma listagem parcial e registou a revogação depois de a leitura individual confirmar a perda de acesso. Os três `dbt build` passaram. Uma alteração artificial ao digest de uma revisão fez falhar `paperless_scan_reconciles` com a contagem de documentos intacta. Um leitor de teste verificou ainda a versão mais recente e o arquivo na API nativa do Paperless 3.4.0 e excluiu um documento com proprietário fora da política.

O executor dbt concluiu sete testes por base em PostgreSQL descartável com TLS `verify-full`. O teste `paperless_scan_expected_scope` rejeitou tanto uma revisão de política mais recente do que o inventário como um recibo da mesma política carregado fora da execução Airflow. Num ensaio Airflow isolado com subprocessos sintéticos, revogar o volume privado de `personal` bloqueou esse DAG com zero eventos de Asset, enquanto `home` terminou com três. Depois de repor a autorização no ensaio, `personal` terminou com três eventos. O OpenLineage local registou os datasets PostgreSQL nas duas bases.

O módulo `pdkp_knowledge.paperless_pages` prepara páginas em memória a partir de uma observação pronta. Para perfis de IA, configurar os tipos Paperless autorizados em `policy.route.document_type_ids` e rever a revisão da política ao alterar a lista. A preparação PDF foi ensaiada com o `pypdf` 6.21.4 usado no percurso de referência. O processo recebe o ficheiro por stdin, com limites de memória, tempo, páginas e saída. O ponto de entrada `enrich_pages.process_source` liga a preparação, a extração tipada, os embeddings e a reverificação da fonte.

Num Paperless 3.4.0 descartável, um documento sintético com duas versões foi preparado a partir do PDF arquivado e do PDF original da segunda versão. O ensaio verificou o checksum e a numeração física. Os testes locais cobriram uma página em branco entre páginas com texto, a recusa de um tipo de documento fora da política e a mudança de permissão entre a leitura e o fim da preparação.

## Canal privado de inferência

Quando o gestor aprovar o volume e a identidade do worker, juntar `deploy/compose.inference-airflow.yaml` ao Compose de inferência do projeto. Provisionar o volume externo para o UID do relay e o grupo aprovado. O diretório deve deixar o relay escrever e o grupo do worker atravessar. Configurar `PDKP_AIRFLOW_SOCKET_VOLUME`, `PDKP_AIRFLOW_WORKER_UID` e `PDKP_AIRFLOW_SOCKET_GID` com os valores aprovados. Montar o volume só de leitura no worker e usar esse caminho do socket no cliente com o UID revisto do relay. Montar apenas o socket do relay no worker. O socket do Ollama, os modelos e as credenciais ficam nos respetivos containers. O backend Ollama usa a configuração offline existente.

Em 14 de dezembro, três containers descartáveis sem rede completaram um ensaio com Ollama 0.24.0 numa RTX 4060. O backend recebeu os pesos da cópia local de recuperação em modo só de leitura, com os SHA-256 confirmados. O cliente sem GPU obteve uma entidade `home` e dois factos `personal`, com citações da página selecionada e embeddings de 1024 dimensões para os dois chunks de cada fonte sintética. Os testes locais também cobrem UIDs incorretos, ausência de prova GPU, respostas incompletas e revogação depois da inferência. O ensaio repetível está em `tests/integration/test_private_gpu.py` e usa `PDKP_GPU_FIXTURE_SOCKET` e `PDKP_GPU_FIXTURE_RELAY_UID` do ambiente isolado.

## Entrega dos candidatos ao índice

O módulo `pipelines.paperless_index` recebe os IDs de carga do inventário validados pelo dbt, o ID Paperless, o UUID canónico da fonte e o nonce de reindexação, quando existe. Pedir ao gestor uma Connection TLS de escrita por domínio para `pdkp_index_raw`, com leitura da vista `pdkp_models.paperless_current_routes`. A Connection dbt do domínio precisa de leitura do novo schema raw. O diretório de trabalho é privado e guarda os pacotes dlt pendentes. A identidade de entrega usa o carregamento da última alteração do documento para evitar repetir a inferência a cada observação.

O módulo `pdkp_knowledge.index_selection` lê `paperless_current_scan` para confirmar a carga validada, mesmo com inventário vazio. A seleção consulta as fontes e recibos do domínio e os marcadores do catálogo. Reutiliza o UUID de uma fonte existente e inclui trabalhos pendentes de publicação ou revogação. A lista contém identificadores internos do Paperless e deve permanecer no worker autorizado.

Os DAGs `pdkp.home.index_paperless` e `pdkp.personal.index_paperless` recebem o evento de rotas do reconciliador do mesmo domínio. A preparação confirma a carga na base, aplica as revogações e grava as referências privadas no volume do domínio. O Airflow mapeia a preparação dlt, o teste dbt e a publicação para cada referência. Os XComs contêm apenas referências aleatórias e recibos de carga. A seleção de cada execução respeita `max_index_documents` e volta a considerar os restantes documentos na observação seguinte.

Autorizar os recursos dos DAGs no gestor antes de definir `paperless_index_enabled` no perfil de ativação de cada domínio. O perfil indica `environment`, `gpu_relay_uid` e `max_index_documents`. A preparação do índice e do PDF usam o Python dlt aprovado. O volume de credenciais do domínio entrega também `index_policy.json` com a política de páginas revista.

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

Antes de capturar, abrir a janela do PDKP com a ação `enter` de `scripts/project_maintenance.py` no Airflow-Management. Usar `--environment dev` ou `prd`, `--release` com o SHA efetivo e `--operation-id` com o identificador da operação. O gestor verifica a drenagem dos DAGs. Confirmar a drenagem de uploads e OCR. Suspender as escritas REST/MCP, alterações de schema e manutenção que atualize as bases ou os volumes. Parar primeiro o Paperless e por fim o seu broker de forma graciosa. Confirmar que os volumes correspondem ao release e ao ambiente em manutenção.

O comando de captura toma locks PostgreSQL sobre as tabelas da aplicação e aborta se uma escrita ativa os impedir. A opção `--quiesced` confirma a manutenção dos serviços verificada pelo operador. A captura confirma a mesma janela Airflow antes de começar e antes de publicar o arquivo e grava a identidade no recibo cifrado. Voltar a ligar a aplicação e verificar a disponibilidade antes de chamar `leave` com os mesmos argumentos. A execução agendada da rotina completa e o ensaio com dados autorizados continuam pendentes.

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
storage-governance external-run -- "$PDKP_RECOVERY_PYTHON" "$PDKP_CHECKOUT/scripts/airflow_recovery.py" \
  copy-offsite "$PDKP_ARCHIVE" "$PDKP_OFFSITE_MOUNT" \
  --filesystem-uuid "$PDKP_OFFSITE_UUID"
```

O primeiro comando só publica depois de autenticar e verificar o arquivo. O segundo confirma o UUID do filesystem aprovado e publica a cópia cifrada após comparar o SHA-256. A chave fica em custódia separada. Validar o recibo de cópia independente e o restauro antes de avançar com o corte. O comando de cópia recusa um destino sobre o mesmo filesystem.

Para o ensaio de restauro, provisionar um cluster isolado com as extensões e identidades revistas do postgres-ops. Obter o identificador desse cluster com `SELECT system_identifier FROM pg_catalog.pg_control_system()`. Usar o identificador como `PDKP_TARGET_CLUSTER` e a release do arquivo como `PDKP_RELEASE`. O restauro mantém os nomes das bases, de modo que os bindings do dlt possam ser reavaliados. O `pg_restore --create` aplica os donos, grants e configuração do dump a cada base nova. Aprovisionar as roles e confirmar os grants antes de ligar qualquer aplicação.

```sh
python -m scripts.airflow_recovery restore "$PDKP_ARCHIVE" "$PDKP_RESTORED_FILES" \
  --key "$PDKP_RECOVERY_KEY" --admin-dsn-env PDKP_RESTORE_ADMIN_DSN \
  --target-cluster "$PDKP_TARGET_CLUSTER" --release "$PDKP_RELEASE"
```

Para arrancar o Paperless isolado, usar `deploy/compose.restore.yaml` seguido de `deploy/compose.restore-airflow.yaml` e apontar `RESTORE_FILES` para a extração verificada. Usar o UID e o GID do dono dos ficheiros em `RESTORE_FILE_OWNER`. O broker carrega o AOF e recusa segmentos truncados. Arquivos v1 geram um broker vazio e recuperam o estado dlt a partir dos checkpoints confirmados no PostgreSQL.

Verificar documentos e originais no Paperless isolado, o domínio e os acessos REST/MCP, os recibos Drive e a retoma dlt a partir dos volumes restaurados. Usar bindings de teste autorizados ao executar os DAGs restaurados. O backup do postgres-ops cobre o cluster. Falta confirmar com o gestor a captura e o restauro da configuração, do histórico de execuções Airflow e do catálogo Marquez para este release. Registar o recibo de cada componente no ensaio final.

No ensaio local com dois clusters PostgreSQL descartáveis, a captura recusou uma escrita em curso e uma alteração aos ficheiros durante a janela. A cópia para um segundo filesystem conservou o SHA-256 e foi reutilizada na repetição do comando. O restauro conservou a autorização de ligação à base de `home` e a recusa em `personal` para a mesma identidade de leitura. O dlt retomou os inventários Drive, `home` e `personal` em diretórios novos. O publicador reconciliou um upload Drive já aceite pela API simulada sem enviar o documento de novo.

No ensaio com duas instâncias reais descartáveis do Paperless 3.4.0, a segunda arrancou com o utilizador PostgreSQL original e recuperou as identidades da aplicação, o texto extraído, o PDF original e o mesmo SHA-256 do PDF arquivado. Pela API, o documento continuou visível ao leitor autorizado e o outro leitor recebeu `403` no download. O broker restaurado disponibilizou a entrada pendente do ensaio, e o dlt retomou a partir dos diretórios restaurados.

O ensaio com a API nativa Airflow confirmou a pausa por projeto, a deteção de um disparo manual tardio e a reposição das pausas anteriores. Um ensaio separado de captura recusou publicar quando o identificador da janela mudou. A cópia para o destino independente aprovado e o restauro com dados autorizados de PROD continuam pendentes.

## Corte para Airflow e retirada

1. Depois de validar DEV, instalar o bundle aprovado em PROD com os DAGs em pausa. Confirmar os cinco IDs e o SHA do recibo GitOps. Guardar a referência para o release que pode ser reposto e os identificadores dos recursos efetivamente verificados.
2. Na janela autorizada, fechar a admissão e drenar os escritores atuais do PDKP. Guardar o inventário e os recibos pendentes antes de ativar os novos escritores. Reconciliar cada publicação pendente com a revisão e o resultado no Paperless. Arquivar as revisões humanas dos dois domínios e comparar as contagens com as decisões de origem.
3. Executar a captura e o restauro isolado descritos acima, com cópia independente e a retoma dos checkpoints confirmada. Antes de retirar a agenda antiga, confirmar a primeira captura agendada pelo mecanismo aprovado em coordenação com postgres-ops e o gestor.
4. Ativar os DAGs e acompanhar as execuções agendadas. Guardar os IDs das execuções, dos carregamentos e dos eventos no Marquez. Comparar IDs/revisões/hashes e ACL do arquivo, inventários e gerações ativas de ambos os domínios. Confirmar que uma repetição reutiliza os recibos, que a revogação se reflete no REST e no MCP e que nenhum domínio recebe resultados do outro.
5. Assim que os recibos de PROD, a paridade e o restauro estiverem confirmados, avisar o proprietário antes de retirar a PIF do PDKP. Usar a lista concreta de integrações aprovada na issue [PDKP #2](https://github.com/PedroMglo/personal-document-knowledge-platform/issues/2). Coordenar os recursos do gestor em [Airflow-Management #20](https://github.com/PedroMglo/Airflow-Management/issues/20). Preservar os originais, o histórico Git e os recibos de auditoria.
6. Fechar a migração após confirmar o SHA publicado do PDKP sem dependências nem componentes executáveis PIF. Incluir na verificação a CLI, os builds, o CI, o deployment, o backup e as unidades do anfitrião no âmbito do PDKP. Registar o recibo GitOps que liga esse SHA aos DAGs ativos de PROD.

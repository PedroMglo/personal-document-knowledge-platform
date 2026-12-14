# Produção

O caminho de produção do PDKP usa o Paperless para o arquivo e OCR, PostgreSQL para
os dados e Airflow-Management para gerir os cinco DAGs. A instalação desta revisão
depende dos recibos GitOps e de validação com dados autorizados. Os resultados da
implantação anterior estão no [histórico de produção](PRODUCTION_CUTOVER.md).

## Componentes preparados

- `deploy/compose.yaml` configura Paperless, Valkey, volumes persistentes e o PostgreSQL
  existente. A imagem Paperless inclui OCR em português e inglês. O arquivo fica
  acessível em loopback na porta 18080.
- `deploy/compose.office.yaml` acrescenta Tika e Gotenberg na rede interna do Paperless.
- `deploy/compose.knowledge-airflow.yaml` define a API e o MCP, com imagens imutáveis e
  credenciais distintas. A API escuta em loopback na porta 18081 e o MCP na 18082.
- `deploy/compose.inference.yaml` e `deploy/compose.inference-airflow.yaml` definem
  o backend de inferência sem rede e o canal do worker autorizado. O runtime e
  os pesos dos modelos têm versões fixadas e montagens só de leitura.

## Configuração e instalação revistas

1. Rever o inventário e as permissões no PostgreSQL existente com postgres-ops.
   Provisionar os destinos e identidades do manifesto aprovado por ambiente.
   Usar as migrações e grants do [runbook Airflow](../airflow/docs/runbook.md).
   Se o destino Knowledge for novo, inicializar apenas as bases dedicadas do
   catálogo, `home` e `personal` com `knowledge migrate --apply`, usando as
   identidades de migração. Para uma base existente, seguir o procedimento de
   corte e preservação do registo de migrações.
2. Rever o Paperless e os volumes escolhidos. Preservar originais, versões, OCR,
   utilizadores e ACL. Usar a imagem revista com português incluído e confirmar
   que o Paperless gera PDF/A também para os documentos digitais. Rever a
   configuração efetiva na UI/API ou com `knowledge configure-paperless`.
3. Preparar `local/production/` com acesso restrito. A API recebe apenas as
   credenciais de runtime e as referências Paperless que usa. O MCP recebe o
   endereço da API e as origens aprovadas. As credenciais de ingestão e
   indexação pertencem ao ambiente e aos recursos aprovados pelo gestor.
4. Promover as imagens e os DAGs da mesma revisão pelo [CI/CD](CI_CD.md) e
   [procedimento de corte](../airflow/docs/runbook.md#corte-para-airflow-e-retirada).
   Fixar o SHA do projeto e os IDs das imagens. A configuração persistente do
   anfitrião, incluindo [Tailscale](TAILSCALE.md), segue o procedimento sysworkspace.

## Validação e operação diária

Confirmar as cinco execuções no Airflow, os jobs correspondentes no Marquez,
a paridade por fonte e revisão, o isolamento e a revogação em REST e MCP.
Confirmar a captura cifrada e o restauro independente antes da retirada.
A [prova de produção](../airflow/docs/runbook.md#ensaio-do-dag) liga os recibos
ao SHA efetivo e os DagRuns aos eventos OpenLineage.

O diagnóstico `make production-status` consulta o gestor, o backup e os
serviços locais sem executar inferência. A reposição usa a imagem Airflow anterior
e o journal da operação. Para recuperação de dados, restaurar as bases e volumes
em destinos isolados e confirmar a retoma a partir dos checkpoints da captura.
Ver o [procedimento de backup e restauro](../airflow/docs/runbook.md#backup-e-restauro-da-aplicação-airflow).

# PDKP no Airflow

`pdkp.documents.drive_archive` regista o inventário de uma pasta autorizada no PostgreSQL e publica ou reconcilia as revisões no Paperless. Os DAGs `pdkp.{home,personal}.reconcile_paperless` e `pdkp.{home,personal}.index_paperless` reconciliam e indexam as fontes separadamente nos dois domínios. O ambiente efetivo vem do registo de deployment no Airflow-Management. Os DAGs começam em pausa até o gestor verificar os recursos e o operador autorizar a execução.

O gate PRE-10 do Airflow-Management executa os testes dos DAGs em `tests/unit`. Os testes de ingestão e indexação em `tests/runtime` usam as bibliotecas do runtime e o ReportLab para gerar PDFs sintéticos. Os ensaios com PostgreSQL, Paperless e GPU ficam em `tests/integration`. [Comandos para testar o runtime](dlt/README.md)

- [Arquitetura](docs/architecture.md)
- [Dados e proveniência](docs/data_dictionary.md)
- [Operação](docs/runbook.md)

# PDKP no Airflow

`pdkp.documents.drive_archive` regista o inventário de uma pasta autorizada no PostgreSQL e publica ou reconcilia as revisões no Paperless. O primeiro bundle destina-se à conformidade. A agenda proposta é horária e o DAG começa em pausa até o manager verificar os recursos e o operador autorizar a execução.

- [Arquitetura](docs/architecture.md)
- [Dados e proveniência](docs/data_dictionary.md)
- [Operação](docs/runbook.md)

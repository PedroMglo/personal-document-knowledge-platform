# Arquitetura da ingestão documental

O Airflow chama o Python isolado do projeto em duas tarefas. O dlt atualiza o inventário e o estado incremental no PostgreSQL. O publicador lê o inventário confirmado, revalida o âmbito e os bytes na origem e usa a API Paperless. O registo SQL conserva a intenção, os IDs da tarefa e a prova do arquivo. O scheduler serializa o fluxo com um Pool de um slot.

O provider OpenLineage do Airflow pode usar as entradas e os Assets emitidos pelas tarefas. O Asset do inventário só é emitido quando o dlt confirma a tabela de inventário. O Asset do Paperless requer um arquivo verificado e o do registo requer um recibo concluído. A origem identificada no Asset é a pasta lógica autorizada. Identificadores privados e conteúdo documental ficam fora dos eventos.

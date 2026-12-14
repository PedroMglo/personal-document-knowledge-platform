# Dados da ingestão

| Objeto | Identidade | Dados |
| --- | --- | --- |
| `pdkp_raw.drive_inventory` | `file_id` | Estado observado, revisão, tipo MIME, permissão de download e checksum quando fornecido pelo Drive. |
| Estado dlt | Identidade `pdkp_drive_inventory` e destino autorizado | Última observação por ficheiro para cálculo incremental e recuperação. |
| `pdkp_archive.drive_publications` | `file_id`, `drive_version` | Intenção e recibo, política de exportação, checksum, UUID da tarefa, documento raiz e versão Paperless. |
| Arquivo Paperless | ID do documento raiz | Originais, versões, arquivo processado e permissões do documento. |

`unobserved` indica que o ficheiro ficou fora de uma enumeração completa. Perder acesso à origem conserva o documento arquivado.

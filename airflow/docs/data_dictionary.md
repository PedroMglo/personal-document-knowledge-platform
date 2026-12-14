# Dados da ingestão

| Objeto | Identidade | Dados |
| --- | --- | --- |
| `pdkp_raw.drive_inventory` | `file_id` | Estado observado, revisão, tipo MIME, permissão de download e checksum quando fornecido pelo Drive. |
| Estado dlt | Identidade `pdkp_drive_inventory` e destino autorizado | Última observação por ficheiro para cálculo incremental e recuperação. |
| `pdkp_archive.drive_publications` | `file_id`, `drive_version` | Intenção e recibo, política de exportação, checksum, UUID da tarefa, documento raiz e versão Paperless. |
| Arquivo Paperless | ID do documento raiz | Originais, versões, arquivo processado e permissões do documento. |

`unobserved` indica que o ficheiro ficou fora de uma enumeração completa. Perder acesso à origem conserva o documento arquivado.

## Reconciliação por domínio

| Objeto | Identidade | Dados |
| --- | --- | --- |
| `pdkp_raw.paperless_sources` | `paperless_id` na base do domínio | Revisão Paperless, digest OCR, digest da metadata, revisão da política, perfil e estado. |
| `pdkp_raw.paperless_scans` | `scan_id` | Recibo de uma listagem completa, com domínio, revisão e SHA-256 da política, contagem de fontes elegíveis e de alterações e SHA-256 do inventário. |
| `pdkp_models.paperless_current_scan` | Domínio e `scan_load_id` | Identidade do último inventário completo, incluindo inventários sem fontes. |
| `paperless_current_routes` | `paperless_id` e `scan_id` na base do domínio | Candidatos e revogações relativos ao último inventário completo e ao perfil vigente. Inclui os IDs de carga do inventário e da última alteração da fonte. |
| `pdkp_index_raw.paperless_index_candidates` | Carga dlt, `batch_id` e `delivery_key` | Recibo, chunks e embeddings privados, registos documentais propostos e evidência da GPU. |
| `pdkp_models.paperless_index_deliveries` | `delivery_key` na base do domínio | Candidatos a ativação cuja carga, proveniência e revisão atual passaram nos controlos dbt. |
| `pdkp_models.paperless_index_chunks` e `paperless_index_documentary_records` | Entrega, carga e chunk ou registo | Projeções dos candidatos validados para a transação de ativação do índice. |
| `ingestion.index_publications` | `batch_id` e `delivery_key` | Recibo da geração publicada, com versão Paperless, revisão, modelo e referências à observação e à carga. |
| `ingestion.index_chunks` e `index_documentary_records` | Geração e identidade do chunk ou registo | Índice e entidades documentais por geração, com evidência de página e vetores pgvector. |
| `ingestion.index_documentary_reviews` | Geração, tipo, entidade e ID de decisão | Decisões humanas, ator, momento e eventual ligação documental a inventário. |
| `ingestion.documentary_review_history` | ID original da decisão no domínio | Decisão, ator, momento, proveniência e evidência anterior quando recuperável. Uma revisão da primeira geração pode referenciar este ID depois de comprovada a equivalência. |
| `document_routes.index_batch_id` e `documents.sources.index_batch_id` | Domínio e documento Paperless | Marcadores do catálogo e da base do domínio. A API autoriza a leitura quando coincidem numa rota e fonte ativas. |

`ready` identifica uma revisão elegível para o processamento. `awaiting_archive`, `awaiting_ocr` e `awaiting_version` retêm a identidade enquanto faltam dados. `revoked` conserva o identificador da fonte e remove os digests e a revisão do inventário corrente. Este inventário contém apenas metadados. O arquivo mantém os originais e o texto OCR.

# Automação, Drive e utilização diária

O Paperless guarda os documentos, versões e originais e faz OCR. A Knowledge API e
o MCP consultam o índice PostgreSQL com as permissões atuais do Paperless.
O Airflow coordena a ingestão e a publicação dos índices.

```mermaid
flowchart LR
  D[Pasta Drive autorizada] --> I[Ingestão incremental dlt]
  U[Upload pelo Paperless] --> P[Arquivo e OCR]
  I --> P
  P --> H[Reconciliação home]
  P --> R[Reconciliação personal]
  H --> A[Índice home]
  R --> B[Índice personal]
  A --> K[Consulta com ACL atual]
  B --> K
```

## Ingestão e reconciliação

O DAG de ingestão recolhe a pasta Drive autorizada e os descendentes. A identidade
de leitura e os proxies OAuth e Drive precisam de aprovação no Airflow-Management.
A configuração da origem fica no ambiente autorizado. Para pastas adicionais,
rever separadamente o âmbito da recolha e a política de arquivo.

O registo de publicação no PostgreSQL associa o ID e a revisão do Drive ao hash
do original e ao documento e versão Paperless. Os retries confirmam a publicação
através da intenção persistida quando a resposta do Paperless se perde.
A indisponibilidade da origem mantém os originais e pede revisão.

Para PDF e imagens aplica-se a política de tipos do arquivo. O pipeline exporta
Google Docs em PDF e Google Sheets em XLSX. Formatos fora da política,
incluindo vídeo, ficam pendentes. As provas de ingestão sintética e a validação
necessária em produção estão no [runbook](../airflow/docs/runbook.md).

## Indexação e consulta

O aviso autenticado do Paperless antecipa a verificação de uma fonte. As agendas
dos reconciliadores detetam alterações e avisos perdidos. A preparação de páginas,
inferência privada na GPU e publicação de chunks, vetores e factos ocorrem por
domínio. A API aplica a ACL live e os factos documentais podem exigir revisão.

No [Paperless](PAPERLESS_GUIDE.md) consultas e classificas os originais, verificas
o OCR e revês permissões. No [portal e no MCP](DAILY_USE.md) pesquisas
as fontes dentro dos domínios autorizados e revês propostas quando tens esse
escopo. A leitura no domínio técnico da casa não concede acesso ao domínio
pessoal.

Os ensaios com fixtures usam destinos de desenvolvimento separados. A aceitação
em produção exige dados reais autorizados, execução agendada, o lineage no Marquez
e provas de versões, ACL e recuperação.

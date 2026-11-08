# KNOWLEDGE-DRIVE-010 — fronteira da descoberta Drive

Na descoberta da origem, um pedido ao conector Google Drive usou
`download_raw_file=true` e `include_base64=false` para um PDF. O resultado continha
uma referência privada de download servida pela infraestrutura do conector.
O campo de texto estava vazio e não havia base64; não foram apresentados texto
ou bytes documentais ao assistente nem executada inferência. A referência não
foi materializada localmente, importada no Paperless, enviada à PIF ou versionada.

Esse pedido devia ter ficado no percurso local pretendido. Foi interrompida a
utilização do download cloud, retirada a referência do armazenamento de sessão
do orquestrador e comunicado o ocorrido ao proprietário. Não existe nesta sessão
uma ferramenta que certifique retenção ou eliminação do artefacto interno do
conector; não se afirma apagamento remoto. Os originais Drive não foram alterados.

O inventário restante contém metadata, com ficheiros privados0600 e sem títulos,
IDs externos ou credenciais nos recibos públicos. A ingestão efetiva deverá ser
feita pela PIF no anfitrião, diretamente da origem Google autorizada. O conector
cloud de desenvolvimento fica limitado a metadata e não substitui a conexão
OAuth/read-only da PIF. Nenhum conteúdo documental será copiado para CI ou prompts.

Estado: **limite de privacidade da descoberta registado; fluxo de ingestão local
ainda NOT_RUN**. Isto não é inferência cloud nem uma certificação da retenção do
conector. A proposta e os pontos em aberto estão em
[automação e fontes](../AUTOMATION_AND_SOURCES.md).

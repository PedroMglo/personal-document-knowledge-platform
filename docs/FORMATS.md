# Formatos e limites verificados

O assunto do documento não limita o núcleo: cada domínio tem configuração,
modelo, permissões e base próprios. O formato, os conversores disponíveis e o
perfil de processamento determinam o que pode ser arquivado e indexado.
Importação no Paperless e extração inteligente pela PIF têm validações separadas.

| Formato / cenário | Arquivo Paperless real | PIF / IA local | Limite observado |
|---|---|---|---|
| PDF digital com texto | PASS | PASS, original_pages | Perfil explícito, páginas/checksum verificados |
| PDF digitalizado em português | PASS, OCR local | PASS, archive_pages | Ficha real de 83 páginas; interpretação textual focada em oito páginas |
| PNG | PASS, OCR e PDF arquivado | NOT_RUN nesta fixture | Original/hash/ACL/duplicado verificados |
| TIFF RGB com DPI válido | PASS, OCR e PDF arquivado | NOT_RUN nesta fixture | Fixture sintética com 300 DPI; 200 caracteres pesquisáveis |
| TXT UTF-8 português | PASS, texto pesquisável | NOT_RUN nesta fixture | Original preservado; nenhum PDF arquivado nesta configuração |
| EML | PASS no clone v4 | PASS no fluxo; factos aceites com processor candidato 1.1.1 | Conversão local, Typed Outputs, vetor1024, REST/MCP e fonte verificados |
| DOCX/XLSX/PPTX/ODT | PASS no clone v4 | PASS no fluxo; qualidade factual PARTIAL | Cinco formatos indexados; melhor ensaio aceita factos em quatro, com PPTX sem factos aceites |
| Plantas e tabelas densas | OCR disponível em PDF | FAIL no ensaio visual descrito | Qwen3-VL produziu zero entidades em duas tentativas na mesma página real |
| Outros formatos | NOT_RUN | NOT_RUN | Verificar parser/conversor e contrato antes de prometer suporte |

As fixtures TXT/TIFF/EML são inteiramente sintéticas e ficam em revisão, sem
aprovação de indexação. TXT e TIFF conservaram o SHA-256 do original e recusaram
um leitor sem ACL. O primeiro TIFF gerado tinha DPI=1 e falhou no OCR; a fixture
foi corrigida para 300 DPI, preservando a tentativa inicial, e o reteste passou.
Isto não altera qualquer documento pessoal nem certifica todos os TIFF possíveis.

Os comandos históricos abaixo destinam-se ao laboratório anterior. Depois da
migração, o guard recusa executá-los porque a porta18080 pertence à produção.
Para repetir Office usar apenas o clone e os comandos da secção seguinte.

Reprodução histórica no QA autorizado:

```sh
python -m scripts.e2e_format_import --formats txt tiff
# EML requer primeiro o conversor local operacional.
python -m scripts.e2e_format_import --formats eml
```

Resultados e tarefas privadas: local/e2e_real/format-import/. O script não envia
ficheiros a serviços externos, não concede aprovação de conhecimento e não
apresenta a importação como prova de inferência. Estas fixtures foram criadas
depois do checkpoint de restauro v3 e não estão incluídas retroativamente nele.

## Reteste Office/EML — 2026-11-02

O bloqueio de acesso Docker foi resolvido sem alterar cofres ou configurações
globais. Tika 3.3.1.0-full e Gotenberg 8.37.0 estão fixados por digest em
`config/office-images.example.env`. Executaram apenas na rede interna do clone
restaurado, sem portas no anfitrião. Os cinco formatos passaram importação real,
texto português, SHA-256 do original, PDF arquivado e recusa a leitor sem ACL;
um duplicado exato foi recusado sem aumentar a contagem de documentos.

```sh
# Apenas depois de preparar o clone v4 e arrancar os conversores locais:
.venv/bin/python -m scripts.e2e_office_restore
.venv/bin/python -m scripts.check_restore_isolation
.venv/bin/python -m scripts.check_office_source_untouched
```

Artefactos privados: `local/e2e_real/office-v4/`. As fixtures são sintéticas;
nenhuma inferência foi executada por este ensaio. Os conversores não foram
aplicados ao arquivo principal por este teste. A tarefa XLSX inicialmente expirou;
o reteste após corrigir aliases de rede passou. O peer Redis e o DNS real dos
conversores foram conferidos. Quatro IDs de tarefas conhecidos do ensaio não
aparecem no arquivo principal; contagem, três hashes originais e ausência das
fixtures no arquivo principal passaram. O teste não afirma auditar todo o
histórico de tarefas. O bloqueio EML anterior permanece documentado no histórico
do relatório E2E, tendo sido resolvido para esta fixture pelo reteste.

Para coleções heterogéneas, selecionar um perfil que valide todos os documentos
da coleção. Archive-pages exige PDF arquivado; original-pages exige PDF original
com texto. A opção always de geração do arquivo está preparada, mas preferências
existentes não foram alteradas. Não aplicar fallback silencioso entre perfis,
nem tratar texto OCR como leitura fiel de imagens, esquemas ou tabelas.

## PIF, IA e consulta dos cinco formatos — 2026-11-03

As cinco fixtures passaram agora pelo conector Paperless real, PIF0.5.0,
processor externo Knowledge, JSON Schema, Typed Outputs e routing PostgreSQL.
Cada ensaio produziu cinco chunks/vetores1024 e cinco chamadas LLM locais com
GPU comprovada. Os resultados foram conferidos por SQL, REST e cliente MCP real.
Nenhuma destas fixtures foi promovida às bases de produção.

| Modelo / processor | DOCX | XLSX | PPTX | ODT | EML | Formatos com factos aceites |
|---|---:|---:|---:|---:|---:|---:|
| Qwen3 8B / 1.1.0 | 0 | 2 | 1 | 4 | 0 | 3/5 |
| Qwen3.5 4B / 1.1.0 | 1 | 1 | 1 | 0 | 0 | 3/5 |
| Qwen3 8B / candidato 1.1.1 | 2 | 2 | 0 | 1 | 2 | 4/5 |

Uma nova inferência do candidato1.1.1 repetiu a cobertura4/5. São contagens de
propostas com evidência literal válida, não medidas de precisão/recall nem
aprovação humana. O candidato altera as instruções; mantém schema e validação
de evidência. Os wheels/manifests imutáveis estão em
`processors/document_ai/releases/`; não houve promoção automática.

Separadamente, cinco perguntas REST, uma por formato, receberam respostas com
fontes corretas e GPU local; MCP respondeu à pergunta PPTX com fonte/página,
mesmo sem factos aceites desse formato. A pergunta sobre número de série ausente
devolveu unknown/zero citações após a correção
[KNOWLEDGE-RAG-010](incidents/KNOWLEDGE-RAG-010.md). SQL permaneceu inalterado.

Artefactos privados: `local/e2e_real/office-pif-050*/result.json` e o apontador
`office-pif-050-qwen8-v111/consumption.latest.private.json`. Os testes foram
executados antes da informação de segurança PIF-SEC-2026-001 da COORD-007;
isto não autoriza promover o sandbox0.5 para código/parser não confiável.
Novos testes de processamento exigem a candidata corrigida revista.

Para reprodução futura, preparar um clone descartável com os mesmos contratos
e uma versão PIF revista; os drivers são `scripts.e2e_office_pif` e
`scripts.verify_office_consumption`. Dependências de QA são locais ao projeto:
`make qa-pif-env`. Não executar uma bateria de inferência para cada atualização
documental ou de imagem; repetir apenas o cenário afetado por uma mudança.

# Operação e administração

Estado atual: [execução2026-11-04](PRODUCTION_EXECUTION_20261104.md). Há reconciler
recorrente, opt-in por ACL/tags e backup diário coordenado. Consulta sem jobs:
`make production-status`. As credenciais runner/verifier são separadas, lidas
de diretórios RO por papel; a PIF é a autoridade de emissão/rotação/revogação.
A API/MCP não recebe credenciais control PIF. TTL7dias, aviso antes de24h;
o timer automático PIF está ativo e verifica renovação a cada5min,48h antes do
prazo, com15min de transição. `make renew-pif-credentials` foi
ensaiado pelo operador e, após adotar os diretórios, apenas informa essa autoridade.

Para as tarefas comuns, começa por [DAILY_USE.md](DAILY_USE.md) e
[PAPERLESS_GUIDE.md](PAPERLESS_GUIDE.md). Esta página conserva os procedimentos
administrativos, que exigem configuração e identidades autorizadas.
O [README](../README.md) distingue a instalação de produção dos perfis AI QA.

## Entrar e importar

Paperless local atual: http://localhost:18080. A password da conta labadmin foi
escolhida pelo proprietário e é preservada. Alteração no menu do utilizador →
**O meu perfil / My Profile** → Password/Confirm Password. Não enviar a password
ao assistente. /accounts/password/change/ não é a página correta nesta instalação.

Para recuperação pelo próprio utilizador, com entrada oculta no terminal:

```sh
docker exec -it pdkp-production-paperless-1 python manage.py changepassword labadmin
```

Importar pelo browser ou API Paperless. Esperar pela conclusão da tarefa e rever
OCR, owner, permissões e classificação. Upload aceite não é processamento concluído.
Não configurar uma pasta com originais como consume: o consumidor pode removê-los.
Usar API ou cópias temporárias; os documentos em teste Kbase permanecem intocáveis.

PDF/imagens e OCR português foram testados. Tika/Gotenberg locais estão
instalados; DOCX/XLSX/PPTX/ODT/EML passaram arquivo, PIF/IA/SQL e consulta em QA,
com qualidade factual parcial. TXT UTF-8 e TIFF com DPI válido também passaram
importação/pesquisa/ACL; a elegibilidade IA depende do arquivo PDF e dos caps.
Ver [matriz de formatos](FORMATS.md) para separar arquivo de processamento IA. Outros binários não são
automaticamente suportados. Não se afirma extração fiel de plantas/tabelas por OCR.

Na configuração3.4, archive_file_generation=auto pode omitir PDF arquivado de
documentos nativos. A instalação preparada usa always para uniformizar o perfil
archive-pages em coleções com PDFs/imagens. Rever também a configuração UI/API,
que prevalece sobre o ambiente. A opção de setup --archive-generation always
mostra plano; --apply é a intervenção explícita do operador. Nenhuma preferência
existente foi alterada por uma simples consulta. Na produção atual, always já
foi aplicado pelo procedimento autorizado. original-pages-ai-v1 continua disponível
para PDFs originais com camada de texto e proveniência física verificada.

## Classificar e autorizar conhecimento

O arquivo pode guardar documentos de qualquer assunto. Só indexar uma fonte após
aprovação explícita, numa política/domínio apropriados:

1. Owner autorizado, ACL por objeto para conta de processamento e leitores.
2. Etiquetas de destino do domínio e etiqueta de aprovação humana.
3. Ausência de Rever/Indexacao; nos domínios técnicos, Sensivel/Restrito é veto.
4. Contratos PIF, modelo, destino e perfil aprovados; fonte atual verificada.

Uma conta de manutenção da casa não deve receber contratos bancários. Domínios
restritos exigem opt-in, base e identidades próprias, Sensivel/Restrito e uma
aprovação diferente de Indexacao/Aprovada. Não retirar a marca de sensibilidade
para fazer uma pipeline passar. Ver [DOMAINS.md](DOMAINS.md).

## Processar e acompanhar

No ambiente de runtime previamente configurado, sem credenciais de migração:

```sh
knowledge doctor
knowledge sync --mode pif          # submete/polles; worker PIF é separado
knowledge sync --mode pif --watch 60
```

Configuração do binding: [PIF_INTEGRATION.md](PIF_INTEGRATION.md). Falhas mantêm a
fonte pending/failed e não ativam dados parciais. O catálogo pif_dispatches liga
snapshot e run; auditoria/logs privados da PIF identificam falhas e retries.
Repetir reconciliação é idempotente. O reconciler tenta todos os domínios mesmo
quando um deles falha e depois devolve erro agregado sanitizado; não deixa uma
falha no primeiro domínio impedir os restantes. A CLI usa PIF por defeito;
o modo legado exige --mode local. A alteração dos fontes precisa de nova imagem
antes de ficar ativa nos containers existentes. Reindexação administrativa altera o nonce,
submete nova versão e exige nova validação. Não resolver com INSERTs manuais.

make sync usa o modo pif. make sync-local é apenas a opção explícita legada.
O modo local legado só processa paperless-text-v1, com padrões determinísticos.
Não substitui extração inteligente nem é fallback de perfis AI. O worker invoca
LLM/embeddings locais com GPU e digest obrigatórios, sem fornecedor alternativo.

Mudança/revogação de conteúdo, classificação ou ACL fecha consultas live antes
do próximo sync. O snapshot seguinte retira derivados obsoletos. O inventário
humano não é apagado por uma reindexação; os factos documentais exigem fonte atual.

## Consultar e rever

UI/API local: http://localhost:18081. Introduzir um Bearer autorizado no campo
da UI; o token fica apenas em memória. Tokens do ambiente estão em ficheiros
privados 0600, nunca em URLs. Login Paperless e Bearer Knowledge são diferentes.
Um 401 significa credencial ausente/inválida; 403 indica falta de autorização.

Escolher domínio e consultar Pesquisa, Factos, Propostas, Inventário e Estado
conforme as capacidades disponíveis. Generic não exige divisões/equipamentos.
`/facts?state=any` inclui propostas/conflitos; o valor por defeito é confirmed.
Home distingue entidades documentadas do inventário fisicamente adotado.

Revisão humana exige escopo review e acesso à fonte atual. Confirmar uma proposta
documental não confirma instalação física. Informação desconhecida/contraditória
não pode ser convertida automaticamente em facto. Rejeitar conserva a auditoria.
Reprocessar não transfere a aprovação humana para outro run/fingerprint.

Para criar divisões reais da casa, usar a conta de migração apenas no comando
operacional e rever previamente os nomes:

```sh
knowledge property home 'Habitação'                    # UUID
knowledge room home PROPERTY_UUID cozinha 'Cozinha'   # registo canónico e views
```

REST com escopo write permite equipamentos, materiais/acabamentos, manutenção,
ocorrências, movimentos e relações documentais. Schemas por divisão são views
filtradas sobre dados canónicos, sem duplicar equipamentos.

## REST e MCP

REST v1: `/v1/domains`, `/v1/domains/{id}/search`, `/answer`, `/sources/{id}`,
`/facts`, `/documented-entities`, `/inventory`, `/maintenance`, `/proposals`.
OpenAPI autenticado em `/v1/openapi.json`. Estado/reindexação exigem admin.
Pesquisa lexical, semantic e hybrid aceita filtros/limites do contrato; fontes
incluem página física quando verificada. RAG local cita evidências e distingue
documentado, conflito e unknown. Ausência de evidência não autoriza uma invenção.

MCP stdio para qualquer agente independente:

```json
{"mcpServers":{"knowledge":{"command":"/ABS/REPO/.venv/bin/knowledge-mcp",
 "env":{"KNOWLEDGE_API_BASE":"http://127.0.0.1:18081",
        "KNOWLEDGE_API_TOKEN":"INJETAR_TOKEN_RESTRITO"}}}}
```

Há nove ferramentas: list_knowledge_domains, search_domain_knowledge,
get_document_evidence, search_domain_entities, get_home_inventory,
get_home_maintenance, get_documented_home_entities, answer_domain_question e
get_domain_documentary_facts. Confirmar os nomes por list_tools do cliente.
Não há SQL nem credenciais PostgreSQL. MCP HTTP em `/mcp` exige Bearer em todas
as chamadas; o MCP encaminha a identidade para REST. Ligações às fontes abrem
Paperless sob a sessão/permissões do leitor. HTTPS tailnet ainda não aplicado.

## Diagnóstico e atualização

`/healthz` é liveness sem segredos; não prova DB/IA funcionais. Usar doctor,
status autenticado, tarefas Paperless e auditoria PIF para disponibilidade real.
doctor verifica o catálogo, bases, contagens do índice/entidades e modelos por
digest/capacidade sem gerar texto ou carregar pesos. currently_loaded_on_gpu=false
significa que o modelo está descarregado da VRAM; não significa falta de instalação.
Inferência real continua a exigir GPU antes/depois de cada operação.
Se modelo/digest/GPU falham, a operação dependente de IA devolve 503 sem fallback.
Não trocar modelo ou dimensão sem revisão da configuração e reindexação.

Antes de atualizar: fixar imagem/versão, ensaiar migrações e contratos, parar
writers, guardar backup completo e provar restauro. Rollback usa bases+ficheiros+
imagem compatíveis. O portátil suspenso não serve nem processa; a reconciliação
repara eventos quando voltar. Não é prometida disponibilidade 24/7.

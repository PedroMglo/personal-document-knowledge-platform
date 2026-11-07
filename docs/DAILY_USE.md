# Rotinas diárias

[Início](../README.md) · [Guia do Paperless](PAPERLESS_GUIDE.md) ·
[Mapa do repositório](REPOSITORY_MAP.md) · [Produção](PRODUCTION.md)

## Escolher onde trabalhar

| Tarefa | Interface |
|---|---|
| Importar, classificar, corrigir metadados e ver originais | [Paperless privado](https://fedora.tailbdd92e.ts.net:8444/) |
| Consultar inventário e conhecimento já disponível | Portal Knowledge do perfil escolhido |
| Verificar fonte e página | Links de fonte no resultado; original abre no Paperless sob a tua conta |
| Rever propostas ou administrar | Identidade com os escopos adequados, não um token de leitura |
| Ligar um agente | MCP com identidade própria e domínios autorizados |
| Criar base/roles, trocar modelos ou aplicar migrações | Procedimento administrativo revisto; não é uma operação de importação diária |

O ambiente principal (`main`/`review`/`personal`, porta 18081) usa agora as novas
bases de produção. O reconciler está ativo, usa a PIF central e a NVIDIA e
processa apenas documentos autorizados por ACL, tags e política do domínio.
As bases começaram sem fontes aprovadas; os dados QA não são promovidos.
`ai-private` (18222) e `ai-generic` (18220) são validações IA QA. Os perfis facilitam
a consulta do que já existe; não promovem QA nem arrancam serviços ou indexações.

## Preparar o cliente local

Na instalação desta estação, `local/operator/profiles.json` já foi preparado com
referências às credenciais existentes. Para listar e verificar:

```sh
make help
make profiles
make links
make status
PDKP_PROFILE=ai-generic make links
PDKP_PROFILE=ai-generic make status
```

`make` sem argumentos mostra ajuda e não altera serviços. `status` faz um pedido
autenticado de descoberta de domínios, sem inferência. Não certifica produção,
OCR, PIF ou backup. Perfis e credenciais exigem proprietário atual e modo 0600.

Se o ficheiro de perfis ainda não existe **nesta instalação com credenciais já
criadas**, podes gerar apenas as referências:

```sh
.venv/bin/python -m knowledge.operator init
```

O comando recusa substituir perfis existentes e não roda credenciais. Numa
instalação nova, usa `config/operator.example.json` como modelo de um ficheiro
privado em `local/operator/` (diretório 0700, ficheiro 0600). Revê URLs, domínio e
referência de token. O exemplo `personal` não cria esse domínio. Usa `token_env`
ou `token_file`+`token_key`; nunca ambos. `PDKP_OPERATOR_CONFIG` escolhe outro ficheiro.

O cliente aceita loopback numérico e HTTPS `*.ts.net`; recusa endpoints externos,
redirecionamentos e proxies do ambiente. A referência Tailscale deve apontar
para o teu serviço autorizado. `localhost` é apenas uma conveniência nos links
para abrir no browser; os perfis usam `127.0.0.1`.

## Importar e incluir conhecimento

1. Importa pelo Paperless e espera pelo OCR.
2. Revê tipo, datas, correspondente, tags, owner e ACL.
3. Para apenas arquivar, não é necessário conceder indexação.
4. Para um domínio já configurado, aplica a política aprovada e remove o veto de
   revisão apenas depois de rever. Informação sensível exige rota restrita própria.
5. Acompanha a sincronização. A nova configuração AI precisa do binding aprovado,
   PIF API/worker e gateway local operacionais. Uma tag isolada não cria pipeline.
6. Revê propostas antes de as usar como conhecimento confirmado.

O perfil `indexing` e os bindings já estão ativos nesta produção. O sync legado
foi parado; o percurso diário usa só a PIF central. Não executar os
scripts `e2e_*` como importação diária; são ferramentas de ensaio com dados e destinos próprios.

## Pesquisar e perguntar

Abre o [portal privado](https://fedora.tailbdd92e.ts.net:8445/). Para obter o token
do teu perfil, executa **tu no terminal desta estação**. O caminho `-C` permite
fazê-lo a partir de qualquer pasta, incluindo `sysworkspace`:

```sh
make -C /home/pmglo/_projects/personal-document-knowledge-platform portal-token
# Perfil com revisão/administração, se essa for a operação pretendida:
PDKP_PROFILE=review make -C /home/pmglo/_projects/personal-document-knowledge-platform portal-token
```

Copia o valor para **Token pessoal** e clica **Ligar**. Não é a password do
Paperless. O comando recusa pipes/redirecionamentos e não faz chamadas de rede.
Não envies o valor para o chat, logs ou agentes de outros domínios. Em outro
dispositivo, transfere a credencial por um canal privado, por exemplo o teu cofre.
No terminal, os restantes comandos e o wrapper MCP já leem a referência privada
sem ser necessário mostrar o token.

No portal, escolhe domínio, escreve a pergunta e usa **Pesquisar**. Os modos são
**Textual**, **Semântica** e **Híbrida**. Para uma resposta com geração, usa
**Perguntar à IA local**, num perfil que tenha esse modelo configurado.

No terminal, exemplos com os dados sintéticos do perfil genérico:

```sh
.venv/bin/python -m knowledge.operator --profile ai-generic domains
.venv/bin/python -m knowledge.operator --profile ai-generic search "telescópio" --mode lexical
.venv/bin/python -m knowledge.operator --profile ai-generic search "observação astronómica" --mode semantic
.venv/bin/python -m knowledge.operator --profile ai-generic search "bicicleta" --mode hybrid
.venv/bin/python -m knowledge.operator --profile ai-generic ask "Que informação existe sobre o telescópio?"
.venv/bin/python -m knowledge.operator --profile ai-generic facts --state any
```

`search` usa o modelo de embeddings nos modos semântico/híbrido; `ask` pode
invocar o LLM na GPU e demorar mais. As saídas podem conter conteúdo privado no
perfil real: consulta-as localmente, não as copies para tickets/prompts externos.
O cliente não grava as respostas automaticamente. Ausência de evidência deve ser
apresentada como desconhecido; divergências devem ser verificadas nas fontes.

Para o perfil da casa, `documented` lista entidades documentais e `source ID`
consulta uma referência autorizada. `ID` é o ID numérico Paperless real, não uma
posição nos resultados. `--domain` permite escolher outro domínio **já autorizado**;
não amplia permissões. `facts` pertence à capacidade do adaptador genérico e não
substitui as entidades documentais da casa.

## Rever propostas e manter o inventário

No portal há separadores **Inventário, Manutenção, Propostas, Entidades documentais,
Factos documentais e Estado**. As capacidades e a identidade determinam o que
consegues consultar ou alterar. Usa o perfil `review` apenas para operações que
essa identidade possa executar; ele não recebe acesso automático às bases AI QA.

Ao rever, abre a fonte/página, confirma o texto e regista a decisão com a identidade
autorizada. Distingue informação prevista, documentada, contraditória, desconhecida
e fisicamente confirmada. Confirmar uma afirmação documental não cria, por si,
a prova de que compraste/instalaste o equipamento. O inventário canónico e as
intervenções humanas têm operações próprias e auditadas.

Uma fonte atualizada precisa de revalidação. Revogar acesso no Paperless deve
bloquear novas consultas imediatamente, mesmo antes de o reconciler retirar os
chunks antigos. Se o estado da fonte não é verificável, o acesso falha fechado.

## Ligar um agente por MCP

Obtém a configuração sem copiar o valor do token para o JSON:

```sh
.venv/bin/python -m knowledge.operator --profile ai-generic mcp-config
```

Integra o objeto `mcpServers` na configuração do cliente MCP compatível. O comando
aponta para o Python do projeto e para `mcp-stdio`: ao arrancar, lê a credencial
privada e passa ao servidor só a configuração necessária à API. Não fornece DSNs,
password Paperless ou credenciais do writer PIF. O processo do agente na estação
precisa de poder ler o ficheiro privado; não partilhes o token com outros agentes.

As ferramentas permitem descobrir domínios, pesquisar, consultar fontes, inventário,
factos documentais e respostas locais. A disponibilidade depende das capacidades
do domínio. Por defeito são ferramentas de consulta; alterações/revisão usam as
operações autorizadas da API. Um cliente MCP não deve ligar diretamente ao PostgreSQL.

Para agentes noutro dispositivo, usa MCP HTTP com Bearer próprio através do
acesso privado HTTPS aprovado; não reutilizes URLs loopback do perfil local.
Consulta [TAILSCALE.md](TAILSCALE.md). O IAM global não é uma dependência atual.

## Fechar a sessão e diagnosticar

No portal usa **Sair**; o token introduzido fica apenas na memória da página.
Confirma o perfil com `make links` quando apareçam dados inesperados. Não confundas
password Paperless, token Knowledge e credenciais PIF.

| Resultado | Próximo passo |
|---|---|
| HTTP 401 | Token ausente, inválido ou expirado; verificar identidade sem publicar a credencial |
| HTTP 403 | Domínio/escopo/fonte sem autorização; não contornar com um token mais amplo |
| HTTP 404 | Objeto, rota ou capacidade indisponível no perfil escolhido |
| HTTP 503 | Dependência/modelo local ou fonte indisponível; sem fallback cloud |
| Pesquisa sem resultados | Rever OCR, aprovação, vetos, fonte atual e entrega PIF; não reimportar cegamente |

Backups, atualizações, diagnóstico aprofundado e arranque aprovado estão em
[OPERATIONS.md](OPERATIONS.md), [BACKUP_RESTORE.md](BACKUP_RESTORE.md) e
[PRODUCTION.md](PRODUCTION.md). Não uses `lab-down`, `docker rm` ou purgas como
rotina de manutenção do teu arquivo.

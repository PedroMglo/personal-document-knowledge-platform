# Personal Document & Knowledge Platform

[Repositório privado](https://github.com/PedroMglo/personal-document-knowledge-platform) ·
[CI/CD e versões](docs/CI_CD.md) · [Changelog](CHANGELOG.md)

O teu arquivo pessoal para manuais, garantias, faturas, contratos, veículos,
projetos e outros documentos nos [formatos suportados](docs/FORMATS.md).
O **Paperless guarda os documentos e faz OCR**. O **Airflow** coordena a ingestão
do Drive autorizado e a publicação do índice, com inferência local na GPU.
A **Knowledge API e o MCP** consultam o PostgreSQL, com fontes e permissões
verificadas no Paperless.

**Começar:** [Abrir Paperless](https://fedora.tailbdd92e.ts.net:8444/) ·
[Guia do Paperless e das tags](docs/PAPERLESS_GUIDE.md) ·
[Rotinas diárias](docs/DAILY_USE.md) · [Índice da documentação](docs/README.md)

O percurso da ingestão e indexação está em [Automação, Drive e origens
autorizadas](docs/AUTOMATION_AND_SOURCES.md). O [runbook](airflow/docs/runbook.md)
indica as provas necessárias antes da promoção em produção.

## Usar no dia a dia

1. Abre o Paperless e entra com a tua conta. Na instalação atual, o utilizador é
   `labadmin`; a password é a que escolheste. A password do Paperless é diferente
   do token da Knowledge API.
2. Faz upload ou arrasta uma **cópia** do documento. Espera que o processamento
   termine e confirma se o texto OCR está legível. Não uses a pasta dos teus
   originais como diretório de consumo.
3. Dá um título útil, escolhe o tipo de documento, o correspondente e as etiquetas
   necessárias. Confirma proprietário e permissões. Para simplesmente arquivar e
   pesquisar no Paperless, não precisas de criar um domínio Knowledge.
4. Para incluir o documento numa base de conhecimento já configurada, revê a
   política desse domínio. Na rota técnica da casa, a combinação habitual é
   `KB/Casa` + `Indexacao/Aprovada`, retirando `Rever/Indexacao` depois da revisão.
   `Sensivel/Restrito` impede essa rota. A partilha por grupos de leitura é uma
   condição adicional, explicada no guia. Consulta o significado das
   [tags existentes](docs/PAPERLESS_GUIDE.md#etiquetas-que-ja-existem).
5. Consulta pelo portal ou por um agente com identidade própria. Abre as fontes
   para conferir a resposta. Revê propostas da IA antes de as tratar como factos
   confirmados; equipamento documentado não significa equipamento instalado.

Os dados e as permissões do Paperless ficam no arquivo existente. O estado da
produção anterior e os recibos associados estão no
[histórico de produção](docs/PRODUCTION_CUTOVER.md). A disponibilidade desta
revisão verifica-se pelo recibo GitOps do gestor e pelas execuções em produção.

## Onde abrir e qual perfil escolher

| Serviço/perfil | Endereço | Para que serve atualmente |
|---|---|---|
| Paperless | https://fedora.tailbdd92e.ts.net:8444/ | Arquivar, OCR, classificar e abrir originais |
| `main` | https://fedora.tailbdd92e.ts.net:8445/ | Consulta `home` na base nova; inicialmente vazia |
| `review` | https://fedora.tailbdd92e.ts.net:8445/ | Revisão/administração autorizadas de `home` e `personal` |
| `personal` | https://fedora.tailbdd92e.ts.net:8445/ | Conhecimento genérico de qualquer tema, numa base própria |
| `ai-private` | http://localhost:18222 | Prova IA restrita com um documento real; QA |
| `ai-generic` | http://localhost:18220 | Prova IA de outro tema, com dados sintéticos; QA |

Os URLs HTTPS exigem ligação à tailnet. Os perfis QA e as portas 18080–18082
continuam locais à estação; `localhost` noutro computador refere-se a esse
outro computador. Consulta o [guia Tailscale](docs/TAILSCALE.md). Não há Funnel.

O portal Knowledge pede **Token pessoal → Ligar**. Usa um token emitido para a tua
identidade e permissões, nunca uma password PostgreSQL. No terminal, o cliente
local usa referências a credenciais sem as colocar nos comandos:

```sh
make help
make profiles
make links
make status
make -C /home/pmglo/_projects/personal-document-knowledge-platform portal-token
# executar tu no terminal; copiar apenas para o portal
make production-status   # na estação: serviços, modelos, GPU, recorrência e backup
PDKP_PROFILE=ai-generic make status
.venv/bin/python -m knowledge.operator --profile ai-generic search "telescópio" --mode lexical
```

Os perfis desta instalação estão em `local/operator/profiles.json` (0600) e apenas
referenciam os ficheiros privados de credenciais. `status` verifica autenticação e
domínios, sem inferência. Numa instalação nova, seguir a
[preparação do cliente](docs/DAILY_USE.md#preparar-o-cliente-local).

`make -C` funciona mesmo que o terminal esteja em `sysworkspace` ou noutra pasta.
Os restantes exemplos pressupõem o terminal na raiz deste projeto.

## Como tudo se liga

A aplicação consulta os índices PostgreSQL por domínio. A API confere a versão e
a autorização atual no Paperless antes de devolver conteúdo. O arquivo retém
os originais e o Airflow publica o índice depois de validar a geração.
Ver a [arquitetura Airflow](airflow/docs/architecture.md).

## Agentes e MCP

Para obter uma configuração local sem embutir o token no JSON do agente:

```sh
.venv/bin/python -m knowledge.operator --profile ai-generic mcp-config
```

O resultado aponta para um servidor MCP `stdio` que lê a credencial local ao
arrancar. Cada agente deve ter uma identidade com o mínimo de permissões.
Também existe transporte MCP HTTP autenticado. Ver
[exemplos e permissões](docs/DAILY_USE.md#ligar-um-agente-por-mcp).

## Organização e operação

| Preciso de… | Documento |
|---|---|
| Entender tags, tipos, campos e permissões do Paperless | [PAPERLESS_GUIDE.md](docs/PAPERLESS_GUIDE.md) |
| Importar, pesquisar, rever propostas e ligar agentes | [DAILY_USE.md](docs/DAILY_USE.md) |
| Encontrar código, contratos, migrações e configurações | [REPOSITORY_MAP.md](docs/REPOSITORY_MAP.md) |
| Criar um domínio para outro projeto/tema | [DOMAINS.md](docs/DOMAINS.md) |
| Instalar, atualizar e preparar produção | [PRODUCTION.md](docs/PRODUCTION.md), [OPERATIONS.md](docs/OPERATIONS.md) |
| Configurar ingestão, indexação e deploy | [Runbook Airflow](airflow/docs/runbook.md) |
| Fazer backup e restauro | [Procedimento Airflow](airflow/docs/runbook.md#backup-e-restauro-da-aplicação-airflow) |
| Consultar os ensaios e a aceitação | [Runbook Airflow](airflow/docs/runbook.md#ensaio-do-dag), [histórico E2E](E2E_VALIDATION_REPORT.md) |

## Desenvolvimento

Python 3.11+, uv e Docker/Compose existentes. Cada projeto gere as suas dependências;
os ambientes usam apenas os destinos PostgreSQL aprovados.

```sh
make setup       # venv local e dependências fixadas no lockfile
make preflight   # diagnóstico sem alterações
make validate    # requer registry local/KNOWLEDGE_CONFIG configurado
make test        # testes unitários, sem documentos privados
make lint
make diagrams    # regenera SVG/PNG, sem rede nem IA
make docs-check  # verifica ligações e artefactos da documentação
```

Os comandos `lab-*` são ferramentas de ensaio. **Não repetir `lab-import` nem
bootstrap para arrancar o arquivo existente**: há documentos privados nesse ambiente.
O ensaio de recuperação usa o procedimento Airflow de restauro isolado.
Configuração, segredos, resultados privados e modelos ficam fora dos fontes,
sob `local/` ou nos volumes aprovados. Mudanças no anfitrião/rede seguem o processo
`sysworkspace`, com autorização e recuperação.

Git foi inicializado nesta workspace e o remoto privado foi criado para a
primeira entrega versionada. Os pacotes de fontes anteriores são históricos;
uma release só é considerada publicada quando tag, assinatura e workflow forem
verificados no repositório real.

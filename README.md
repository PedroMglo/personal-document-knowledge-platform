# Personal Document & Knowledge Platform

[Repositório privado](https://github.com/PedroMglo/personal-document-knowledge-platform) ·
[CI/CD e versões](docs/CI_CD.md) · [Changelog](CHANGELOG.md)

O teu arquivo pessoal para manuais, garantias, faturas, contratos, veículos,
projetos e outros documentos nos [formatos suportados](docs/FORMATS.md).
O **Paperless guarda os documentos e faz OCR**. A **PIF processa o conteúdo
autorizado com IA local na GPU** e encaminha os resultados para bases PostgreSQL
independentes. A **Knowledge API e o MCP** permitem consultar esses dados com
fontes e permissões verificadas. A casa é um dos domínios possíveis.

**Começar:** [Abrir Paperless](https://fedora.tailbdd92e.ts.net:8444/) ·
[Guia do Paperless e das tags](docs/PAPERLESS_GUIDE.md) ·
[Rotinas diárias](docs/DAILY_USE.md) · [Índice da documentação](docs/README.md)

[Automação, Drive e origens autorizadas](docs/AUTOMATION_AND_SOURCES.md) explica
o percurso sem comandos diários e distingue os componentes ativos da integração
Drive ainda por fechar com a PIF. A versão `v0.3.0-rc.1` já passou o CI/dev e foi
publicada; a aceitação integral de documentos longos continua pendente.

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

**Estado atual — 2026-11-07:** a execução até produção está autorizada.
O serviço diário voltou a terminar com sucesso depois da recuperação de uma
recusa PIF anterior à captura. O backup fresco está cifrado e verificado no
SanDisk, o reconciler retomou e o diagnóstico devolveu `READY`.
O acesso autenticado ao portal também foi confirmado por ti noutro dispositivo.
O ensaio integral do PDF83páginas atingiu o orçamento de inferência e foi
cancelado. A PIF está a receber o pedido aprovado de suporte configurável3h e
retoma; a release estável fica bloqueada por esse ensaio. Ver
[incidente009](docs/incidents/KNOWLEDGE-AI-BUDGET-009.md).
**Delta do backup coordenado:** o novo callback oficial passou captura,
cifra/cópia SanDisk e retoma; a agenda está novamente ativa. Os checkpoints
anteriores estão preservados. Ver
[estado deste delta](docs/COORDINATED_BACKUP.md).
Paperless, API e MCP já estão nas quatro bases
novas do PostgreSQL existente, com mTLS. O arquivo preserva todos os documentos (17 visíveis à identidade de verificação) e
a tua conta/password. O reconciler está **ativo**. Os domínios `home` e
`personal` concluíram as primeiras execuções na PIF central e continuam sem
fontes autorizadas: as ACL dos documentos privados foram preservadas.
O percurso final PIF/IA/GPU/SQL/REST/MCP passou em dois domínios sintéticos;
a prova com documentos reais está nos perfis QA. A cobertura da extração
permanece parcial e requer revisão humana.
O acesso HTTPS Tailscale está aplicado e o login Paperless foi confirmado
também noutro dispositivo da tailnet.
Estado detalhado: [PRODUCTION_CUTOVER.md](docs/PRODUCTION_CUTOVER.md).
Office/EML já passaram o fluxo PIF/IA/SQL e consultas com fontes em QA;
a qualidade de extração continua parcial. A PIF tem agora o controlo PostgreSQL
preparado e API/worker centrais promovidos pelo respetivo owner à candidata
revista0.6.0. O runtime GPU definitivo passou inferência e isolamento.
O backup diário está agendado para03:15, com atraso até5min. O primeiro arquivo
foi cifrado, copiado para o SanDisk e restaurado em quatro bases QA novas,
com todos os dados e sequências conferidos. A PIF gere as credenciais, lidas de
quatro diretórios por papel em modo só de leitura, com rotação automática pela
PIF. Confirmaste a chave de produção guardada no KeePassXC; a chave dos testes
antigos continua sem confirmação e não é necessária para estes backups diários.
Ver [execução de produção atual](docs/PRODUCTION_EXECUTION_20261104.md).
Ver [chaves e recuperação](docs/RECOVERY_KEYS.md).
O novo pedido do proprietário autoriza o fecho versionado/publicação desta
Knowledge Platform. A suspensão própria da PIF permanece. Alterações persistentes
do anfitrião mantêm o processo e commits focados em sysworkspace.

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

[![Arquitetura completa](docs/architecture/assets/platform.png)](docs/architecture/assets/platform.svg)

[Abrir diagrama com zoom](docs/architecture/index.html) ·
[SVG vetorial](docs/architecture/assets/platform.svg) ·
[Arquitetura e fluxos detalhados](docs/ARCHITECTURE.md)

Os agentes consultam **API/MCP sobre o conhecimento PostgreSQL**. A API verifica
a autorização atual no Paperless antes de recuperar conteúdo; os originais
continuam no Paperless. A PIF é o motor externo de execução e encaminhamento.
Esta plataforma fornece políticas, modelos de domínio, processors próprios,
proveniência e consulta. Não existe um segundo motor PIF.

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
| Integrar a PIF e conhecer os contratos | [PIF_INTEGRATION.md](docs/PIF_INTEGRATION.md) |
| Fazer backup e restauro | [BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md) |
| Saber o que foi realmente validado | [Relatório E2E](E2E_VALIDATION_REPORT.md), [PIF 0.5](docs/PIF_0_5_VALIDATION.md) |

## Desenvolvimento

Python 3.11+, uv e Docker/Compose existentes. Cada projeto gere as suas dependências;
não se instala outro servidor PostgreSQL de produção. A PIF é um projeto separado.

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
`lab-restore` antigo foi desativado; usar o procedimento revisto de restauro isolado.
Configuração, segredos, resultados privados e modelos ficam fora dos fontes,
sob `local/` ou nos volumes aprovados. Mudanças no anfitrião/rede seguem o processo
`sysworkspace`, com autorização e recuperação.

Git foi inicializado nesta workspace e o remoto privado foi criado para a
primeira entrega versionada. Os pacotes de fontes anteriores são históricos;
uma release só é considerada publicada quando tag, assinatura e workflow forem
verificados no repositório real.

# MISSÃO PARA O SEGUNDO AGENTE — PERSONAL DOCUMENT & KNOWLEDGE PLATFORM

Assume o papel de **Principal Software Architect, Senior Backend/Data Engineer, DevSecOps Engineer e AI/RAG Engineer**. Tens a responsabilidade de **implementar, testar e preparar para utilização real**, de ponta a ponta, a minha plataforma pessoal de documentação e conhecimento.

**Isto é uma ordem de desenvolvimento, não um pedido para produzir apenas diagramas, análises ou scaffolding.** Trabalha autonomamente no repositório deste projeto, toma decisões técnicas fundamentadas e avança por fases, corrigindo erros até demonstrares fluxos reais. Não declares funcionalidades concluídas com mocks ou apenas com documentação.

## 0. Contexto obrigatório e fronteira com o outro agente

Tenho uma instalação **PostgreSQL pessoal existente**, uma máquina **Fedora** com configuração de rede sensível (**Tailscale e Proton VPN em simultâneo**), e vários projetos próprios. Quero **um único Paperless-ngx**, que funcione como **arquivo documental central** para documentos de qualquer área da minha vida ou de qualquer projeto, e **bases de conhecimento PostgreSQL independentes por domínio**, com `pgvector`, dados estruturados, relações e pesquisa para humanos e agentes.

O primeiro domínio concreto é `home_knowledge` (documentação técnica, inventário e manutenção do meu apartamento), com **um schema PostgreSQL por divisão**, sem duplicar os registos canónicos. Os domínios futuros podem ser, por exemplo, veículos, projetos técnicos ou outros assuntos — **não os cries antecipadamente**.

**Um OUTRO agente está a desenvolver em paralelo a Personal Ingestion Framework (PIF)**, como projeto separado: motor genérico de ingestão/ETL, conectores, Processor Registry, execução SQL pontual autorizada, pipelines temporárias/permanentes, CLI/SDK/API, workers, retries e observabilidade genérica.

- **Este projeto é dono** do Paperless, arquivo documental, experiência de organização, taxonomia, registo de domínios, políticas de encaminhamento documental, modelos de conhecimento, schemas e migrações das bases de domínio, pesquisa híbrida, proveniência, revisão de factos, Knowledge API e MCP.
- **A PIF é dona** da execução ETL genérica, processors instaláveis, conectores reutilizáveis, motor genérico de pipelines e SQL executor. NÃO implementes uma segunda PIF escondida neste projeto.
- Define **um contrato de integração versionado** com a PIF, usando APIs/SDK/eventos e interfaces próprias. Não assumes endpoints futuros da PIF como existentes: descobre o estado real ou cria contratos propostos e testes de contrato.
- A entrega **não pode ficar bloqueada** se a PIF ainda não estiver pronta: permite uma **via mínima, local e explícita para indexar documentos de teste** (sem criar um segundo engine genérico). Quando a PIF estiver disponível, a mesma entrada/saída deve funcionar pelo adaptador PIF.
- A futura **central IAM global fica fora de âmbito**. Ainda assim, autenticação, autorização, isolamento entre domínios, auditoria e privilégios mínimos são obrigatórios desde o primeiro dia.

## 1. Material existente: começa por auditar, não reescrever às cegas

O starter anterior chama-se **`personal-document-knowledge-platform-v1.2`**. Localiza-o no workspace ou no pacote entregue e lê na íntegra:

- `README.md`
- `docs/MULTI_DOMAIN_ARCHITECTURE.md`
- `docs/PAPERLESS_TAXONOMY.md`
- `docs/IMPLEMENTATION_PHASES.md`
- `docs/ARCHITECTURE.md`
- `docs/DEVELOPMENT_BRIEF.md`
- `contracts/knowledge-source-v1.schema.json`
- `config/domains.example.yaml`
- `db/migrations/001_foundation.sql`
- `scripts/add_room.py`
- `deploy/compose.yaml` e respetiva configuração.

Consulta também **`PedroMglo/sysworkspace`**, especialmente os domínios de rede, containers, autenticação, `docs/AUTOMATION-SERVICES.md` e as regras de propriedade dos serviços. O sysworkspace é gestor do anfitrião; **não passes a gerir ou substituir o que ele já controla**. Se encontrares serviços externos, preserva-os. A instalação PostgreSQL e a stack de automação existentes podem ter owners e configurações fora desse repositório.

Verifica o estado efetivo da máquina **apenas por operações de leitura no preflight**. O starter é um desenho inicial, não uma prova de que serviços já foram instalados. Regista problemas e corrige migrações, nomes, isolamento, dependências e vulnerabilidades descobertas; preserva contratos de utilização quando apropriado.

## 2. Arquitetura alvo — um Paperless e N domínios de conhecimento

### Arquivo documental central

**Uma única instância Paperless-ngx**, com UI web, upload por browser/telemóvel/pasta de importação/API, organização, OCR, versionamento, pesquisa documental, permissões nativas e ficheiros persistentes. Todos os documentos originais ficam sob gestão do Paperless; **não guardes PDFs grandes como blobs no PostgreSQL de conhecimento**.

O Paperless usa a base lógica `paperless` na instância PostgreSQL existente e um broker Redis-compatible (preferir Valkey em deployment isolado). Não instalar um segundo servidor PostgreSQL de produção.

### Camada global de catálogo

Cria uma camada neutra **`knowledge_control`**, preferencialmente numa pequena base lógica própria **da mesma instância PostgreSQL**, para o catálogo de domínios, configurações efetivas, referências de documentos, políticas e revisões de encaminhamento, cursores de sincronização, estado das indexações e eventos auditáveis. Documenta o custo/benefício desta terceira base lógica face ao starter v1.2 e evita usá-la como um armazém monolítico de conteúdos. Prepara a criação real apenas depois da verificação e autorização da instância.

### Bases de conhecimento por domínio

Inicialmente, apenas `home_knowledge`. Domínios adicionais têm bases lógicas próprias (que poderão ou não precisar de `pgvector`) e são criados quando há necessidade real. Cada domínio é dono dos seus modelos de dados, migrações, políticas de leitura, extração e revisão. **Não assumas foreign keys nativas entre bases PostgreSQL**: usa referências externas estáveis e validações pela aplicação.

`home_knowledge` preserva:

- `core`: propriedades, divisões, equipamentos, materiais/acabamentos, incidentes, manutenção, relações e inventário normalizado;
- `documents`: documentos indexados, referências Paperless, versões, fragmentos e associações a entidades;
- `search`: embeddings com `pgvector`, configurações de modelos e pesquisa híbrida;
- `ingestion`: staging, propostas, estados e sincronização específica do domínio, sem replicar o engine genérico da PIF;
- `audit`: proveniência, revisões e mudanças;
- **um schema por divisão real** (`cozinha`, `sala`, `suite`, etc.), criado por registo controlado e composto principalmente por **views filtradas de `core`**. Os nomes são configuráveis, não presumidos a partir de uma planta não confirmada. Mover um equipamento entre divisões não duplica a sua identidade nem apaga o histórico.

Uma mesma fonte pode relacionar-se com várias entidades e, se expressamente autorizado, com vários domínios. **Schemas de divisões são organização lógica, não isolamento de segurança.**

## 3. Instalação e configuração do Paperless

Prepara deployment reproduzível, com versões de imagens fixadas e verificadas, volumes persistentes, health checks e variáveis/secrets adequados. Prioriza Docker Compose ou Podman se o ambiente já o justificar; respeita SELinux/UID/GID e a configuração existente. Paperless e Valkey podem estar em containers; **a instância PostgreSQL de produção existente fica fora do Compose**.

Suporta OCR português e documentos em outros idiomas; confirma as restrições de instalação das línguas em ambientes rootless. Para tipos de documento não suportados nativamente, avalia os conversores oficiais opcionais (como Tika/Gotenberg) sem prometer ingestão de qualquer binário. Tipos não suportados devem ter erros claros e um percurso de conversão aprovado.

Implementa a taxonomia por tags, tipos, correspondentes e campos personalizados, com estados de classificação `rever`, `aprovado para domínio X` e `sensível/restrito`. **Tags nunca substituem permissões.** Mantém o Paperless como única interface de arquivo e edição de documentos; não desenvolvas outro DMS completo.

Verifica a API do Paperless da versão realmente instalada, incluindo versionamento, permissões por objeto, conteúdo, versões, paginação, tarefas e eventos/workflows. Usa **a API REST pública** para integrações, nunca as tabelas internas da BD Paperless.

## 4. Routing, ciclo de vida, sincronização e PIF

Define um **Domain Registry** declarativo e validado: domínio, DB target via referência segura, tags/metadados de elegibilidade, classificação, perfil de indexação, modelo de embeddings, regras de segurança, migrations/adaptador e capacidades de consulta. Versão de política explícita. `default: deny`.

Desenvolve um router que recebe notificações Paperless como **hints**, consulta a API para confirmar estado e autorizações, decide destinos autorizados e publica trabalhos versionados através da interface de integração com PIF. Uma reconciliação periódica com cursores/backfill deve reparar eventos perdidos, alterações de versão, metadados, direitos, estado de reciclagem e eliminação.

Contrato de evento mínimo (versionado): `event_id`, `source_system`, `paperless_document_id`, `version_id` ou impressão digital real, `metadata_revision`, `route_revision`, `target_domain`, `processing_profile`, `idempotency_key`, `correlation_id` e nível de sensibilidade. **Não fabriques hashes, versões ou páginas.** O contrato de saída associa chunks, embeddings, metadados, entidades propostas, evidência e estado ao documento/versão/domínio.

Operações devem ser idempotentes e consistentes perante retries, falhas, atualização de documento e remoção. A substituição de um índice deve impedir que chunks antigos continuem visíveis após a ativação da nova versão. Quando a autorização é revogada, o documento deve deixar de ser visível na pesquisa **assim que a revogação é detetada**, sem esperar pela conclusão da limpeza física. Quando o estado de permissão não pode ser comprovado, **falhar fechado**.

O router **não** deve poder transformar um documento sensível numa fonte acessível a todos apenas por possuir a tag correta. Definir revisão humana ou política determinística aprovada para entradas elegíveis e vincular a elegibilidade às autorizações reais.

## 5. Indexação, pesquisa e conhecimento estruturado

A prioridade é **PostgreSQL + pgvector nas bases de conhecimento**, com embeddings locais e consulta eficaz por humanos e agentes. O Paperless já pode ter funcionalidades nativas opcionais de IA/RAG e um índice próprio; **avalia-as, mas evita manter dois índices completos por defeito** sem justificação mensurável. O nosso índice `pgvector` é necessário quando escolhemos pesquisa unificada sobre documentos e conhecimento estruturado de vários domínios. Mantém o RAG nativo do Paperless opcional/desligado inicialmente, salvo evidência concreta em contrário.

Implementa chunking estável e versionado, extração de texto e metadados, suporte a português/multilingue, registo de modelo, dimensão dos vetores, revisão de embeddings, hashes para reindexação e controlo de versões. Usa full-text search PostgreSQL e pesquisa vetorial exata inicialmente, introduzindo HNSW apenas quando os benchmarks justificarem. Faz ranking híbrido com filtros de autorização **antes** do ranking.

A camada estruturada deve extrair **propostas de factos** (material, fabricante, modelo, garantia, instruções de manutenção, localização, etc.) com evidência. Cria estados `proposto`, `confirmado`, `rejeitado`, `em conflito`, `desatualizado` e fluxo de revisão simples. Não permitas que um LLM transforme automaticamente um palpite em facto confirmado. Evidência documental deve incluir ID, versão, trecho e página **apenas quando verificada**; nunca inventar referências.

Factos confirmados podem permanecer no inventário quando um documento desaparece, mas ficam marcados com proveniência indisponível/desatualizada para revisão. Não apagar objetos reais só por ter sido eliminado um PDF.

## 6. Consulta universal: API e MCP desde o primeiro ciclo funcional

Desenvolve uma **Knowledge API versionada, documentada e autenticada**, com operações como:

- listar domínios visíveis ao chamador e o respetivo estado;
- pesquisar documentos e entidades num domínio (`lexical`, `semantic`, `hybrid`);
- obter a fonte e excertos com proveniência verificável;
- obter inventário, divisões, equipamentos e intervenções da casa;
- consultar propostas pendentes e confirmar/rejeitar como utilizador autorizado;
- solicitar reindexação/diagnóstico apenas com privilégio administrativo;
- opcionalmente sintetizar resposta RAG **apenas** sobre evidência autorizada, citada e verificável.

Disponibiliza um **servidor MCP** com ferramentas de leitura descoberta/listagem, `search_domain_knowledge`, `get_document_evidence`, `get_home_inventory`, `get_home_maintenance`, etc. O servidor deve funcionar com consumidores independentes dos Pets. Não expor um executor SQL genérico aos agentes; essa função pertence à PIF e tem autorização própria.

Permite pesquisa federada em vários domínios **somente quando o chamador tiver acesso a cada domínio e o solicitar explicitamente**; nunca uma pesquisa global indiscriminada. Implementa paginação, limites, timeouts, observabilidade e tratamento claro de indisponibilidades.

Devolve IDs e trechos das fontes, estado de verificação, datas e referências navegáveis ao Paperless. URLs dos documentos exigem sessão/permissão do Paperless; não criar links públicos de acesso direto. Entrega também uma forma **prática para eu usar sem agentes**: Paperless para gestão documental e uma UI leve, ou ferramentas equivalentes, para consultar conhecimento, acompanhar sincronização, gerir domínios e aprovar factos. Não reconstruir a interface de arquivo do Paperless.

## 7. Tailscale e segurança operacional

Quero aceder ao Paperless e à Knowledge API/MCP na minha **rede privada Tailscale**. Preferir **Tailscale Serve com HTTPS**, nomes estáveis e políticas de acesso restritas; **nunca Tailscale Funnel** nem exposição pública acidental. Preservar integralmente o routing existente entre Proton VPN e Tailscale, zonas firewalld, DNS e SELinux. Não alterar configurações do host sem um plano visível, testes de conectividade e autorização.

Não expor PostgreSQL, Valkey, workers ou endpoints administrativos na tailnet por defeito. Ter o serviço acessível por Tailscale **não substitui autenticação da aplicação**. Desde o primeiro dia: contas de serviço segregadas, tokens de escopo mínimo, permissões do Paperless por objeto, credenciais protegidas fora do Git, auditoria, proteção contra SSRF/webhooks falsos, rate limiting e defesa contra prompt injection no conteúdo de documentos. Nunca entregar uma credencial de superuser aos agentes.

A central IAM/SSO global fica explicitamente **adiada**; desenha uma interface de autenticação compatível com futura integração OIDC, mas não a implementes como dependência de arranque. Separar identidades humanas, serviços de integração e agentes com permissões de leitura por domínio.

## 8. Contratos de onboarding de novos domínios

Adicionar um novo projeto/domínio deve ser um fluxo repetível, idealmente declarativo:

1. Criar/validar configuração do domínio e sensibilidade.
2. Provisionar **apenas após aprovação** nova base lógica/roles na instância PostgreSQL existente, quando necessário.
3. Aplicar migrações específicas e `pgvector` somente se requerido.
4. Associar rotas Paperless permitidas e perfis de indexação.
5. Fazer backfill opcional dos documentos elegíveis já guardados, sem os reimportar.
6. Expor API/MCP e pesquisa desse domínio respeitando permissões.
7. Incluir métricas, backups e testes de isolamento/reversão.

Para extensibilidade, usa um contrato `DomainAdapter`/plugin por domínio; **não coloques condições hard-coded do tipo `if domain == "home"` no motor global**. As regras específicas da casa ficam no módulo `home`, não no núcleo da plataforma. Demonstra o onboarding num **segundo domínio sintético**, numa base descartável, sem criar bases especulativas na máquina real.

## 9. Backup, restauro, atualizações e operação diária

Documenta e implementa backup/restauro testados de **ficheiros originais e media do Paperless + DB `paperless` + DB `knowledge_control` + DBs de conhecimento + configuração necessária**, com retenção e cópia encriptada fora do disco primário. Ensaiar recuperação num ambiente descartável; um `pg_dump` isolado não é backup completo dos PDFs.

Criar verificações de saúde, latência de ingestão, backlog, falhas OCR/embeddings, estado dos índices, versões, capacidade do disco, integridade de associações e rotas sem destino. Fornecer comandos simples de operação: instalar, validar, migrar, importar, rever, sincronizar, reindexar, inspecionar, backup e restore. Fazer upgrades com snapshots, migrações verificadas e rollback documentado.

Não associar disponibilidade 24/7 à máquina enquanto o hardware não o permitir; documentar o comportamento quando o portátil estiver desligado e como migrar futuramente para um host doméstico permanente.

## 10. Fases executáveis e critérios para NÃO parar cedo

**M0 — Auditoria e contratos:** inspeção do starter, das versões reais, do PostgreSQL, `sysworkspace` e PIF (se acessível); matrizes de responsabilidade, contrato de domínio e compatibilidade com Paperless; preflight read-only; testes isolados. Corrigir problemas existentes antes de avançar.

**M1 — Infra documental:** Paperless + Valkey + PostgreSQL existente (em laboratório para os testes), OCR português, taxonomia, perfis restritos, UI, importação, versões, exportação e restore. Preparar produção sem alterações não autorizadas.

**M2 — Knowledge Control + domínio Home:** migrações versionadas, schemas reais por divisão configurável, registo de domínios, papéis SQL, vínculos documentais, inventário, CRUD com autorização, auditoria. Garantir segurança transacional.

**M3 — Router e sincronização:** Paperless API versionada, webhook autenticado, reconciliation/backfill, classificação/rotas explícitas, deduplicação, revogação e filas de trabalho orientadas ao adaptador PIF. Testes de falha e reinício.

**M4 — Indexação e extração:** embeddings locais + `pgvector`, pesquisa lexical e híbrida, proveniência, deteção de versões, propostas estruturadas e revisão. Fluxo funcional sem depender de uma PIF ainda não publicada, mas com interface compatível.

**M5 — Knowledge API, UI leve e MCP:** consulta por humanos e agentes, autenticação e isolamento, fontes clicáveis, gestão de propostas, métricas e exemplos de clientes independentes.

**M6 — Integração com PIF:** adaptar contratos reais quando PIF estiver disponível, pipelines de exemplo Paperless -> conhecimento, processors específicos no repositório do domínio/PIF, testes de contrato e ponta a ponta. Se PIF ainda não existir, fornecer stub de contrato e testes, documentar a dependência explicitamente sem declarar a integração completa.

**M7 — Segundo domínio + Tailscale + operações:** provar extensibilidade com domínio sintético, validar Serve/ACL em ambiente seguro, backups/restauro, upgrades, testes de segurança e documentação completa. Não dar como “em produção” sem um deployment real autorizado e validado.

## 11. Testes de aceitação obrigatórios

Executa testes unitários, de integração e ponta a ponta com serviços e bases **descartáveis**, mais cenários adversariais:

- Importar PDF digital e PDF digitalizado em português, conferir OCR e pesquisa.
- Organizar manuais, garantias, faturas e documentos técnicos na mesma instância Paperless, sem perda dos originais.
- Documento `KB/Casa` autorizado indexa somente em `home_knowledge`; documento sem rota ou sensível não fica acessível pela Knowledge API/MCP.
- Onboarding de segundo domínio sintético sem alterações ao código nuclear e sem vazamento entre bases.
- Duas rotas autorizadas para um mesmo documento funcionam; uma rota revogada deixa de devolver o documento apenas naquele domínio.
- Repetir ingestão e webhook não cria duplicados; substituir versão não deixa trechos antigos pesquisáveis.
- Eliminação, trash, alterações de permissões e perda de conectividade durante reconciliação não causam fuga de dados; no estado incerto, a consulta falha fechada.
- Casa: adicionar equipamento à `cozinha`, vê-lo em `cozinha.equipamentos`, movê-lo para outra divisão e preservar histórico e relações.
- Extrair uma referência técnica para proposta, aprovar/rejeitar, detetar conflito e citar a fonte sem inventar páginas.
- Pesquisa híbrida devolve referências corretas em conjunto de questões de avaliação (inclui referências exatas e paráfrases), com métricas explícitas e erros analisados.
- API e MCP rejeitam anónimos, utilizadores sem acesso e agentes que tentam consultar outro domínio; conteúdo documental hostil não consegue escalar permissões.
- PIF indisponível: não há corrupção; backlog fica rastreável e é recuperável quando a integração existe.
- Backup/restauro completo recria Paperless, ficheiros e conhecimento em ambiente descartável.
- Deploy privado não expõe portas indevidas; coexistência Tailscale/Proton não é alterada por scripts de instalação.

O sucesso de testes com mocks não substitui testes reais contra Paperless, PostgreSQL/pgvector e clientes MCP. Reporta as diferenças entre ambiente descartável e infraestrutura real.

## 12. Experiência de utilização esperada

Quero conseguir:

- **Guardar um documento no Paperless**, classificá-lo facilmente e mais tarde encontrá-lo por tema, fabricante, equipamento ou pergunta em linguagem natural.
- Saber se uma informação é **confirmada, proposta, desatualizada ou contraditória** e abrir a respetiva fonte.
- Na casa, consultar divisões, materiais, equipamentos, garantias, manutenções e ligações a documentos sem preencher tabelas manualmente para cada PDF.
- Adicionar um **novo domínio de conhecimento** sem criar outro Paperless ou outra infraestrutura de pesquisa completamente independente.
- Dar acesso aos meus agentes via **MCP/API**, com permissões e fontes, sem lhes entregar acesso administrativo a PostgreSQL ou ao arquivo completo.
- Aceder às interfaces quando estiver ligado à **tailnet Tailscale**.

## 13. Disciplina de implementação e entrega

- Mantém o projeto num **repositório Git próprio**, por exemplo `personal-document-knowledge-platform`; não mistures código com PIF, sysworkspace ou Pets.
- Reutiliza software open-source maduro. Python tipado (FastAPI/Pydantic, psycopg3, cliente HTTP, migrações, SDK MCP oficial ou equivalente) é um ponto de partida, não obrigação cega se encontrares alternativa superior.
- Produz `README`, arquitetura, ADRs, diagramas, exemplos de configuração, contratos JSON/OpenAPI, migrations, scripts de preflight/deploy, testes, runbooks, security model, troubleshooting e exemplos de consumo por agentes.
- Não guardes PDFs privados, tokens, passwords, PII, logs sensíveis nem dumps de bases reais no Git ou em fixtures. Usa apenas dados sintéticos nos testes.
- Implementa por commits pequenos e mostra, por fase: funcionalidades reais, testes executados e respetivo output, riscos, limitações, dependências da PIF e próximos passos.
- Não substituas silenciosamente escolhas aprovadas; se for necessária uma alteração arquitetural importante, explica o trade-off e documenta-a em ADR.
- Podes criar ambientes virtuais, containers e PostgreSQL descartáveis de desenvolvimento. **Qualquer alteração a bases reais, firewall, sysworkspace, Tailscale, rotas VPN, permissões persistentes ou serviços existentes exige aprovação explícita e um plano de rollback.**
- Se faltar acesso ou uma dependência externa, implementa o máximo seguro e independente possível, apresenta o bloqueio exato e deixa comandos de integração verificáveis. Não inventes estados operacionais nem declares “concluído” o que não testaste.

**Começa já em M0 e avança até ao máximo de implementação realmente verificável. O objetivo final é uma plataforma documental e de conhecimento multi-domínio, local-first, pesquisável, extensível, segura, pronta para humanos e agentes — usando o meu PostgreSQL e um único Paperless-ngx, interoperável com a PIF mas sem ficar dependente do desenvolvimento dela.**

# Arquitetura completa

Esta página descreve os componentes implementados e os percursos validados.
A [arquitetura inicial](history/ARCHITECTURE_STARTER.md) foi preservada como histórico;
os endpoints e componentes propostos nesse documento não são o contrato atual.

[Diagrama com zoom](architecture/index.html) · [SVG](architecture/assets/platform.svg) ·
[PNG](architecture/assets/platform.png) · [Estado de produção](PRODUCTION.md)

![Componentes e fronteiras](architecture/assets/platform.png)

## Componentes e responsabilidades

```mermaid
flowchart TB
  Pessoa[Pessoa: importar e classificar] --> Paperless[Paperless: originais, OCR, versões e ACL]
  Paperless --- Valkey[Valkey e workers OCR locais]
  Paperless --> Politica[Knowledge: políticas e reconciliação]
  Politica --> Control[(knowledge_control)]
  Politica --> PIF[PIF externa: API, registry e worker]
  PIF --> Local[Gateway IA local: modelos e GPU verificados]
  Local --> Outputs[Schema, evidência e Typed Outputs]
  Outputs --> Router[PIF Data Router: contratos aprovados]
  Router --> Home[(home: dados canónicos e evidência)]
  Router --> Generic[(generic ou outro adaptador: base independente)]
  Router --> Gate[Knowledge: verificar recibos SQL e fonte atual]
  Gate --> Control
  Agente[Pessoa ou agente independente] --> MCP[MCP autenticado ou portal]
  MCP --> API[Knowledge API REST v1]
  API -->|ACL e revisão live| Paperless
  API -->|recuperação autorizada| Home
  API -->|recuperação autorizada| Generic
  API -->|RAG opcional| Local
```

| Componente | Responsabilidade |
|---|---|
| Paperless | Único arquivo: importação, OCR português, versões, metadados e ACL. A integração usa a API, sem escrever no modelo SQL interno. |
| Valkey/workers Paperless | Fila e processamento OCR/documental. Os vetores deste sistema são calculados pelo percurso PIF/IA. |
| Knowledge Control/reconciler | Catálogo, política, fontes, dispatch pelo SDK oficial e verificação da entrega. |
| PIF externa | Conectores, registry, execução, retries, datasets congelados, routing e escrita autorizada. Repositório e release separados. |
| Processors Knowledge | Instruções/schema de domínio, preparação, extração e evidência; publicados pelas interfaces oficiais PIF. |
| Gateway IA local | Modelo/digest/GPU verificados; falha controlada quando a inferência local não está disponível. |
| PostgreSQL/pgvector | Entidades, propostas, relações, chunks, vetores e proveniência. pgvector armazena/compara; não gera embeddings. |
| API, portal e MCP | Identidades, consulta estruturada, pesquisa e respostas fundamentadas. Agentes sem credenciais PostgreSQL. |

A instância PostgreSQL é reutilizada; cada domínio tem base lógica e roles próprias.
`paperless`, `knowledge_control` e `home_knowledge` são nomes lógicos do desenho.
Os testes usam bases isoladas no cluster do projeto; a instância pessoal distinta
não foi modificada. Não há FKs entre bases: ID Paperless e revisão ligam as fontes.

## Ingestão e ativação

```mermaid
sequenceDiagram
  actor U as Pessoa
  participant P as Paperless
  participant K as Knowledge reconciler
  participant C as knowledge_control
  participant F as PIF API e worker
  participant L as IA local GPU
  participant D as PostgreSQL domínio
  U->>P: Upload por UI/API
  P->>P: OCR, metadados, proprietário e ACL
  U->>P: Classificação e aprovação para domínio autorizado
  K->>P: Obter estado atual e aplicar política
  K->>C: Manifesto, revisão e fonte pendente
  K->>F: SDK oficial, manifesto completo e binding aprovado
  F->>P: Conector obtém texto/páginas e proveniência
  loop Uma fonte de cada vez
    F->>L: Extração e embeddings pelos providers locais
    L-->>F: JSON e vetores, auditoria de chamadas/GPU
    F->>F: Validar schema/evidência e congelar dataset
    F->>D: Router escreve por contrato e emite recibos
  end
  F-->>K: Estado autenticado, run_id, métricas e recibos
  K->>D: Verificar linhas, dimensões e evidência
  K->>P: Rever ACL, revisão e fingerprint atuais
  K->>C: Ativar apenas entrega válida e fonte autorizada
```

Uma alteração deixa a nova versão pendente. Um run antigo não pode ativá-la.
Revogar aprovação, permissões ou a fonte bloqueia a recuperação antes de terminar
a limpeza dos derivados. Webhooks são pistas; a API Paperless e a reconciliação
estabelecem o estado real.

PIF 0.5 processa por fonte, com datasets congelados e recibos por destino. Um retry
recupera a entrega sem repetir o LLM se há output válido congelado. Revogar A não
elimina B; um update substitui só a geração correspondente e rejeita callbacks
obsoletos. O manifesto representa o conjunto autorizado: não se submete um snapshot
incompleto substitutivo que apague outras fontes. Mantêm-se os limites por documento.

**O LLM interpreta; a PIF valida e encaminha; o PostgreSQL persiste.** SQL, bases,
tabelas, IDs de fonte e páginas não são escolhidos pelo modelo. O conteúdo dos
documentos é entrada não fiável, sujeito a schema e evidência verificável.

## Dados e domínios

| Local | Dados principais |
|---|---|
| Volumes Paperless | Originais, versões, thumbnails, arquivos OCR quando gerados e dados persistentes |
| Base `paperless` | Modelo interno, texto, metadados e controlo de acesso |
| `knowledge_control` | Catálogo, rotas, `sync_runs`, `pif_dispatches`, notificações e auditoria |
| Domínio comum | `documents.sources/chunks`, `search.embedding_models/chunk_embeddings`, propostas e auditoria |
| Adaptador `home` | `core.properties/rooms/assets/finishes/issues/maintenance`, entidades documentais e relações; propostas incertas em `ingestion.ai_pending_entities` |
| Adaptador `generic` | Factos sujeito/predicado/valor em propostas e revisão separada; sem schema `core` da casa |
| Controlo PIF | Runs, registry, contratos e recibos; datasets privados congelados para recovery |

As divisões têm schemas com views sobre registos canónicos ligados por UUID.
Mudar a divisão de um equipamento altera a associação canónica e as views, sem
duplicar o equipamento. Schema por divisão não é uma fronteira de ACL.
Criar outro domínio envolve configuração, autorização, base/roles e migrações;
uma tag nova no Paperless não cria uma base de conhecimento.

Fonte autorizada, proposta extraída, facto documental confirmado e instalação
fisicamente verificada são estados distintos. Uma recomendação num manual não
é uma manutenção já executada. A revisão humana é auditada e ligada à geração
correspondente; não transita automaticamente para outra revisão.

## Consulta, pesquisa e RAG

```mermaid
sequenceDiagram
  actor A as Pessoa ou agente
  participant M as Portal/cliente/MCP
  participant K as Knowledge API
  participant P as Paperless
  participant D as Base do domínio
  participant L as LLM local GPU
  A->>M: Pesquisa ou pergunta, identidade própria
  M->>K: Bearer, domínio e filtros
  K->>K: Validar escopos e catálogo/rotas ativos
  K->>P: Verificar ACL, versão e fingerprint
  K->>D: Recuperar só conteúdo/vetores autorizados
  D-->>K: FTS, similaridade e dados estruturados
  K->>K: Fusão RRF para pesquisa híbrida
  opt Resposta RAG
    K->>L: Pergunta e evidências autorizadas
    L-->>K: Resposta estruturada com IDs de evidência
    K->>K: Validar IDs e anexar excertos originais
    K->>P: Rever autorização após geração
  end
  K-->>M: Resultados, estados, documento e página comprovada
  M-->>A: Fontes; conflito ou desconhecido quando aplicável
```

A autorização antecede a recuperação e o ranking. Um agente de manutenção da
casa não ganha acesso a contratos bancários por mencionarem o mesmo imóvel.
`Sensivel/Restrito` acrescenta uma regra, mas as permissões de objeto no Paperless
continuam obrigatórias. Cada agente deve ter identidade e permissões mínimas.

Pesquisa lexical usa FTS português; semântica usa embeddings locais e cosseno
pgvector; híbrida combina posições por RRF, k=60. Semântica/híbrida pode invocar
embeddings da pergunta; só uma resposta RAG chama o LLM de geração. Página nula
significa localização não comprovada: não se inventa uma página pela ordem do
chunk. JSON/citações válidos não certificam toda a correção semântica.

## IA e implantação

Perfis AI validados: Qwen3 8B Q4_K_M para interpretação/JSON/RAG; Qwen3 Embedding
0.6B, 1024 dimensões. O gateway regista chamadas, tokens quando disponíveis,
latência, modelo/digest e GPU. Sem fallback cloud. O runtime de produção usa
Compose `pdkp-inference`: backend sem rede, pesos somente leitura e canal Unix
para um relay restrito a127.0.0.1:11435. Apenas os dois modelos/digests aprovados
são admitidos. A GPU é verificada antes de admitir conteúdo e depois da inferência.
O Ollama global e os modelos de outros projetos são preservados.

Os domínios de produção usam Qwen/1024. O perfil legado Model2Vec256 conserva-se
apenas no respetivo QA, sem fallback dos perfis AI. Gemma4 e Qwen3-VL foram descarregados e comparados, sem
promoção automática. Ver [avaliação](MODEL_ASSESSMENT.md) e [prova PIF 0.5](PIF_0_5_VALIDATION.md).

O controlo PIF central de produção usa `ingestion_control` no PostgreSQL5432
existente, com mTLS e role mínima. As duas units rootless foram promovidas pelo
owner à candidata0.6.0 revista. Knowledge usa o SDK0.3.4 e submissão efémera;
runner e verificador são separados, sem `pipelines:write` no runner.
A auditoria completa usa o snapshot/paginação/hash oficial `SDK.audit()`.
Os controlos legados SQLite continuam limitados aos seus checkpoints QA.
Backups abrangem SQL, volumes Paperless, configuração protegida e estado/datasets
PIF. O checkpoint conjunto v4 passou: 11 bases e quatro diretórios Paperless, mais
os controlos PIF 0.4.1/0.5.0 restaurados em PostgreSQL. A cópia cifrada está no
SanDisk autorizado. A chave ainda precisa de custódia independente do anfitrião.

Tailscale Serve/HTTPS está aplicado, sem Funnel. Paperless mantém login; API/MCP
mantêm Bearer. PostgreSQL, Valkey e workers não são publicados. A configuração
privada usa as portas8444/8445/8446. Login Paperless noutro dispositivo foi
confirmado pelo proprietário. VPN/firewall/sysworkspace seguem o processo
aprovado de alterações do anfitrião.

DOCX/XLSX/PPTX/ODT/EML passaram conversão local, PIF/IA/Typed Outputs/SQL e consultas
no clone QA; a qualidade factual desse conjunto permanece parcial. A NVIDIA está
operacional e o runtime definitivo passou inferência sintética isolada. O piloto
integrado da nova PIF, recorrência e backup diário estão em execução, conforme
[estado de produção](PRODUCTION_EXECUTION_20261104.md). Qualidade visual de
plantas/tabelas, revisão humana e custódia independente da chave mantêm limites
próprios. Commits/push dos projetos continuam suspensos; integração necessária
do anfitrião tem commits focados autorizados em sysworkspace.
Consultar [PRODUCTION.md](PRODUCTION.md) e o [relatório E2E](../E2E_VALIDATION_REPORT.md).

## Atualizar os diagramas

`architecture/layout.json` é o modelo principal. `make diagrams` gera SVG/PNG
localmente; `architecture/index.html` permite zoom sem CDN ou telemetria.
`architecture/platform.dot` é uma vista técnica complementar. Os Mermaid desta
página mostram as sequências. `make docs-check` verifica as ligações locais.

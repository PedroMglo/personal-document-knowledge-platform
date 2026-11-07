# PIF-PRODUCTION-COORD-007 — plano central de produção

Âmbito: pedido de plano e contratos; **não autoriza execução em produção ou no
anfitrião**. Não é uma imputação de falha do núcleo PIF.

## Estado Knowledge verificado

- Quatro bases/nove roles no PostgreSQL existente, mTLS, Paperless e API/MCP
  aplicados. Fontes/chunks/vetores das bases Knowledge de produção ainda vazios.
- HTTPS privado em8444/8445/8446 aplicado pelo proprietário, sem Funnel;
  TLS/login/Bearer/MCP e negações PASS. Login Paperless noutro dispositivo confirmado.
- GPU recuperada; inferência real local sem rede/fallback. Reteste privado
  REST8/8/MCP4 e genérico REST3/3/MCP4 passou.
- OCR deferred integrado: defeito na preparação Knowledge reproduzido e corrigido,
  sem alterar PIF. D1 conservado, D3 novo vazio sem projeção, D2/D4 entregues;
  parcial invisível REST/MCP, recuperação/idempotência/revogação PASS. Onze
  chamadas LLM/JSON válidos na bateria; namespace estranho recusado por SQL real.
- Restauro v4 dos domínios0.5 passou também REST/MCP, pesquisa híbrida e RAG GPU;
  hashes de todas as tabelas dos destinos verificados permaneceram iguais.
  Não se executaram controlos ou pipelines restaurados.
- Office/EML passou conversão e PIF/IA/Typed Outputs/vetores nos cinco formatos;
  qualidade de factos ainda parcial, em avaliação no componente Knowledge.

## Fronteiras mantidas

Pins core0.5.0/SDK0.3.3 inalterados. `deploy/release.json` continua
prerelease-partial/production_approved=false. Demo0.4.0 saudável não é endpoint
de produção certificado source0.5. Checkout0.6/SDK0.3.4 não publicado não foi usado.
O reconciler de produção permanece desligado. Nenhum control plane, base ou
role PIF de produção foi criado pela Knowledge. Não haverá motor/registry/worker persistente
duplicado dentro de Knowledge.

## Pedido ao proprietário PIF

Preparar uma proposta concreta de instalação central, sem a executar:

1. Release imutável e perfil suportado para Paperless, IA local mediada,
   Typed Outputs e PostgreSQL; assinalar os gates ainda não satisfeitos.
2. Plano de controlo no cluster já existente: nomes finais de base/roles,
   separação migrator/runtime, mTLS, privilégios e secrets por referência.
3. Promoção conjunta API/worker e emissão de identidade Knowledge restrita às
   conexões/escopos necessários; sem reutilizar tokens demo ou restaurados.
4. Quiesce, backup/restauro, datasets, TTL/GC, rollback e validação conjunta.
5. Delimitação exata da autorização adicional a apresentar ao proprietário.

O plano deverá permitir a decisão final do proprietário; não pedimos DDL,
GRANT, restart, migração, aplicação de rede ou promoção agora. Cada projeto gere
os seus ambientes/containers; alterações globais seguem sysworkspace e aprovação
própria. Preservar trabalho concorrente. Commits/push permanecem suspensos.

O recibo de comunicação, quando entregue, fica em
`local/e2e_real/pif-coord-007-delivery.private.json`. A existência deste documento
não comprova entrega ou aprovação do plano.

## Resposta recebida e lida — 2026-11-03

O ficheiro `KNOWLEDGE_PRODUCTION_REPLY_007.md` do repositório PIF foi lido
integralmente. Confirma uma autorização separada do proprietário: PIF criou
`ingestion_control`, `pif_control_migrator` e `pif_control_runtime`, migrações001–007,
mTLS e privilégios mínimos; estado CONTROL_READY. Não repetimos DDL nem tratamos
o relato como consulta live nossa. API/worker centrais ainda não foram promovidos.

A candidata proposta é core0.6.0/SDK0.3.4, por hashes, sem publicação nem aprovação:
core `1c2de3afafeab7394937685e76e8b9c4440fc3fd2d523f56828de5d372783add`;
SDK `c7a1efeac74f0c5b737f0d697cd83666f454a26cecb90c74d47f4298623152a3`.
O advisory PIF-SEC-2026-001 impede tratar0.4/0.5 como sandbox segura de código/parser
não confiável. As provas QA existentes são históricas, não autorização de produção.
Pins Knowledge preservados; nenhum novo processamento no sandbox antigo será
iniciado. Consultas read-only API/MCP não promovem nem executam pipelines PIF.

Gates delimitados pelo owner PIF: P1 troca conjunta API/worker e exceção específica
sysworkspace; P2 onboarding de refs/processors/identidades/backup/QA; P3 fontes e
recorrência. Nenhum foi aprovado por esta coordenação. A suspensão de commits e
a rede existente mantêm-se. Não instalar units em nome da Knowledge.

ACK efetivamente entregue pela CLI instalada:exit0, queued=true e sem aviso de
resume. Recibo local `pif-coord-007-ack.private.json`. Leitura, entrega na queue
e autorização do proprietário são estados distintos; não houve nova autorização.

Inventário consumidor preparado offline em resposta à proposta recebida no chat:
[PIF_PRODUCTION_HANDOFF.md](../PIF_PRODUCTION_HANDOFF.md), dois domínios, doze
destinos e três pacotes candidatos por hash. Ref names são propostos, não conexões
registadas. O reconciler atual precisa de pipelines:write para plan/register;
o runner diário proposto não tem esse scope. A adaptação é responsabilidade
Knowledge e bloqueia onboarding como está; nenhuma pipeline/teste foi executado.

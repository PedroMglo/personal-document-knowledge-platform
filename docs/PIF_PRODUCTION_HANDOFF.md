# Handoff Knowledge para onboarding PIF

**Atualização2026-11-04:** o proprietário autorizou execução até produção.
O v1/v2/v3 preserva os contratos revistos; a aplicação segue a
[COORD008 de execução](PRODUCTION_EXECUTION_20261104.md), SDK0.3.4 final e auditoria
oficial por run. As afirmações de autorização pendente abaixo são históricas.

**Atualização:** a revisão PIF do inventário parcial levou à
[extensão v2 completa](PIF_ONBOARDING_V2.md). O v1 permanece imutável. A submissão
efémera e a política archive/pending estão agora implementadas no código candidato
com verificações locais dirigidas, sem aplicação/execução PIF de produção.
O texto abaixo conserva o estado do primeiro handoff; v2 prevalece nas diferenças.

Preparação offline em resposta à COORD-007. **Não autoriza execução** nem é um
binding utilizável. Não foram emitidos tokens, registadas conexões, feitas
chamadas de rede, SQL, testes de inferência ou alterações de serviços.

O inventário técnico (`contracts/pif-production-onboarding-v1.inventory.json`, na revisão histórica)
foi gerado a partir da configuração atual de produção e dos contratos de destino
que passaram no QA. Contém colunas, tipos, partições e hashes; exclui documentos,
owner IDs, credenciais e DSNs. Não é uma nova verificação live das tabelas.

## Projetos e conexões propostos

| Domínio existente | Projeto central proposto | Base existente | Role writer existente |
|---|---|---|---|
| home | knowledge.home | home_knowledge | pdkp_home_pif_writer |
| personal | knowledge.personal | personal_knowledge | pdkp_personal_pif_writer |

Cada projeto tem quatro refs **propostas, ainda não registadas**:
`ref:knowledge_DOMINIO_paperless_v1`, `ref:knowledge_DOMINIO_postgres_v1`,
`ref:knowledge_DOMINIO_llm_v1`, `ref:knowledge_DOMINIO_embedding_v1`.
Os nomes exatos, sem substituições, constam no inventário para cada domínio.
Se houver colisão no catálogo PIF, rever uma nova versão; nunca adotar uma
conexão existente pelo nome. Não criar outros recursos de controlo PostgreSQL.

Perfil source/units_per_claim=1, snapshot, sem staging dlt. Só succeeded permite
ativação Knowledge. Registos têm pif_project/pif_pipeline/pif_target/pif_source;
recibos ficam em public.pif_receipts. Uma promoção de namespace exige destino
revisto; as projeções QA não serão adotadas como dados reais.

## Destinos e política documental

Home tem nove destinos: chunks, embeddings, divisões, materiais, equipamentos,
energia, manutenção, relações e propostas pendentes. Personal tem três: chunks,
embeddings e propostas documentais. As tabelas e colunas concretas dos doze
destinos estão no inventário, derivadas dos contratos já ensaiados. Views por
divisão não recebem cópias nem são destinos de ingestão. Os writers não recebem
DDL, ativação de fontes, revisão humana ou escrita no inventário confirmado.

Home exige KB/Casa; personal exige KB/Conhecimento. Ambos exigem
Indexacao/Aprovada e proprietário incluído na allowlist privada. Sensivel/Restrito,
Rever/Indexacao e KB/Sintetico vetam estas rotas. Tags não concedem ACL. O token
Paperless é próprio, sem superuser, e tem de ter acesso documental explícito.
Não copiar o token administrador nem ampliar partilhas de documentos existentes.

O perfil inicial é archive_pages; só documentos com PDF arquivado adequado
podem entrar. TXT sem PDF e outros formatos não certificados ficam pendentes,
sem fallback silencioso. A importação no Paperless continua independente.

## Modelos e processors

Qwen3:8b e qwen3-embedding:0.6b/1024 mantêm os digests medidos no inventário.
GPU obrigatória, execução serial e falha fechada. O endpoint do runtime
temporário não é declarado serviço de produção aprovado; é necessário fechar
o transporte do worker central para o runtime definitivo antes da ativação.

Três pacotes candidatos foram conferidos por hash de wheel/manifest:
home1.1.0, personal1.1.0 e personal1.1.1. Os ranges declarados incluem SDK0.3.4,
mas isso **não prova execução** no sandbox corrigido. A compatibilidade real é
NOT_RUN. Personal1.1.1 tem qualidade factual PARTIAL4/5, sem promoção automática.
O inventário não altera pins Knowledge nem publica/deploya processors.

## Incompatibilidade de autorização a resolver

O reconciler atual chama PIFClient.plan e register a cada nova revisão, antes
de submit/status. Na API PIF candidata, plan e register exigem pipelines:write.
O runner diário proposto na COORD-007 tem catalog:read/runs:read/runs:write;
portanto **não é compatível com o consumidor atual**. A constatação é por leitura
do código, não resultado de um pedido HTTP executado.

A resolução preferida é rever uma opção explícita de submissão efémera no
consumidor, limitada ao template/refs aprovados e aos limites reais da PIF.
O SDK expõe submit(ephemeral=...), mas essa opção ainda não foi implementada nem
validada neste reconciler. Não acrescentar pipelines:write automaticamente ao
token diário e não alegar que um token de manutenção de24h resolve recorrência.
Knowledge é responsável pela adaptação; isto não é uma falha imputada ao núcleo.

Caller Tailscale, grants por ref, TTL/rotação e transporte privado continuam a
exigir revisão final. Um token Bearer sozinho não prova que um caller tagged
passa a fronteira Tailscale existente. Não forjar headers nem retirar controlos.

## Próximo passo delimitado

O owner PIF pode usar este inventário para preencher P2, depois de P1 aprovado
com os hashes revistos. Antes da ativação: resolver a submissão do consumidor,
compatibilidade do sandbox corrigido, identidade/caller e runtime, backup cifrado
coordenado e namespace sintético atribuído. Executar apenas os cenários afetados
pela nova versão, reaproveitando as provas anteriores onde forem aplicáveis.
P3/fontes pessoais/recorrência continuam sem autorização por este documento.

Regerar o inventário sem rede ou testes:

```sh
.venv/bin/python -m scripts.prepare_pif_handoff
```

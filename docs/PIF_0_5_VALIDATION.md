# PIF 0.5 — integração e validação por documento

Estado: **PASS no percurso QA descrito; produção integral não aprovada**.
A limitação de agregar todos os vetores do domínio foi ultrapassada pelo perfil
oficial `execution.profile=source`, sem aumentar limites nem criar outro motor.

## Artefactos e isolamento da baseline

Tag `v0.5.0` com assinatura verificada, commit
`ea84ed5c4ceeb8f886248c12724ba6476cae3401`; código testado pelo proprietário:
`07be0dd2a548065de1eebc51106512bd759b5114`. Pré-release parcial, sem promoção.

| Artefacto | SHA-256 |
|---|---|
| Core 0.5.0 | 272629485b6aa4a2a12d0b1e91bce141f4e9ab1398dbea76a05c369bd00becb5 |
| SDK 0.3.3 | c749aaa6a3645c597617b4dd8fba121c533be4eb82b5a7263c3b004ad266a488 |

Os digests foram comparados com os assets publicados no GitHub; o manifesto da
tag assinada correspondeu também ao asset publicado. O download pela sub-CLI
release falhou na ligação; utilizaram-se os wheels locais cujos bytes coincidiram
com esses digests. Nenhum checkout mutável PIF foi executado ou alterado. Os quatro
módulos Python do SDK incluídos no core coincidiram com o wheel SDK separado.

API/worker temporários 0.5 usam outro PIF_HOME e porta loopback 18766. O controlo
continua SQLite de desenvolvimento; a baseline 0.4.1 e os seus serviços/estado
foram preservados. As duas bases novas estão no PostgreSQL do projeto em 55439;
não foi criado outro servidor nem alterado o PostgreSQL pessoal em 5432.
As 51 propostas/144 chunks/144 vetores da baseline privada foram reconfirmados.

## Alterações Knowledge

- Migrações home010/generic009 acrescentam `pif_source`, índices, guard de recibos
  e chave `(pif_run_id,paperless_id)` no histórico de IA. Conservam os registos;
  foram aplicadas às bases novas de QA, sem migrações pessoais automáticas.
- Processors home/document 1.1.0: `batch_scope=source`, SDK >=0.3.3, validação
  entre o documento recebido e `ProcessorContext.source_id`. Versões publicadas
  anteriores foram preservadas. O LLM continua sem escolher destinos SQL.
- O reconciler submete um manifesto completo e deixa a PIF executar as unidades.
  A ativação verifica auditoria por fonte/target, ID exato da entrega, scan atual,
  geração válida, evidência SQL e ACL/revisão live.
- Um replay pode conservar a geração do primeiro commit. A validação foi corrigida
  para aceitar uma geração anterior válida apenas com o ID exato reconfirmado
  pelo run atual, rejeitando gerações futuras/fracionárias ou recibos incompatíveis.
- Uma ativação obsoleta agora é recusada sem revogar uma geração nova já ativa.
  Limpeza/retração canónica continua no reconciler; consultas verificam a fonte live.

Wheels dos processors: document 1.1.0
`e0f08fcc3b569abf9a309c68a00592bd65c2a92e1335e1758948d67fcd2f2568`;
home 1.1.0 `84920936688317b7df87da5b7166abf9569ad5aa1d049035d0cd5830172e32e2`.
Publicados, aprovados e deployed pelas interfaces oficiais da PIF 0.5.

## Duas fontes e recuperação com IA real

Dois PDFs sintéticos nativos, 144 páginas cada, assuntos astronomia e bicicleta,
foram importados no Paperless. Conta própria read-only, aprovação e ACL por objeto;
não recebeu acesso aos documentos pessoais. Perfil original_pages, três targets
tipados e uma janela de extração na primeira página de cada PDF.

Run inicial `c99700816d0c4e7eb2a5bb221b9f354f`:

| Prova | Resultado |
|---|---|
| Chunks/vetores | 288/288, dimensão 1024; 144 por documento |
| Extração | Qwen3 8B local/GPU, duas chamadas reais, cinco propostas |
| Embeddings | Qwen3 Embedding 0.6B local/GPU |
| Interrupção | SIGKILL no hook oficial após o primeiro commit, antes do ledger |
| Recuperação | Lease real expirado, CLI oficial, attempt=2 |
| Resultado congelado | Duas chamadas LLM no total; a unidade interrompida não repetiu IA |
| Ativação | Duas linhas de auditoria IA para o mesmo run, recibos por fonte, SQL verificado |
| Repetição | Sem novo run ou duplicação |
| Pesquisa | Lexical, vetorial e híbrida com páginas e fontes |

Revogação, run `435fa68ba357465a83d7f019feec3c46`: perda de aprovação de A fecha
imediatamente a consulta; antes do worker, as linhas SQL ainda existiam. A PIF
retirou apenas A, sem limpeza Knowledge antecipada. B conservou os 144 hashes de
chunks e vetores. Reaprovação com nova versão PDF de A, run
`6f7423200d2c4f8381b99cecba479926`: 288/288 repostos, original novo SHA-256
correto, texto antigo de A removido, uma identidade canónica por documento e B
inalterado. Callback antigo recusado sem revogar a geração nova.

REST posterior: três respostas 200, duas documentadas e uma financeira unknown
sem citações; MCP oficial descobriu nove ferramentas e executou quatro consultas.
401 anónimo, domínio indevido e leitor sem ACL foram verificados.

## Documento real autorizado

Run `bdf66cc2f03e4317a96f253e0b274614`, base independente
`e2e_source050_real_b188b140`: o mesmo DOC-003, 83 páginas físicas, oito páginas
selecionadas para interpretação, 16 janelas. Originais, classificação e ACL do
documento não foram alterados. A conta de fonte continua sem acesso aos contratos
financeiros. Inferência no runtime sem rede e relay com GPU/digest obrigatórios.

16 chamadas Qwen3 8B, JSON validado, 531,11 s observados de geração; três chamadas
de embeddings, 12,39 s; SQL: **51 propostas, 144 chunks e 144 vetores de 1024**.
Tipos: duas divisões, cinco materiais, quatro equipamentos, seis energia,
22 manutenção, quatro relações e oito pendentes. Continuam propostas documentais,
sem confirmação humana ou física inventada. A latência não é uma comparação de
desempenho controlada com a execução anterior.

O supervisor consumidor tinha um deadline curto de 600 s: foi parado apenas esse
supervisor, deixando o worker terminar normalmente no attempt=1. Os deadlines
futuros do harness foram corrigidos; a ativação foi retomada sem repetir inferência.

REST: **8/8 respostas 200**, sete documentadas e financeira unknown/zero citações.
MCP: nove ferramentas descobertas, quatro consultas funcionais e isolamento de
domínio/fonte. O primeiro arranque MCP omitia registry/identidades; a configuração
foi corrigida apenas com política e hashes de identidades, sem passwords PostgreSQL
ou tokens Paperless no MCP. Reutilizaram-se as respostas REST já verificadas ao
retestar MCP; não se ocultou a falha inicial nem se repetiu IA desnecessariamente.

## Restauro e imagem

Backup oficial `pif-backup/3` e restauro para controlo novo passaram: 12 tabelas
com contagens iguais, cinco datasets privados com hash/binding validados pelo
restauro oficial, identidades excluídas e reemissão necessária. Nenhuma pipeline
restaurada foi executada contra targets originais. Usar `migrate --confirm-control-db`
para preparar a DB vazia; `init` também semeia o registry e não é uma DB vazia.

Este ensaio de controlo não substitui um novo checkpoint conjunto das bases e
volumes Paperless. O restauro conjunto v3 de nove bases continua válido para o
seu momento, anterior às duas bases fonte 0.5 e aos novos documentos sintéticos.
Um novo ensaio conjunto atualizado permanece por fazer.

Imagem revista `pdkp-knowledge:source050-v2`, ID
`sha256:c5e7b557cf99ef1cde35f536b7b8eda0073a37c2c79c170d85fe9139c79a60be`.
Build com base por digest e dependências por hashes; SDK 0.3.3 e migrações novas.
O build inicial sem rede falhou por falta de wheels; o build normal obteve apenas
dependências públicas. Inferência documental continuou offline; dados privados
estão excluídos do contexto de build.

## Reproduzir e limites

O venv da Knowledge contém o SDK, não instala um segundo motor de produção.
Para usar a CLI oficial congelada nos ensaios locais, preparar também
`make qa-pif-env`: pglast8.7 é exigido pelo wheel core0.5.0. A instalação fica
no venv do projeto, sem pacotes globais. Uma sincronização exata do venv pode
remover esse suplemento QA; repetir a preparação ou usar `uv sync --inexact`
para o preservar. A instalação PIF central gere o seu próprio ambiente.

`e2e_source050_clients.py --evidence-dir DIRETORIO_NOVO` permite repetir consultas
sem substituir a baseline. O reteste de2026-11-03 passou8/8REST e quatro consultas
MCP do documento real, com GPU local e desconhecido sem citações; evidência em
`local/e2e_real/clients-recheck-20261103/private/`.

Scripts QA: e2e_pif_050.py, e2e_source050_real.py, e2e_source050_lifecycle.py e
e2e_source050_clients.py. Consultar os estados privados antes de repetir; não são
instaladores para bases pessoais. Artefactos em local/e2e_real/source050/ e
source050-real/, com permissões restritas. O primeiro resultado de volume/recovery
foi preservado em initial-result.json; o resultado atual acompanha a nova versão.

36 testes unitários passaram, incluindo dois contratos de isolamento entre
documentos; Ruff passou. Estes testes não substituem as execuções reais acima.

Cada documento continua limitado pelos caps de PDF/provider/processor/resultado;
200 000 componentes de embedding por unidade não são capacidade ilimitada. O
controlo de QA ainda é SQLite. A PIF declara gates de produção como dlt no worker,
TTL/órfãos e recuperação global; não foram dados como resolvidos pelo consumidor.
Office/EML, qualidade semântica humana/visão complexa, deployment pessoal, tailnet,
custódia/offsite e commits assinados também mantêm os seus gates. Nenhum código
interno PIF, serviço global, firewall, VPN ou sysworkspace foi alterado.

Cenário adicional integrado PASS em2026-11-03: OCRdeferred/partially_succeeded
com duas fontes prontas. O defeito de preparação Knowledge foi reproduzido e
corrigido. D1 anterior conservado, D3 novo vazio não projetado, D2/D4 entregues,
parcial invisível por REST/MCP, recuperação/idempotência/revogação verificadas
em PostgreSQL real. Onze chamadas LLM GPU/JSONválidos. O consumidor continua a
exigir succeeded para ativação; o manifesto desse domínio fica indisponível
enquanto houver fontes diferidas. Ver o relatório atual e
[KNOWLEDGE-DEFERRED-009](incidents/KNOWLEDGE-DEFERRED-009.md).

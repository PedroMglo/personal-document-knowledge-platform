# Extensão sanitizada P2 e adaptação do consumidor

A revisão estática independente PIF conferiu os contratos desta extensão.
O ponto posterior sobre a origem de has_archive_version foi tratado num
[delta v3](PIF_ONBOARDING_V3.md), preservando os oito ficheiros e manifesto v2.
A janela de auditoria e os gates operacionais continuam abertos.

Resposta à revisão offline COORD-007. **Código preparado, não aplicado.** P1/P2/P3
continuam sem autorização; pins Knowledge0.5.0/SDK0.3.3 mantidos. Não se executou
PIF0.6, plugin, modelo, pipeline ou SQL; não foram criados tokens/conexões nem
reiniciados serviços. Commits/push continuam suspensos.

## Artefactos completos para revisão

O inventário v1 foi preservado byte a byte, SHA-256
`a5608d6830ad4d60ed63c2b73c37b26321dde087150b202c17ddbc6b2b831916`.
O novo manifesto v2 (`contracts/pif-onboarding-v2/manifest.json`, na revisão histórica) tem SHA-256
`e3ead7ca6d99c6d0caf496d2222dbb13727dbbc7890f5b945295e613bbf3704c`.
Cada ficheiro tem hash no manifesto. A geração lê apenas o inventário público
revisto, schemas/manifests públicos e migrações deste projeto; não lê `local/`,
ficheiros privados de QA, valores de DSN/token ou owner IDs.

| Domínio | Datasets completos | Pipeline com mappings | Tipos SQL / PK | DDL de referência |
|---|---|---|---|---|
| home | 9 contratos (`contracts/pif-onboarding-v2/home.datasets.json`, na revisão histórica) | template (`contracts/pif-onboarding-v2/home.pipeline.json`, na revisão histórica) | metadata (`contracts/pif-onboarding-v2/home.sql-metadata.json`, na revisão histórica) | migrações ordenadas (`contracts/pif-onboarding-v2/home.ddl-reference.sql`, na revisão histórica) |
| personal | 3 contratos (`contracts/pif-onboarding-v2/personal.datasets.json`, na revisão histórica) | template (`contracts/pif-onboarding-v2/personal.pipeline.json`, na revisão histórica) | metadata (`contracts/pif-onboarding-v2/personal.sql-metadata.json`, na revisão histórica) | migrações ordenadas (`contracts/pif-onboarding-v2/personal.ddl-reference.sql`, na revisão histórica) |

Todos incluem record_schemas, record_types, columns, vector_columns e partitioning
source, sem secret_ref/DSN/token. Os doze contract_sha256 podem agora ser
recalculados a partir dos datasets completos e coincidem com v1. A metadata SQL
deriva das migrações públicas, não de uma query live. As referências DDL contêm
as migrações já existentes, incluindo constraints, PK e guards; **não executar
esses ficheiros concatenados como uma migração nova**.

Nota de precisão: a coluna SQL é vector sem typmod fixo; a dimensão1024 é
assegurada pelo registo do modelo e trigger embedding_dimension. Os schemas de
Typed Outputs também exigem exatamente1024 números. Não alegar uma alteração
para vector(1024), nem nova inspeção SQL.

Os dois templates têm revision=1 e hashes canónicos declarados no manifesto.
Na submissão efémera, só processors[0].with.source_refs recebe o envelope atual
autorizado. O template não contém documentos e não é um binding de produção.
Ordem: prepare → AI → embeddings; routing explicita todos os destinos/colunas.

## Releases e modelos escolhidos para a revisão de compatibilidade

Home1.1.0 e personal1.1.0 são os dois conjuntos baseline escolhidos para esta
revisão; cada um contém prepare/AI/embeddings. Wheel/manifests mantêm os hashes
revistos pela PIF. O pacote home foi copiado byte a byte para
`processors/home_ai/releases/1.1.0/`, para poder acompanhar o pacote de fontes
que exclui dist/. Personal1.1.1 permanece alternativa não selecionada; cobertura
factual PARTIAL4/5 não constitui aprovação automática.

A política de extração é explícita e distinta de RAG: Qwen3:8b/digest fixo,
context8192/output4096, timeout1800s/max_records256, schema/instruções do manifest
selecionado. Embeddings documentais: Qwen0.6b/digest fixo/dimensão1024, sem prefixo
de query aplicado implicitamente aos documentos. GPU obrigatória, carga serial,
sem fallback. Estes são limites propostos para o piloto, não capacidade
certificada do serviço permanente. Transporte/runtime continuam pendentes.
Caps excedidos devem falhar fechado; não truncar documentos para caber no perfil.

## Submissão efémera implementada no consumidor

Binding ganha `submission_mode="ephemeral"`, `ttl_seconds` explícito60–86400 e
`template_sha256` obrigatório. O hash valida o template antes de qualquer chamada.
O modo anterior registered mantém-se para configurações anteriores; não há
fallback automático entre modos.

O novo percurso faz dry-run por POST /v1/runs com mode=plan, source_input={},
template efémero, TTL/chave estáveis e cleanup on_expiry. Só depois chama
SDK.submit(ephemeral=...). Não usa SDK.plan nem register. Erro403/timeout interrompe
o percurso; não aumenta scopes nem altera a chave/TTL. A reconciliação seguinte
com o mesmo snapshot conserva a chave; um run_id já persistido é consultado.
Nenhum scheduler/retry engine adicional foi criado.

## Auditoria de ativação e identidade separada

A ativação existente exige prova real de inferência local e recibos pela auditoria
PIF. GET /v1/logs exige audit:read; portanto o runner diário sem esse scope não
deve ser usado implicitamente como verificador. O novo campo opcional
`verification_token_env` permite configurar um cliente de verificação separado,
no mesmo projeto, com runs:read/audit:read e refs revistas. Se o campo estiver
configurado mas faltar a credencial, falha antes de ler fontes ou escrever SQL.
Configurações anteriores conservam o comportamento anterior com uma só identidade.

O manifesto **propõe** essa identidade para decisão do owner; não a emite nem
concede audit:read ao runner. A auditoria revela o projeto, sem filtro por ref.
Se esse acesso não for aprovado, é preciso acordar outra prova oficial da PIF;
não enfraquecer a ativação nem assumir um endpoint de atestação inexistente.
O endpoint atual também limita o histórico a100 eventos; um run cuja prova
completa já não esteja disponível falha fechado. Rever a suficiência desse
transporte antes de ativar coleções maiores.

## Arquivo ausente, OCR pendente e revogação

Após uma enumeração completa com ACL, o reconciler mantém separados:

- Revogação/remoção confirmada: aplica a retração existente.
- Falta de has_archive_version=true no perfil archive_pages: prepara essa fonte
  como pending, conserva partições PIF e não submete nenhuma pipeline desse scan.
  Não remove a fonte do manifesto para simular sucesso nem invoca fallback original.
- Arquivo existente e OCR vazio: continua no manifesto completo para o tratamento
  source_deferred da PIF. Partial continua sem ativação Knowledge.

A revisão de metadados inclui agora has_archive_version; quando o arquivo fica
pronto, o snapshot muda e permite nova geração. **Isto muda os hashes de revisão
calculados pelo código candidato**: índices existentes precisam de reconciliação
autorizada antes de usar esta versão. Os serviços atuais não foram atualizados,
e os dados QA não são promovidos às bases de produção.

## Verificações dirigidas e limites

Validação estática: dois templates passaram o JSON Schema PIF público, doze
schemas/mappings completos e seis conjuntos de argumentos passaram; hashes de
datasets e artefactos foram conferidos. [Recibo estático](../validation/pif-onboarding-v2-static.json).
SDK0.3.3 real com MockTransport verificou o protocolo HTTP do novo percurso;
testes locais cobrem403/timeout/chave/TTL, hash, fonte pendente, enumeração
incompleta, revogação e cliente verificador separado. Não são execução PIF0.6
nem testes de persistência real. Não se repetiu a bateria E2E/LLM.
Os12testes novos passaram; sete regressões diretamente relacionadas também
passaram. [Recibo dos testes novos e hashes de código](../validation/pif-onboarding-v2-consumer.json).

Compatibilidade com sandbox corrigido, autorização/caller Tailscale, credenciais,
transporte permanente, durações/TTL/rotação, namespace QA e backup coordenado
continuam NOT_RUN/pendentes. Não instalar o código preparado em produção antes
desse handoff. A imagem atualmente aplicada continua fe044317..., anterior a
estas alterações do reconciler/metadados.

O gerador recusa sobrescrever um bundle existente. Para alteração de bytes,
preparar outra versão para revisão; v1 e v2 são preservados. Verificar os dados
públicos existentes sem executar a PIF:

```sh
.venv/bin/python -m scripts.check_pif_handoff_v2
```

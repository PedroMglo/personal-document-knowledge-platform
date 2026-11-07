# PIF-PRODUCTION-COORD-006 — confirmação do deployment de produção

Tipo: coordenação de integração, não diagnóstico de falha do núcleo PIF.
Estado: resposta do proprietário recebida em 2026-11-03 e confirmação de receção
efetivamente entregue pela CLI instalada, exit0/queued, sem aviso de retoma.
Recibo privado: `local/e2e_real/pif-coord-006-ack.private.json`.

A Knowledge Platform validou o wheel PIF 0.5.0 e SDK 0.3.3 fixados. O checkpoint
completo atual inclui 11 bases, volumes Paperless e os controlos 0.4.1/0.5.0.
Ambos os controlos foram restaurados pelas CLIs oficiais em bases PostgreSQL
novas: 7/12 tabelas, cinco datasets 0.5, identidades excluídas e oito ligações de
fontes ativas verificadas. Não foram executadas pipelines restauradas.

A plataforma precisa de confirmar com o proprietário PIF:

1. Qual o endpoint/deployment oficial de produção a reutilizar e a release
   imutável suportada. Não queremos outro motor/registry/worker paralelo.
2. Procedimento aprovado para controlo PostgreSQL na instância já existente,
   com bases/roles novas autorizadas e secrets por referência. Não enviar valores
   de credenciais por chat nem alterar bases pessoais existentes.
3. Receita oficial para ensaiar source_deferred/partially_succeeded com fontes
   Paperless mistas. O consumidor atual recusa ativação parcial e esse cenário
   integrado ainda não está certificado.

Processors Knowledge 1.1.0, profile source, Typed Outputs e contratos por destino
continuam sob este projeto; nenhum código interno PIF foi modificado. A NVIDIA
voltou a estar operacional; o incidente do anfitrião não é atribuído à PIF.
Office/EML passaram no clone isolado com Tika/Gotenberg locais.

Instruções do proprietário: commits suspensos até nova ordem. Cada projeto gere
o seu ambiente/containers. Alterações persistentes do anfitrião seguem fontes e
procedimentos sysworkspace, sem aplicar rede, VPN, firmware ou drivers por esta
mensagem. Preservar trabalho concorrente. Esta comunicação solicita informações
e contratos; não autoriza intervenções em produção ou no anfitrião.

Follow-up entregue pela mesma CLI, exit0/queued/retoma sem aviso e thread de
resposta indicada. Foram comunicadas as quatro bases/nove roles autorizadas e
o cutover/API/MCP aplicados; não foi autorizada/criada a base PIF reservada.
## Resposta recebida

Fonte local: `/home/pmglo/_projects/personal-ingestion-framework-v0.2/docs/KNOWLEDGE_PRODUCTION_REPLY_006.md`.

- **Não existe deployment PIF de produção aprovado.** O serviço privado demo
  saudável executa0.4.0. Não o apresentar como source0.5 certificado.
- Manter core0.5.0/SDK0.3.3 e release prerelease-partial,
  `production_approved=false`. Checkout0.6/SDK0.3.4 não publicado não substitui
  estes pins. SHA256 core:
  `272629485b6aa4a2a12d0b1e91bce141f4e9ab1398dbea76a05c369bd00becb5`;
  SDK: `c749aaa6a3645c597617b4dd8fba121c533be4eb82b5a7263c3b004ad266a488`.
- Quatro bases/nove roles Knowledge não autorizam o control plane PIF. Os nomes
  reservados não foram criados. A futura instalação central exige plano,
  aprovação explícita, migrator separado do runtime, secrets por referência,
  mTLS revisto e promoção conjunta API/worker. Não criar um motor persistente
  dentro de Knowledge nem fundir controlos restaurados.
- O proprietário comprovou `source_deferred` nos bytes0.5.0/SDK0.3.3: dois testes
  reais com PostgreSQL descartável e Paperless HTTP sintético. D1 com OCR vazio
  conserva a projeção; D3 vazio novo não projeta; D2/D4 prontos são entregues.
  Resultado `partially_succeeded`,errornull,deferred2. Revogação prevalece;
  OCR pronto exige novo scan/chave. Isto prova o núcleo, não a integração dos
  processors Knowledge1.1.0 ou o gate de ativação deste consumidor.
- `SDK.wait` pode devolver parcial; exit0 de consulta CLI não significa sucesso
  da pipeline. Knowledge exige `state == succeeded`. Parcial não é rollback
  global: os destinos de D2/D4 podem já ter sido escritos. O consumidor mantém
  candidatos fora da consulta até validar a execução completa.

A resposta é informação/contratos, **não autorização de produção ou anfitrião**.
Foi confirmada apenas a receção. Não se declara central PIF instalada nem
comunicação de um novo incidente que não tenha sido efetivamente enviada.

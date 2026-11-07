# Execução autorizada até produção — 4 de novembro de 2026

**Delta07-11:** serviço diário instalado PASS/exit0, backup fresco cifrado e
SanDisk conferido, serviços/reconciler retomados e status READY.
[Recibo atual](../validation/production-20261107.json). O caso real83páginas foi
cancelado após timeout de lote1800s e retries; não promove dados QA. O suporte
configurável3h foi aprovado pelo proprietário e está em coordenação PIF.
Uma recusa anterior à captura foi recuperada sem repetir o callback falhado.
Ver [operação do backup](COORDINATED_BACKUP.md) e [ambientes](QA_ENVIRONMENTS.md).

**Delta04/05-11:** o novo hook com callback oficial passou captura real, cifra,
cópia e retoma; timer ativo para05-11 às03:19. Recibo
[coordinated-backup-20261104.json](../validation/coordinated-backup-20261104.json).
Portal/API remoto confirmado pelo proprietário. A prova real final0.6 está
preparada só no clone QA e aguarda reposição das credenciais QA24h expiradas.

O proprietário autorizou expressamente P1/P2/P3: «autorizo tudo ate à produção!».
As propostas COORD007 anteriores conservam o seu valor histórico; a ausência de
autorização indicada nesses documentos foi ultrapassada por esta decisão.
Continuam válidas as fronteiras de privacidade, autenticação, GPU obrigatória,
recuperação e preservação dos originais. Commits/tags/push dos projetos continuam
suspensos. A integração necessária do anfitrião tem registo assinado próprio em
sysworkspace, sem incluir alterações de outras tarefas.

## Aplicado e verificado

| Componente | Evidência e limite |
|---|---|
| Arquivo Paperless / PostgreSQL5432 | Deployment anterior preservado: quatro bases, mTLS, conta/password/ACL e originais conservados |
| HTTPS privado | Paperless8444, API8445, MCP8446; autenticação mantida, sem Funnel ou alterações Proton/firewall |
| Runtime local de produção | Compose `pdkp-inference`, dois serviços com restart; backend sem rede, relay127.0.0.1:11435, apenas dois modelos/digests aprovados, pesos somente leitura |
| GPU e isolamento | Inferência sintética Qwen3:8b e embeddings1024 efetivamente executados na NVIDIA; sem rotas externas no backend, sem fallback CPU/cloud; admissão do conteúdo condicionada a CUDA |
| Imagem Knowledge | `sha256:1fcadf42ed3b1ad528d39157209f4ea494dbaec5fd98f3d58e27d0027887a596`, construída sem rede; SDK0.3.4 com SHA revisto; restantes dependências inalteradas |
| REST/MCP nessa imagem | Clientes reais passaram, nove ferramentas, acesso cruzado recusado, credenciais e HTTPS conservados; sem reimportar documentos |
| Checkpoint oficial PIF pré-troca | SHA `a7c4d1cdef91fae0e4c4481ab78f560b8ba0aca509bbafb86a9eb7ddc01e611c`, cifrado, bytes recuperados verificados e cópia SanDisk relida |
| P1 central PIF | Owner comunicou duas units rootless ativas na imagem final0.6.0, PostgreSQL/mTLS e smokeHTTPS real com snapshot129eventos; não implica ainda certificação P2/P3 |
| Preparação do piloto | Duas bases novas no PostgreSQL QA55439 existente, dois PDFs raster sintéticos importados/OCR no clone18090, arquivo PDF e original SHA verificados; exatamente uma fonte visível por conta |
| P2 integrado | PASS nos dois projetos sintéticos: `succeeded/attempt1`, inferência e embeddings GPU reais, Typed Outputs, nove/três targets, auditoria completa oficial e SQL conferido |
| Pesquisa/consumo do piloto | PASS: lexical/vetorial/híbrida, factos com estado, fontes/página, respostas RAG com referências corretas, nove ferramentas MCP e negações ACL/anónimo/entre domínios |
| P3/controller | PASS: reconciler ativo, readonly/unless-stopped; ambos os projetos succeeded, fontes inicialmente zero por ACL/opt-in |
| Credenciais | Quatro identidades novas verificadas e quatro antigas revogadas; depois quatro diretórios por papel montados RO, com timer PIF automático ativo e sem copiar valores publicados |
| Backup e agenda | PASS: quatro bases/quatro diretórios/configuração/checkpointPIF cifrados e cópia SanDisk; timer03:15+até5min, recovery e alerta ativos |
| Restauro SQL final | PASS: quatro bases novas no QA55439 existente;75/8/30/11tabelas e1471/5/10/9linhas, todos os dados/sequências iguais aos dumps |
| Integração do anfitrião | Sysworkspace `5fd839e` regista HTTPS/GPU Knowledge; `0045f99` é o registo da promoção PIF pelo respetivo owner. Hooks e assinatura mantidos; sem push |

O commit assinado sysworkspace `fde99ad` regista a agenda, recovery, alerta e
manifesto HOME: seis ficheiros desta tarefa, hooks/assinatura verificados, sem
push. O contexto systemd NoNewPrivileges foi verificado sem outra captura.
O ponto de recuperação histórico de4 de novembro tem SHA256
`cca83a470a62421565dffdfcdd6bfd5248863f929540232666f2588801d2df9e`.
O checkpoint PIF incluído tem SHA256
`41afb3d58b951059cf1a0f5f921c0600ff50ac7950157fa2840d4205676be906`;
o owner reportou o seu restauro dirigido, sem executar controlos restaurados.

Os recibos privados ficam em `local/production/`. Os dados QA não são promovidos
como inventário real ou factos pessoais. Os domínios de produção continuam a
respeitar as tags, aprovação do proprietário e ACL: criar um serviço não concede
acesso aos contratos ou a outros documentos sensíveis.

`make production-status` consulta a saúde local, inventário de modelos/digests,
presença NVIDIA, reconciler e último backup sem submeter jobs ou carregar modelos.
O código2/`ACTION_REQUIRED` indica um serviço/GPU indisponível, credenciais perto
de expirar ou um backup/contrato de manutenção por recuperar. O
[recibo sanitizado](../validation/production-20261104.json) separa estes resultados
da aceitação E2E integral.

## Modelo operacional preparado

O reconciler usa submissão efémera explícita, sem `pipelines:write`, sem fallback
para registo de pipeline e sem instalar código durante jobs. O runner e o
verificador têm credenciais distintas. Ficheiros0600 são lidos de novo em cada
ciclo, permitindo rotação atómica sem embutir o bearer no binding ou na imagem.
A produção deve selecionar `audit_transport=run-snapshot-v1`: usa **SDK.audit()**
oficial, com páginas, hashes e completude; nunca volta à janela100 para mascarar
uma prova incompleta. Só `succeeded` e prova GPU/modelo/destinos/SQL/ACL permitem
ativar uma fonte.

`scripts/daily_production_backup.py` é o callback Knowledge para uma manutenção
coordenada pelo owner PIF. Faz dump das bases configuradas, copia os quatro
diretórios Paperless e configuração privada revista, inclui um checkpoint PIF
oficial opaco e cifra tudo. Reinicia os serviços próprios por journal, autentica
o arquivo e verifica a cópia no SanDisk. Não cria bases de restauro diariamente,
não inclui a chave de recuperação/CA privada ou identidades PIF e não implementa
um segundo drain/control plane. A agenda usa `pif-coordinated-backup/1` sobre `pif-maintenance/1`,
com owner/journal duráveis. Os hashes do hook/callback são fixados em plano privado;
um upgrade exige rever esse plano. Se o SanDisk faltar, `--retry-offsite` copia
o mesmo arquivo verificado sem repetir dumps ou parar serviços.

## Recuperação e limites da validação

O recibo PIF `pif/identity-rotation/v1` confirma timer enabled/active e primeiro
serviço success/exit0; integração sysworkspace assinada `c03ed15`. O ciclo inicial
preservou as quatro identidades, sem mudar imagens/PIDs API/worker. A rotação
devida segue a política7dias/48h/grace15min e o lock comum de manutenção.

O complemento de configuração final tem43ficheiros e SHA256
`9297a73aa6303023ff67e7bf942a0175b3659c72aa3799fadfce8f83d6cfd37e`,
cifrado e conferido no SanDisk, sem nova captura SQL ou paragem de serviços.
Inclui os bindings e referências dos quatro papéis, sem valores bearer PIF.
O pacote de software público preserva três imagens, Ollama0.24.0 e os dois
modelos já instalados;10.56GB, SHA256
`a959913e6ac7d2c0a01b626ca9a5c8024b4055bf2a5f24313e2d4c0e066bc235`,
cópia SanDisk verificada. Não inclui documentos/credenciais nem o runtime PIF,
cuja recuperação pertence ao respetivo owner. Não foram descarregados modelos.
A antiga API QA PIF0.5 foi parada e preservada; o motor ativo é o central0.6.

O piloto home produziu duas divisões, dois materiais e um equipamento documentado;
personal produziu um facto genérico. Todos permanecem `proposed`; a classificação
documental não é confirmação física. Home reteve áreas14/24m², cerâmicaSYN-K240,
isolamentoXPS60mm e modeloAQS Nova240 corretos, mas omitiu outros campos da fixture.
Personal guardou um facto pouco informativo sobre o tipo do documento. A pesquisa
e o RAG recuperaram a referência do pavimento e o modeloAstroQ720 corretamente
dos chunks completos. Isso demonstra a integração; a cobertura da extração
permanece parcial. A comparação dirigida adicional do prompt1.1.1 no core final
ficou NOT_RUN; as três releases foram depois admitidas só em QA. A avaliação
Office4/5 anterior foi preservada, sem alterar a seleção de produção automaticamente.

Não se confunde código preparado com execução aprovada. As provas históricas de
OCR, documentos reais, formatos Office/EML, ACL, revogação e restauro continuam
válidas no respetivo perfil; não são repetidas sem uma mudança que o justifique.

A custódia da chave de produção no KeePassXC foi confirmada pelo proprietário;
a chave QA antiga continua sem confirmação. Ver [RECOVERY_KEYS.md](RECOVERY_KEYS.md).
Login Paperless remoto foi confirmado; API/MCP noutro dispositivo e
negação por um peer tailnet não autorizado não foram demonstrados nesta etapa.

# Recibos de validação

[interface-sources-20261107.json](interface-sources-20261107.json) regista CI/release
candidata publicados, limpeza recuperável dos exemplos, revisão visual sintética
e encerramento do servidor temporário. A descoberta Drive ainda não é ingestão;
o recibo declara a referência raw cloud gerada e o limite de retenção verificável.

[coordinated-backup-20261107.json](coordinated-backup-20261107.json) regista a
captura fresca pelo serviço diário instalado, cópia externa verificada e retoma.
A tentativa recusada anterior permanece falhada no seu journal; não é um novo
restauro ou uma repetição dos pilotos P2.

[coordinated-backup-20261104.json](coordinated-backup-20261104.json) comprova o
novo percurso de callback oficial, uma captura real, cipher/offsite, retoma e
agenda reativada. Não contém documentos, credenciais ou uma alegação de novo
restauro SQL. Os checkpoints anteriores conservam os seus âmbitos.

[production-20261107.json](production-20261107.json) acrescenta a recuperação
e o serviço diário fresco ao checkpoint anterior; distingue o run real cancelado
de resultados já aprovados.

[production-20261104.json](production-20261104.json) é o checkpoint base de
produção: PIF central0.6, dois pilotos integrados, recorrência, credenciais por
papel/rotação automática, backup, restauro, custódia e software no SanDisk.
Separa os PASS operacionais da cobertura factual PARTIAL e dos NOT_RUN remotos.
Não repetir QA para regenerar esta documentação.

[current.json](current.json) contém apenas campos selecionados dos resultados
reais: modelos/digests, execuções QA, contagens, estados, chamadas GPU, recusas de
acesso, imagem aplicada e verificação da cópia cifrada externa.

Não contém respostas, OCR, factos, IDs de documentos, contratos, credenciais,
chaves ou configurações privadas. Os artefactos completos ficam em `local/`.
Os hashes e contagens não substituem revisão semântica nem certificação de release.
O [relatório E2E](../E2E_VALIDATION_REPORT.md) distingue QA de produção e os limites
de cada prova. A extração Office continua PARTIAL; não é aprovação E2E integral.

[pif-onboarding-v2-static.json](pif-onboarding-v2-static.json) verifica os contratos
públicos completos, hashes, mappings e argumentos, sem runtime PIF.
[pif-onboarding-v2-consumer.json](pif-onboarding-v2-consumer.json) regista os12testes
locais novos e hashes de código; usa SDK0.3.3/MockTransport, sem SQL/inferência.
Esse recibo preserva o checkpoint estático anterior ao deployment0.6; o resultado
operacional posterior está no recibo de produção acima.

[pif-onboarding-v3-metadata.json](pif-onboarding-v3-metadata.json) regista os15casos
locais novos de transporte da metadata Paperless. Preserva o recibo v2 e atualiza
o hash apenas da fonte alterada, acrescentando o teste novo. Sem serviço live,
SQL, inferência ou deployment. Os oito artefactos de contratos v2 não mudaram.

Atualizar a partir dos recibos já existentes, sem reexecutar testes:

```sh
.venv/bin/python -m scripts.export_validation_receipts
```

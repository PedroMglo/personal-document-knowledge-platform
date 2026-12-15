# P2 v3 — proveniência da disponibilidade de arquivo

Delta sobre a [extensão v2](PIF_ONBOARDING_V2.md), em resposta à revisão estática
independente PIF. **Código preparado, não aplicado; serviços reais não consultados.**
P1/P2/P3 e commits/push continuam sem autorização.

Manifesto v3 (`contracts/pif-onboarding-v3/manifest.json`, na revisão histórica), SHA-256
`e301e11f2dfbb3a42b8379084805400d5a5770d62fcc7c7821689d9612fc2416`.
O manifesto v2 e os seus oito ficheiros permanecem byte a byte iguais. Os doze
datasets, schemas, mappings, templates e releases não mudaram. Não se pede nova
bateria nem repetição da revisão desses contratos.

## Correção limitada ao transporte Paperless

`Paperless.get_document` consulta primeiro GET api/documents/{id}/, como antes.
Se o documento for visível, consulta explicitamente GET
api/documents/{id}/metadata/ usando o **mesmo cliente, origem, token e versão API10**.
Não segue redirects nem usa proxies de ambiente. Apenas has_archive_version é
combinado com o detalhe; outros campos da metadata não são copiados.

O valor de metadata/ é autoritativo mesmo se o detalhe contiver outra flag:

- true: o arquivo está declarado disponível; OCR vazio continua no percurso
  deferred PIF existente.
- false: aplica a política archive/pending preparada em v2, preservando partições
  PIF e bloqueando a submissão completa sem truncar o manifesto.
- Metadata recusada, inexistente, inválida, sem flag booleana, com erro HTTP,
  timeout ou redirect: SourceUnavailable. Não retorna documento ausente, não
  infere false e não inicia pending/revoke por ausência dessa metadata.

403/404 no próprio detalhe mantêm o comportamento anterior e não provocam uma
consulta adicional de metadata. O reconciler termina a enumeração/obtenção de
documentos antes das alterações; uma falha desta leitura interrompe esse passo.
A mudança false→true da metadata altera metadata_revision mesmo com detalhe e
OCR idênticos, permitindo uma nova geração quando o arquivo ficar pronto.

Isto fecha a preparação da obtenção explícita solicitada na revisão. **Não é
evidência de uma chamada ao Paperless real nem certificação do servidor servido.**
A versão candidata acrescenta um GET por documento visível; a latência deve ser
medida no piloto autorizado dentro dos limites ACL existentes, sem relaxar ACL
ou introduzir cache de permissões para contornar esse custo.

## Verificação dirigida

15 casos locais de transporte passaram em0,21s, usando httpx.MockTransport e
respostas sintéticas: flag ausente no detalhe ou contraditória, identidade e
versão iguais nos dois pedidos, metadata inválida/recusada/indisponível, recusa
de redirects, detalhe sem acesso e transição de disponibilidade. Não se repetiu
E2E, extração, SQL ou inferência. Ruff dirigido passou.

[Recibo e hashes de código](../validation/pif-onboarding-v3-metadata.json).
O hash de paperless.py foi atualizado só no recibo novo; o recibo v2 foi preservado.
Os outros três hashes de fonte do recibo v2 continuam iguais. O teste novo também
tem hash no manifesto v3. Nenhum package foi instalado ou plugin importado.

## Auditoria e operação permanecem abertas

Parecer posterior PIF: o delta de metadata foi conferido e foi proposto um
[piloto com budget delimitado](PIF_PILOT_DECISION.md): uma fonte visível por
projeto, attempt1, sem concorrência/retry e até20eventos da run. A contagem
estática16home/10personal não certifica a janela live nem autoriza execução.
O texto seguinte conserva o limite operacional: continua sem piloto medido.

O limite100 de GET /v1/logs permanece intacto. A identidade audit:read proposta
continua separada do runner e depende de aprovação do owner. Não há budget de
eventos do piloto certificado nem garantia de que um documento caiba na janela;
isso exige acordo do owner PIF ou transporte oficial de prova completa. Se a prova
estiver incompleta, a ativação continua recusada. Não copiar SQL ou inventar um
endpoint de atestação para contornar este gate.

Compatibilidade real com core0.6/SDK0.3.4/sandbox corrigido, P1/P2/P3, caller,
runtime definitivo, credenciais/rotação, namespaces e backup coordenado permanecem
NOT_RUN/pendentes. Pins e imagem de produção fe044317... não foram alterados.

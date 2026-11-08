# Automação, Drive e utilização diária

O uso diário dispensa executar PIF e Paperless separadamente. O Paperless guarda
os documentos e faz OCR. A PIF executa recolha e processamento; os agentes usam
Knowledge API/MCP com fontes e permissões verificadas.

```mermaid
flowchart LR
  D[Pastas Drive autorizadas] --> I[Recolha PIF por configuração]
  U[Upload pela UI Paperless] --> P[Arquivo único Paperless]
  I --> P
  P --> O[OCR local e classificação]
  O --> T[Trigger autenticado e reconciliação]
  T --> F[PIF central]
  F --> L[IA local na GPU]
  L --> V[Typed Outputs e contratos de routing]
  V --> K[PostgreSQL e pgvector por domínio]
  K --> A[Knowledge API e MCP]
  A --> R[Agentes locais com acesso autorizado]
```

## O que já funciona e o que falta

| Percurso | Estado verificado |
| --- | --- |
| Consulta, classificação, OCR e arquivo no Paperless | Operacionais |
| Reconciliação Paperless → PIF central | Implementada; serviço verifica a cada 60 segundos |
| Endpoint de hint `POST /v1/hooks/paperless` | Autenticado; ligação do workflow final ainda por validar |
| REST/MCP, IA local e dois domínios | Provas da coordenação 008 aceites |
| PDF integral de 83 páginas no runtime final | Falhou por limite de 1800s; [novo perfil de três horas](LONG_DOCUMENTS.md) preparado, ainda NOT_RUN |
| Recolha automática Google Drive | Lacuna de conector comunicada ao owner PIF; ainda não executada |
| UI de gestão de novas fontes | Handoff/configuração por fechar com a PIF; não anunciar disponível |

O trigger é um aviso; a fonte continua a ser verificada no Paperless. A
reconciliação periódica recupera avisos perdidos, atualizações e mudanças de ACL.
`succeeded`, recibos completos, revisão atual e prova da GPU continuam necessários
para tornar uma projeção pesquisável. Um erro não publica conhecimento parcial.

Na verificação do transporte, a API respondeu200 no anfitrião por loopback e
HTTPS privado; o acesso HTTPS a partir do container Paperless foi recusado.
Não foi configurado um workflow que apontasse para esse caminho nem criada uma
credencial para o forçar. A reconciliação periódica mantém a automação existente;
o webhook direto continua por fechar, sem alterações à rede do anfitrião.

## Origem Drive inicial e origens futuras

O proprietário indicou uma única pasta e descendentes. A referência e o inventário
estão em `local/production/drive-intake/inventory.private.json`, fora do Git.
A descoberta por metadata encontrou 31 ficheiros visíveis em 9 subpastas: 21 PDF,
5 JPEG, 2 Sheets, 1 Doc e 2 MP4. Não foram submetidos novos imports ou inferência por
esta descoberta. O conector ChatGPT não fornece credenciais ao worker PIF.
Houve também um pedido raw que gerou só uma referência privada do conector, sem
texto/inferência ou importação; esse caminho foi suspenso. A retenção interna da
referência não é verificável nesta sessão. Ver o
[registo da fronteira de privacidade](incidents/KNOWLEDGE-DRIVE-010.md).

A PIF deve fornecer a conexão read-only, paginação, revisões, deduplicação,
execução manual/recorrente e recibos. Knowledge fornece a política de arquivo,
domínio e ACL. Novas drives/pastas exigem configuração autorizada; não se abrem
wildcards nem se duplicam motores, registries ou Paperless.

O [recibo proposto](../contracts/archive-intake-receipt-v1.schema.json) descreve
identidade/revisão da origem, hash e ID Paperless. Está **para revisão**, sem
endpoint novo ou integração funcional implícita. A implementação usará interfaces
oficiais confirmadas pelo owner PIF. A emissão de um recibo não valida factos.
A aceitação exigirá auditoria oficial e reverificação no Paperless; um booleano
de ACL no JSON, isoladamente, não prova autorização nem concede acesso a agentes.

PDF e imagens seguem o suporte documental do Paperless. Exportações de ficheiros
Google nativos precisam de política de formato e proveniência aprovada. Os dois
MP4 ficam pendentes: o perfil documental atual não certifica arquivo nem extração
de vídeo. Formato desconhecido, falha de download e OCR pendente não simulam
ausência/revogação nem removem uma projeção anterior.

Apagar ou perder acesso a uma origem Drive interrompe a recolha e pede revisão;
não deve apagar automaticamente o arquivo Paperless. Acesso aos agentes continua
a depender da classificação e das permissões do arquivo.

Uma alteração do ficheiro remoto deve produzir uma versão no mesmo documento,
com proveniência da revisão. O [contrato nativo de versões](PAPERLESS_VERSIONS.md)
foi verificado num único caso sintético QA: mesmo ID/OCR, nova revisão, permissões
preservadas. Isso não certifica ainda o conector Drive ou a sua identidade.

## Onde se utiliza cada interface

No **Paperless**, consultas os ficheiros importados, pesquisas texto, corriges
classificação, etiquetas e permissões e usas vistas guardadas. A origem Drive/
pasta deve acompanhar o documento como metadata, para filtrar o arquivo.
Configurar origens e consultar o estado da recolha pertence à gestão da integração;
Paperless não é um explorador direto das pastas remotas.

No **portal Knowledge**, pesquisas significado, perguntas à IA local, consultas
inventário e revês factos com evidência. Respostas mostram texto e fontes; métricas,
SQL, configurações e JSON de diagnóstico ficam fora da apresentação diária.
Uma conta de leitura não recebe controlos de escrita/revisão/administração.

Os **agentes locais** ligam ao MCP com uma identidade do domínio certo. Os
documentos financeiros ficam no domínio pessoal restrito; um agente de manutenção
da casa não herda esse acesso por partilharem a mesma pasta de origem.

## Separação de desenvolvimento

Produção mostra dados reais autorizados. Fixtures, demos e interfaces temporárias
de revisão pertencem ao ambiente `develop`, com perfis, portas e dados separados.
Os exemplos não são copiados para produção. A revisão visual desta alteração usou
uma janela/perfil temporários e o servidor 18379, ambos encerrados no fim.

Na limpeza de 07-11, 14 documentos sintéticos foram movidos para a reciclagem recuperável
do Paperless. Os três reais conservaram IDs, OCR, owner, ACL e ficheiros; os títulos
passaram a corresponder aos nomes originais. O plano de reversão fica em
`local/production/interface-review/cleanup-plan.private.json`. Não esvaziar a
reciclagem para fazer a validação parecer limpa.

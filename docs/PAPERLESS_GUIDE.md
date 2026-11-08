# Usar o Paperless no dia a dia

O Paperless é o arquivo central. Podes guardar e encontrar documentos mesmo sem
os enviar para uma base de conhecimento. OCR transforma o texto de digitalizações
em texto pesquisável; não garante que plantas, tabelas ou manuscritos sejam
interpretados corretamente. Nesta instalação, a IA nativa do Paperless está
desativada: extração inteligente, embeddings e respostas pertencem ao percurso
PIF/Knowledge com modelos locais.

[Voltar ao início](../README.md) · [Rotinas Knowledge](DAILY_USE.md) ·
[Arquitetura](ARCHITECTURE.md)

## Entrar e importar

1. Abre http://localhost:18080 na estação. A conta existente é `labadmin`, com a
   password que escolheste. Para alterar a password, usa o menu do utilizador e
   **O meu perfil / My Profile**; não precisas de uma password de base de dados.
2. Na área de documentos, usa o botão de upload ou arrasta o ficheiro. O texto
   exato dos botões pode variar com o idioma da interface.
3. Acompanha o processamento/tarefas até concluir. Uma miniatura ou upload aceite
   ainda não comprova que o OCR terminou.
4. Abre o documento. Confere o original, o texto reconhecido e os metadados.
   Pesquisa uma palavra que consigas ler no documento para avaliar o OCR.
5. Revê título, tipo, correspondente, data, proprietário, permissões e tags.
   A instalação tem o workflow ativo `PDKP - Review incoming`, que marca entradas
   para revisão. Confirma sempre o resultado da importação.

Faz upload pela UI/API ou usa **cópias temporárias**. Não configures a pasta dos
teus originais como diretório de consumo: o consumidor pode remover o ficheiro
que processou. Não reimportes um documento só para o disponibilizar noutro domínio.

## O que significa cada campo

| Campo/conceito | Utilização prática | Exemplo ilustrativo |
|---|---|---|
| Título | Nome curto que reconheces facilmente | `Manual — máquina de lavar — modelo X` |
| Tipo de documento | A natureza do documento | Manual, Garantia, Fatura, Planta ou Contrato |
| Correspondente | Pessoa/organização de origem ou destino | Fabricante, loja, prestador ou banco |
| Etiquetas/tags | Vários assuntos ou estados em simultâneo | `KB/Casa`, `Rever/Indexacao` |
| Data do documento | Data de emissão/referência | Data da fatura; diferente da data de importação |
| Campos personalizados | Atributos adicionais que preenchas quando conhecidos | Fabricante, Modelo ou Divisao |
| Proprietário e permissões | Quem pode ver ou alterar o documento | Conta e grupos explicitamente autorizados |
| Vistas guardadas | Atalhos para filtros e ordenação | Documentos por rever ou garantias |
| ASN, se utilizado | Referência para encontrar o original físico | Número de uma pasta/caixa física |
| Caminho de armazenamento, se utilizado | Organização física dos ficheiros pelo Paperless | Não cria domínio nem concede acesso |

Uma tag pode pertencer a muitos documentos e um documento pode ter várias tags.
Não precisas de copiar o mesmo documento para pastas temáticas. As barras `/` nos
nomes atuais fazem parte do nome; não significam automaticamente uma árvore de
permissões. A hierarquia de tags do Paperless é uma configuração distinta.
Os conceitos gerais seguem o [manual oficial da versão 3.4](https://github.com/paperless-ngx/paperless-ngx/blob/v3.4.0/docs/usage.md).

<a id="etiquetas-que-ja-existem"></a>

## Etiquetas que já existem

Inventário observado nesta instalação. Nenhuma tag foi removida ou renomeada
para preparar este guia. Algumas pertencem aos ensaios e não são necessárias
para classificar os teus documentos normais.

| Tag exata | O que faz nesta plataforma | Quando usar |
|---|---|---|
| `Rever/Indexacao` | Documento por rever; impede indexação Knowledge mesmo que tenha aprovação | Manter enquanto não revês classificação, privacidade e destino |
| `Indexacao/Aprovada` | Autoriza a rota normal quando todas as outras condições também são cumpridas | Depois da revisão, num domínio que aceite essa aprovação |
| `KB/Conhecimento` | Encaminhamento para o domínio genérico `personal`, com base própria | Documentos de qualquer tema autorizado que não precisem de um modelo específico |
| `KB/Casa` | Indicação de encaminhamento para o domínio técnico da casa configurado | Manuais, materiais, equipamentos e documentação técnica pertinente |
| `Sensivel/Restrito` | Veto nas rotas técnicas gerais; uma rota restrita exige política própria | Contratos pessoais, informação financeira e outros conteúdos sensíveis |
| `KB/Sintetico` | Identificação de documentos de ensaio | Apenas testes, sem misturar com documentos pessoais |
| `KB/PIF050` | Rota genérica do ensaio PIF 0.5 | Apenas validação sintética |
| `Indexacao/PIF050` | Aprovação específica desse ensaio | Apenas validação sintética |
| `KB/PrivateValidation` | Rota restrita da validação com documento real | Apenas o domínio QA privado autorizado |
| `Indexacao/PrivateValidation` | Aprovação própria desse domínio QA restrito | Apenas essa validação; não amplia a rota da casa |

`Indexacao/Aprovada` aprova **a utilização documental**, não aprova os factos que
a IA venha a extrair. `KB/Casa` não cria divisões nem equipamentos e não prova
que estejam instalados. **Nenhuma tag substitui as permissões do Paperless.**

`KB/Conhecimento` foi criada na preparação de produção. `KB/Veiculos` e
`Divisao/Cozinha` continuam exemplos que não foram criados por esta tarefa. Para
outro tema podes arquivar já no Paperless; para uma base Knowledge própria,
segue [DOMAINS.md](DOMAINS.md). Criar uma tag não cria base, roles ou pipeline.

## Tipos, campos e regras já preparados

Os tipos existentes são **Contrato, Fatura, Garantia, Manual e Planta**. Escolhe o
que descreve o documento, independentemente do tema: uma fatura de um veículo e
uma fatura de um eletrodoméstico podem partilhar o tipo Fatura.

Os campos personalizados existentes são **Divisao, Equipamento UUID, Fabricante e
Modelo**. Preenche só o que sabes. `Equipamento UUID` é uma ligação técnica a um
registo existente; deixa-o vazio se não tens esse identificador. `Divisao` ajuda
a classificação, mas a associação canónica na Knowledge exige uma divisão válida
com UUID. Não inventes fabricante/modelo a partir de uma imagem pouco legível.

O workflow `PDKP - Review incoming` reage à adição de documentos e prepara a
revisão. Os workflows e as regras de correspondência podem atribuir metadados;
essa classificação não demonstra que um LLM foi invocado. As tags de controlo não
devem ganhar regras automáticas que aprovem tudo. A configuração oficial das
regras está em [advanced_usage.md](https://github.com/paperless-ngx/paperless-ngx/blob/v3.4.0/docs/advanced_usage.md).

## Receita: manual ou garantia de um equipamento

Exemplo hipotético, sem representar um equipamento real teu:

1. Importa o manual; confere OCR e tipo **Manual**.
2. Dá um título com o equipamento e modelo conhecido. Escolhe o fabricante como
   correspondente, se fizer sentido. Para uma garantia, usa o tipo **Garantia**.
3. Confirma a conta proprietária e quem pode consultar o documento.
4. Se pertence ao domínio técnico da casa, acrescenta `KB/Casa`.
5. Após rever o conteúdo e a política, acrescenta `Indexacao/Aprovada` e retira
   `Rever/Indexacao`. Confirma que não contém informação que justifique restrição.
6. Partilha a leitura pelos grupos da secção seguinte. A indexação automática de
   produção está desligada até confirmação da PIF e recuperação da GPU. Consulta
   o estado da rota/run antes de esperar entidades inteligentes novas.
7. Revê as propostas no portal Knowledge. Uma afirmação no manual é documental;
   confirmar presença física ou uma manutenção é uma operação humana distinta.

## Partilhar documentos aprovados com a Knowledge

As contas técnicas novas não receberam acesso aos documentos pessoais existentes.
Na área de permissões do documento, partilha **apenas visualização** com:

| Documento aprovado | Grupos de visualização |
|---|---|
| Domínio técnico da casa | `PDKP / Indexacao` e `PDKP / Casa` |
| Domínio genérico `personal` | `PDKP / Indexacao` e `PDKP / Conhecimento` |
| Contrato bancário ou outro documento sensível | Manter privado; estas rotas técnicas recusam `Sensivel/Restrito` |

O grupo de indexação permite ao serviço de origem ler o que foi aprovado e ao
perfil `review` verificar fontes. Os outros grupos permitem leitura às identidades
específicas de cada domínio. Os grupos não concedem edição aos serviços técnicos.
Cada agente deve receber um token Knowledge com domínio/escopos próprios; nunca
a password PostgreSQL ou a tua conta de administrador Paperless.

As tags e os grupos cumprem condições diferentes. Só atribuir uma tag não partilha
o documento, não cria entidades e não executa a PIF. A configuração conserva o
workflow de revisão de entradas. Não foram partilhados nem aprovados documentos
existentes automaticamente. Até ativar o reconciler aprovado, as bases novas
continuam vazias mesmo que prepares classificação e permissões.

O arquivo de produção tem conversores Tika/Gotenberg locais e geração de PDF
arquivado configurada em `always` para novas entradas. Isso não recria todos os
arquivos de documentos antigos nem certifica interpretação fiel de tabelas.

## Receita: contrato, empréstimo ou documento pessoal

Importa e classifica no Paperless, aplica `Sensivel/Restrito` e revê **também** o
proprietário e as permissões de objeto. Não basta a tag para ocultar o documento
a outros utilizadores Paperless. Não atribuas a aprovação técnica só porque o
documento fala da casa. A indexação restrita necessita de domínio, leitores,
conta de origem e aprovação próprios. Até essa configuração, mantém-no apenas
no arquivo com acesso controlado.

## Encontrar, descarregar e organizar

- Pesquisa palavras do título ou do texto OCR. Combina filtros de tipo,
  correspondente, data e tags para reduzir resultados.
- Abre o documento e verifica a fonte. Se o OCR tem um erro, não trates esse texto
  como superior ao original; alterações/reprocessamento devem preservar versões.
- Usa as ações de download de original/arquivo quando disponíveis. O original
  preserva o ficheiro importado; o arquivo OCR é um derivado e pode não existir
  para todos os PDFs/perfis. Não alteres ficheiros diretamente nos volumes.
- Podes criar vistas guardadas como **Por rever** (`Rever/Indexacao`),
  **Casa técnica** (`KB/Casa`) e **Garantias** (tipo Garantia). São sugestões de
  organização, não vistas criadas por esta tarefa nem mecanismos de segurança.
- As versões ficam associadas ao documento. Confere qual é a versão atual antes
  de pesquisar ou aprovar; a Knowledge verifica a revisão/fingerprint atual.
  O [contrato de versões e atualizações](PAPERLESS_VERSIONS.md) explica a
  preservação do ID e a verificação de revisões antes da pesquisa.

Um upload exatamente repetido pode ser identificado como duplicado. Um scan
ligeiramente diferente pode ter outro hash e não ser detetado como cópia exata.
Não contornes a proteção de duplicados nem apagues o documento existente para
forçar uma importação. Ao apagar, confirma o efeito na fonte e nos derivados;
a purga de lixo não deve fazer parte da rotina normal sem revisão e backup.

## Problemas frequentes

| Sintoma | O que verificar |
|---|---|
| Login falha no Paperless | Conta/password Paperless, não o token Knowledge; usa o menu do perfil para alterar a tua password |
| Knowledge diz `Authentication required` | Token pessoal da identidade correta e botão **Ligar** |
| Documento aparece no Paperless mas não na Knowledge | Tag de revisão/restrição, aprovação, domínio, conta de origem, permissões do leitor e estado da sincronização |
| Tem aprovação mas continua ausente | `Rever/Indexacao` e vetos continuam a prevalecer; tag não executa nem valida uma pipeline |
| Pesquisa encontra texto errado | Confere OCR no original; plantas/tabelas podem precisar de revisão adicional |
| Resposta IA não funciona em `main` | Esse perfil ainda é legado; o RAG LLM foi validado nos perfis AI QA separados |
| IA local indisponível | A operação dependente falha; não há fallback cloud autorizado |
| Office/ficheiro não processa | Consultar [FORMATS.md](FORMATS.md); conversores Office ainda pendentes de validação |

Para manutenção, backups ou alteração de domínios, consulta [DAILY_USE.md](DAILY_USE.md)
e [OPERATIONS.md](OPERATIONS.md). Não é necessário mexer em SQL para usar o arquivo.

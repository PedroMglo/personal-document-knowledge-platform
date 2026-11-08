# Versões documentais e atualizações de origem

Uma revisão de ficheiro deve conservar o ID do documento Paperless. No servidor
3.4.0 instalado, o endpoint nativo `POST /api/documents/{id}/update_version/`
recebe o novo ficheiro e devolve uma tarefa assíncrona. Requer a permissão global
e a permissão efetiva de alteração sobre o documento raiz. Não é um novo arquivo.

O detalhe devolve `versions`, da mais recente para a mais antiga, incluindo a
raiz. Não escolher a versão pelo maior ID. `metadata/` e o download sem versão
explícita referem-se ao ficheiro efetivo mais recente. O upload inicial nativo
não aceita campos `owner` ou `set_permissions`: a identidade publicadora e o
workflow de classificação precisam de uma política revista, sem credencial admin.

## O que a Knowledge verifica

Além do texto e das permissões atuais, a revisão passa a incluir a lista nativa
de versões e a identidade estável do ficheiro: checksums, tamanhos e MIME obtidos
pelo mesmo cliente autenticado em `metadata/`. Metadata PDF, códigos de barras e
estimativas de idioma não são copiados para esse cálculo.

Se o checksum da versão do detalhe divergir do ficheiro efetivo, a leitura falha
fechada: pode ter ocorrido uma atualização entre os dois pedidos. Um erro de
transporte ou metadata não simula revogação nem ausência do documento. Uma fonte
atualizada deixa de corresponder à projeção anterior até reconciliação concluída.
As referências verificadas passam a indicar também `paperless_version_id`.

Esta mudança de cálculo exige reconciliação autorizada antes de adotar a nova
imagem. Não aplicar a imagem e assumir que índices antigos continuam atuais.
A alteração está em desenvolvimento; não houve atualização da imagem de produção.

## Verificação nativa limitada

O [recibo de 08-11](../validation/paperless-versions-20261108.json) regista um único
ensaio novo no clone QA existente, porta18090. Dois PDFs sintéticos tinham o mesmo
texto visível e metadata diferente. O Paperless manteve o ID raiz, passou de uma
para duas versões, conservou owner/ACL/tags e devolveu o segundo original. A
Knowledge detetou uma revisão diferente com OCR idêntico.

O documento de ensaio foi movido para a reciclagem recuperável; a visibilidade
da conta QA de origem ficou igual. Não houve execução PIF, inferência ou escrita
em produção. O caso não certifica o futuro conector Drive nem uma identidade
publicadora mínima: esses percursos mantêm os seus testes de integração próprios.
O driver `scripts/validate_paperless_versions.py` guarda tarefas e resultados
em `local/development/paperless-version-case/`, fora do Git; uma repetição após
sucesso não volta a importar.

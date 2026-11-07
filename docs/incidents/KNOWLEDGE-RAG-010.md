# KNOWLEDGE-RAG-010 — código documental interpretado como número de série

Estado: correção validada em2026-11-03; sem alteração ao núcleo PIF.

No teste sintético Office, as cinco perguntas por formato receberam fontes
corretas, mas a pergunta negativa sobre o número de série de um equipamento
recebeu um marcador do documento como resposta. O campo não estava documentado.
JSON e citações válidos não impediram este erro semântico.

`src/knowledge/answers.py` agora reconhece perguntas de número de série em
português/inglês e exige um rótulo explícito desse campo no texto efetivamente
recuperado. Sem ele devolve unknown, zero citações e zero chamadas de geração.
O prompt também esclarece que código/título do documento não é automaticamente
modelo ou número de série de um equipamento. A pesquisa continua sujeita às ACL
e embeddings locais com GPU; o guard não finge ter executado geração.

Dez testes específicos passaram. O reteste real pela API passou cinco casos
positivos com GPU/fontes e o negativo unknown/zero citações/zero gerações.
MCP respondeu ao PPTX com GPU/fonte/página. Todos os hashes de valores SQL
permaneceram iguais. Evidência privada no apontador
`local/e2e_real/office-pif-050-qwen8-v111/consumption.latest.private.json`.

Limite: a presença de um rótulo não verifica universalmente a relação entre
todos os valores e entidades. Pode recusar variantes de rótulo desconhecidas;
a revisão semântica e humana continua necessária. Não alegar resolução geral
de alucinações. A imagem corrigida é
`sha256:fe044317d9c4bc314e5d4ca07bfb60dbdc31ea84139244ae06ec67cc38081ce2`;
os recibos de aplicação são as fontes de verdade do deployment.

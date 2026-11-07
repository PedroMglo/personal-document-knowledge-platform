# PROD-PAPERLESS-008 — imagem OCR e cutover com preservação de dados

Estado: resolvido no reteste de2026-11-03. Só objetos novos do plano autorizado
foram alterados no PostgreSQL5432; origem/volumes anteriores preservados.

O primeiro arranque usou o ImageID do container de origem. Esse container tinha
português instalado na sua camada mutável; o ImageID original não o incluía. O
check nativo recusou OCR por. O rollback parou o novo projeto e recuperou origem
e portais, sem apagar bases/volumes.

Foi usada a imagem previamente construída com português incluído. tesseract
--list-langs comprovou por. PAPERLESS_DB_OPTIONS configurou verify-full e
certificados próprios; opções DBSSL individuais eram obsoletas. Como o rollback
atualizara apenas o histórico de tarefas na origem, o reteste conferiu que nenhuma
outra tabela mudara e transferiu esse histórico por COPY/UPSERT nativo no destino.
Sequência verificada. Nenhum SQL foi produzido por IA, nenhum DELETE/DROP usado.

Reteste PASS: todos os valores das tabelas antes do arranque iguais; API da mesma
identidade com17documentos, três originais SHA-256/OCR e passwords/tokens iguais.
O SQL contém35registos de documentos,28ativos; contagem API respeita a identidade
e o lixo não faz parte da listagem normal. Não se alteraram ACL para fazer bater
contagens. As contas técnicas novas não receberam acesso aos originais privados.

Outro defeito do verificador MCP foi corrigido: liveness verifica401 na fronteira
de autenticação; readiness foi comprovada com clientes autenticados/nove ferramentas.
O primeiro teste desse healthcheck acionou rollback real dos dois serviços QA.

Evidências privadas em local/production. Código e procedimentos preparados sem
commits, conforme instrução do proprietário.

# Guardar as chaves de recuperação

O backup cifrado e a chave são necessários para recuperar. O pacote de fontes
não contém credenciais nem chaves. Guardar as chaves como anexos no cofre
KeePassXC escolhido pelo proprietário, com cópia noutro dispositivo.

## Estado confirmado pelo proprietário

Em4 de novembro de2026, o proprietário confirmou que guardou **apenas a chave de
produção**, em resposta ao pedido de custódia no KeePassXC com cópia noutro
dispositivo. É uma confirmação do proprietário; o assistente não abriu o cofre,
leu o anexo ou verificou a sincronização entre dispositivos.

Esta é a chave necessária aos backups diários e aos complementos atuais. A chave
QA é diferente e recupera apenas os testes antigos. A sua custódia independente
continua sem confirmação e não bloqueia o uso da instalação de produção.

## Entradas e ficheiros

| Entrada no KeePassXC | Ficheiro a anexar | Arquivos correspondentes |
|---|---|---|
| PDKP — backups de produção | `local/production/backup-key.private` | Backups diários em `local/production/daily-backups/encrypted/`, complementos de configuração e checkpoints de produção anteriores |
| PDKP — checkpoint de testes v4 | `local/e2e_real/restore_drill_v4/key.private` | Checkpoint QA `pdkp-20261102T175711660390Z.enc` |

Os caminhos são relativos à pasta deste projeto. São chaves diferentes. O
checkpoint QA contém os testes desse momento; não é um backup da instalação
atual nem inclui retroativamente execuções Office/deferred posteriores.

1. Desbloquear o cofre na aplicação e criar uma entrada com `Ctrl+N`.
2. Na área Anexos, usar Adicionar e selecionar o ficheiro indicado.
3. Guardar a entrada e o cofre com `Ctrl+S`.
4. Confirmar que a entrada e o anexo estão disponíveis no outro dispositivo.

Não é necessário copiar o conteúdo para o campo Password. O anexo fica
protegido pelo cofre. As passwords, PIN e chaves não devem ser enviados para o
chat, relatórios ou Git. A orientação de anexos e atalhos segue o
[guia oficial KeePassXC](https://keepassxc.org/docs/KeePassXC_UserGuide).

## Recuperação

Exportar o anexo correto para uma pasta privada (0700), mantendo o ficheiro
com permissões0600 no dispositivo de recuperação. Usar esse ficheiro em
`scripts/backup.py unpack --key ...`, conforme
[BACKUP_RESTORE.md](BACKUP_RESTORE.md). A autenticação AES-GCM e o manifesto são
verificados antes de restaurar dados. Repor apenas em bases/volumes novos.

O cluster PostgreSQL/mTLS do anfitrião tem o seu próprio procedimento de
recuperação. A chave privada da CA não pertence ao backup desta plataforma.
Restabelecer a infraestrutura confiada ou reemitir certificados cliente pelo
procedimento do proprietário; não reduzir autenticação para contornar uma falha.

A confirmação do proprietário sobre a cópia independente é registada separada
dos testes automáticos de desencriptação/restauro. Não declarar sincronização
entre dispositivos apenas porque a entrada foi guardada neste computador.

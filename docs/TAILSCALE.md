# Acesso privado pela tailnet

Aplicado em 2026-11-03, mediante autorização explícita do proprietário:

| Serviço | URL HTTPS na tailnet | Destino local |
|---|---|---|
| Paperless | https://fedora.tailbdd92e.ts.net:8444/ | 127.0.0.1:18080 |
| Knowledge API e portal | https://fedora.tailbdd92e.ts.net:8445/ | 127.0.0.1:18081 |
| MCP | https://fedora.tailbdd92e.ts.net:8446/mcp | 127.0.0.1:18082 |

O proprietário executou os três comandos Serve no terminal. A plataforma
conferiu a configuração real do daemon, aplicou URLs/CSRF/hosts/origens exatas e
recriou os três containers para atualizar os ficheiros de configuração montados.
Uma substituição atómica do ficheiro pode deixar o container ligado ao inode
anterior; por isso, esta operação usa `--force-recreate`.

TLS normal, login obrigatório, Bearer REST/MCP, nove ferramentas MCP e recusa
entre domínios passaram no anfitrião. O proprietário confirmou que abriu e
iniciou sessão no Paperless **noutro dispositivo autorizado da tailnet**.
API/MCP não foram ensaiados nesse segundo dispositivo. A negação na aplicação
foi testada; a negação por ACL da tailnet num dispositivo não autorizado não foi
ensaiada. Estes resultados têm alcances diferentes.

Não foi usado Funnel. Os listeners e serviços alheios foram preservados. Não se
alteraram Proton VPN, firewall, ACL globais, operator Tailscale ou autenticação
do anfitrião. PostgreSQL, Valkey e workers não foram publicados.

## Utilização diária

Liga o dispositivo à tua tailnet e abre o Paperless pelo URL acima. Usa a conta
e password que escolheste. O portal Knowledge pede o token da tua identidade;
a pertença à tailnet não substitui autenticação. Os perfis locais `main`,
`personal` e `review` já apontam aos URLs HTTPS. Nunca introduzir uma password
PostgreSQL no portal. Ver [PAPERLESS_GUIDE.md](PAPERLESS_GUIDE.md) e
[DAILY_USE.md](DAILY_USE.md).

## Aplicação e recuperação

O plano e o snapshot privado estão em
`local/production/private-access-candidate-20261103/`; o resultado está em
`application/journal.private.json`. O procedimento do anfitrião foi registado em
`/home/pmglo/sysworkspace/docs/reviews/2026-11-03-pdkp-tailnet-https.md`.
Os commits permanecem suspensos por ordem do proprietário; hooks e assinatura
não foram desativados.

`scripts/apply_private_access.py` verifica colisões, preservação de configuração
alheia e autenticação. `--adopt-approved-listeners` só aceita os três listeners
exatos que o proprietário aplicou. Não concede permissões adicionais no daemon.

Para rollback, conferir os targets e retirar **apenas** estes listeners:

```sh
sudo tailscale serve --https=8444 off
sudo tailscale serve --https=8445 off
sudo tailscale serve --https=8446 off
```

Repor os três ficheiros anteriores do projeto pelo journal e recriar os
containers afetados. Nunca executar um reset global de Serve ou repor um
snapshot sem verificar alterações concorrentes. Se a autenticação nativa
falhar, não modificar PAM nem contornar a política; o proprietário pode aplicar
os listeners no seu terminal, como aconteceu nesta instalação.

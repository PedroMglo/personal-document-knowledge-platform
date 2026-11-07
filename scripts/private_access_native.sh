#!/usr/bin/env bash
# Native terminal only. Password/PIN input stays in the user's local terminal.
# Scope: the three Serve listeners explicitly approved by the owner.
set -euo pipefail
umask 077

script_directory="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_directory="$(cd -- "$script_directory/.." && pwd)"
result_file="$project_directory/local/production/private-access-candidate-20261103/native-listeners.private.json"

write_result() {
    printf '{"status":"%s","scope":"three-approved-serve-listeners"}\n' "$1" > "$result_file"
}

trap 'write_result INTERRUPTED_OR_FAILED' EXIT
printf '\nPDKP: HTTPS privado autorizado\n'
printf 'A autenticação sudo ocorre apenas neste terminal. Toca na YubiKey quando pedir.\n'
printf 'Serão configurados apenas Paperless:8444, API:8445 e MCP:8446. Sem Funnel.\n\n'

/usr/bin/sudo -- /usr/bin/tailscale serve --bg --https=8444 http://127.0.0.1:18080
/usr/bin/sudo -- /usr/bin/tailscale serve --bg --https=8445 http://127.0.0.1:18081
/usr/bin/sudo -- /usr/bin/tailscale serve --bg --https=8446 http://127.0.0.1:18082

write_result COMPLETED
trap - EXIT
printf '\nOs três comandos terminaram. O agente vai verificar HTTPS, login e MCP.\n'
printf 'Podes fechar esta janela.\n'

"""Stage only the reviewed host integration in sysworkspace; never apply all HOME."""

import hashlib
import json
import os
from pathlib import Path

from scripts.daily_production_backup import BACKUPS, durable_json
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY

SYS = Path("/home/pmglo/sysworkspace")
UNITS = ["pdkp-backup.service", "pdkp-backup.timer", "pdkp-recovery.service", "pdkp-backup-alert.service"]


def main():
    os.umask(0o077)
    assert json.loads((DIRECTORY / "maintenance-operation.private.json").read_text())["recovery_complete"]
    pointer = json.loads((BACKUPS / "latest.private.json").read_text())
    receipt = json.loads((Path(pointer["directory"]) / "maintenance.private.json").read_text())
    assert receipt["status"] == "PASS" and receipt["offsite_verified"]
    manifest_path = SYS / "manifests/files.json"
    original = manifest_path.read_bytes()
    manifest = json.loads(original)
    sources = {}
    for name in UNITS:
        target = ".config/systemd/user/" + name
        source = "domains/services/home/" + target
        entry = {"target": target, "source": source, "mode": "0o644", "capture": True, "domain": "services"}
        assert not any(row["target"] == target for row in manifest["files"]), "Review an existing host integration"
        actual = Path.home() / target
        assert not actual.exists() and not actual.is_symlink(), "Preserve existing host units"
        path = SYS / source
        assert not path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((ROOT / "deploy/systemd" / name).read_bytes())
        path.chmod(0o644)
        manifest["files"].append(entry)
        sources[source] = hashlib.sha256(path.read_bytes()).hexdigest()
    # Preserve a private exact backup before editing the shared manifest.
    previous = DIRECTORY / "sysworkspace-files-before-backup-units.private.json"
    assert not previous.exists()
    previous.write_bytes(original)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    review = SYS / "docs/reviews/2026-11-04-pdkp-backups.md"
    assert not review.exists()
    review.write_text("""# Personal Knowledge: agenda e recuperação de backups

Autorização: o proprietário declarou «autorizo tudo ate à produção!», incluindo
a integração necessária do anfitrião. Commits/push dos projetos continuam
suspensos; este registo é só da integração global, com hooks/assinatura ativos.

## Âmbito

Quatro units de utilizador, fontes em domains/services/home/.config/systemd/user
e entradas exatas em manifests/files.json. Não instalar pacotes, capturar venv,
modelos, Compose, bases, chaves/tokens ou configurações privadas dos projetos.
Não alterar rede, Proton, firewall, drivers ou units PIF. O timer executa apenas
o coordenador Knowledge; quiesce/checkpoint/resume PIF ficam na CLI oficial PIF.

Agenda03:15, atraso aleatório até5min, Persistent=true. Recuperação por journal
antes do backup; alerta local/journald em falha e verificação diária de credenciais
com aviso antes de24h. O comando de backup foi executado e verificado manualmente;
não repetir a captura para testar o timer. A primeira marca temporal do timer
é a captura real já concluída, nunca uma execução fictícia.

## Aplicação delimitada

Usar scripts/manage.py plan/apply com --target repetido apenas para as quatro
units pdkp declaradas nesta revisão. O gestor HOME preserva backup/rollback.
Depois: systemd-analyze --user verify, systemctl --user daemon-reload e enable
--now pdkp-recovery.service pdkp-backup.timer. Conferir estados e próximo disparo.
Os serviços/documentos continuam geridos pelo respetivo projeto.

## Recuperação

Primeiro confirmar que o backup não está em execução. Desativar só
pdkp-backup.timer e pdkp-recovery.service. Recuperar uma manutenção interrompida
por scripts.run_daily_backup --recover antes de remover as units; o journal
impede reativar imagens alteradas. Restaurar somente a transação HOME destas
quatro units pelo gestor. Não regressar ao worker PIF0.4/0.5, apagar volumes ou
executar controlos restaurados. Segredos e journals permanecem fora do Git.

## Resultado da aplicação

Preparado; a aplicação, verificação e commit serão acrescentados nesta revisão.
""")
    durable_json(DIRECTORY / "systemd-preparation.private.json", {"status": "STAGED_SYSWORKSPACE_NOT_APPLIED",
                 "targets": [".config/systemd/user/" + name for name in UNITS], "source_hashes": sources,
                 "review": str(review.relative_to(SYS)), "backup_sha256": receipt["archive_sha256"]})
    print(json.dumps({"status": "STAGED_SYSWORKSPACE_NOT_APPLIED", "units": len(UNITS), "secrets_included": False}))


if __name__ == "__main__":
    main()

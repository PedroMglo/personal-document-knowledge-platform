"""Issue only the nine approved client identities from the EXISTING trusted CA.

Preserves CA files, existing certificates and server configuration. Private keys
stay in this project's local directory and are never printed or copied to apps
other than the identity's own service. No new authority is created.
"""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from scripts.e2e_pif_prepare import save
from scripts.production_databases import DIRECTORY, ROLES, STATE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authority", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    authority = args.authority.absolute()
    for path in [authority, *authority.parents, authority / "ca.crt", authority / "ca.key"]:
        if path.is_symlink():
            raise ValueError("Symlink refused for certificate authority")
    state = json.loads(STATE.read_text())
    assert set(state["roles"]) == set(ROLES)
    certificate = authority / "ca.crt"
    ca = x509.load_pem_x509_certificate(certificate.read_bytes())
    days = min(300, (ca.not_valid_after_utc - datetime.now(timezone.utc)).days - 1)
    if days < 7:
        raise ValueError("Existing CA must remain valid; no authority renewal is authorized")
    paths = json.loads((DIRECTORY / "postgres-tls-paths.private.json").read_text())
    trust = subprocess.run(["docker", "exec", "pmglo-postgresql", "cat", paths["ca"]],
                           capture_output=True, check=True).stdout
    assert ca.fingerprint(hashes.SHA256()) in {
        c.fingerprint(hashes.SHA256()) for c in x509.load_pem_x509_certificates(trust)
    }, "Authority does not match the existing server's trusted roots"
    original_ca = hashlib.sha256(certificate.read_bytes()).hexdigest()
    key_metadata = (authority / "ca.key").stat()

    def run(*command):
        result = subprocess.run(command, capture_output=True, timeout=30)
        if result.returncode:
            save(DIRECTORY / "tls-error.private.json", {
                "stderr": result.stderr.decode(errors="replace"), "operation": command[1],
            })
            raise RuntimeError("Certificate operation failed; diagnostics are private")
        return result.stdout

    for role in ROLES:
        target = DIRECTORY / "tls" / role
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        for path in [target, *target.parents]:
            if path.is_symlink():
                raise ValueError("Symlink refused for client identity")
        key, leaf = target / "tls.key", target / "tls.crt"
        if key.is_symlink() or leaf.is_symlink():
            raise ValueError("Symlink refused for client identity")
        if leaf.exists() and not key.exists():
            raise ValueError("Preserve certificate with missing key for manual recovery")
        if not key.exists():
            run("openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                "-out", str(key))
            key.chmod(0o600)
        if not leaf.exists():
            ext = target / "client.ext"
            ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=clientAuth\n")
            run("openssl", "req", "-new", "-key", str(key), "-subj", "/CN=" + role,
                "-out", str(target / "client.csr"))
            temporary = target / "tls.pending.crt"
            run("openssl", "x509", "-req", "-in", str(target / "client.csr"),
                "-CA", str(certificate), "-CAkey", str(authority / "ca.key"),
                "-set_serial", "0x" + secrets.token_hex(16), "-days", str(days), "-sha256",
                "-extfile", str(ext), "-out", str(temporary))
            temporary.replace(leaf)
        if not (target / "ca.crt").exists():
            shutil.copyfile(certificate, target / "ca.crt")
        run("openssl", "verify", "-CAfile", str(certificate), "-purpose", "sslclient", str(leaf))
        run("openssl", "x509", "-checkend", "86400", "-noout", "-in", str(leaf))
        parsed = x509.load_pem_x509_certificate(leaf.read_bytes())
        assert parsed.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)[0].value == role
        private = serialization.load_pem_private_key(key.read_bytes(), password=None)
        assert private.public_key().public_numbers() == parsed.public_key().public_numbers()
        for path in target.iterdir():
            path.chmod(0o600)
    assert hashlib.sha256(certificate.read_bytes()).hexdigest() == original_ca
    assert (authority / "ca.key").stat().st_mtime_ns == key_metadata.st_mtime_ns
    report = {"status": "PASS", "client_identities": len(ROLES), "validity_days": days,
              "existing_trusted_authority": True, "authority_unchanged": True,
              "server_configuration_changed": False}
    save(DIRECTORY / "tls-verification.private.json", report)
    print(json.dumps(report))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None

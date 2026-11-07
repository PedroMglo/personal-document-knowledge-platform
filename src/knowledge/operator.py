"""Daily-use REST/MCP client. No database access, ingestion or service lifecycle.

Profiles contain reviewed private endpoints and credential references. Tokens
are loaded locally and never embedded in URLs. Only the explicit portal-token
command reveals one, and it requires an interactive local terminal.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "local/operator/profiles.json"


class OperatorError(ValueError):
    pass


def private_url(value):
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ValueError("URL inválido no perfil") from None
    local = parsed.hostname in {"127.0.0.1", "::1"}
    tailnet = bool(re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net", parsed.hostname or ""))
    if (
        parsed.scheme not in {"http", "https"}
        or not (local or (tailnet and parsed.scheme == "https"))
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise ValueError("Usar loopback numérico ou HTTPS privado *.ts.net, sem credenciais no URL")
    return value.rstrip("/")


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str = Field(max_length=400)
    purpose: str = Field(pattern=r"^(daily|review|validation)$")
    api_base: str
    paperless_url: str
    mcp_url: str | None = None
    default_domain: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,48}$")
    token_file: str | None = None
    token_key: str | None = None
    token_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]+$")

    @model_validator(mode="after")
    def reviewed_transport_and_secret(self):
        self.api_base = private_url(self.api_base)
        self.paperless_url = private_url(self.paperless_url)
        if self.mcp_url:
            self.mcp_url = private_url(self.mcp_url)
        if bool(self.token_env) == bool(self.token_file) or bool(self.token_file) != bool(self.token_key):
            raise ValueError("Escolher token_env OU token_file com token_key")
        return self


class Profiles(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(default=1, ge=1, le=1)
    default_profile: str
    profiles: dict[str, Profile]

    @model_validator(mode="after")
    def known_default(self):
        if self.default_profile not in self.profiles or any(
            not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name) for name in self.profiles
        ):
            raise ValueError("Nomes de perfis válidos e perfil predefinido existente são obrigatórios")
        return self


def private_json(path):
    if path.is_symlink() or not path.is_file():
        raise OperatorError("Ficheiro privado ausente ou symlink; rever a configuração local")
    info = path.stat()
    if info.st_mode & 0o077 or info.st_uid != os.getuid():
        raise OperatorError("Ficheiros de perfis/credenciais exigem proprietário atual e modo 0600")
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise OperatorError("Ficheiro privado deve conter um objeto JSON")
    return value


def token_for(profile):
    if profile.token_env:
        token = os.environ.get(profile.token_env)
    else:
        path = Path(profile.token_file)
        if not path.is_absolute():
            path = ROOT / path
        token = private_json(path).get(profile.token_key)
    if not isinstance(token, str) or not 24 <= len(token) <= 512 or any(c.isspace() for c in token):
        raise OperatorError("Credencial ausente ou inválida; rever a referência do perfil")
    return token


def initialize_current(path):
    if path.exists() or path.is_symlink():
        raise OperatorError("Configuração já existe; editar os perfis existentes sem os substituir")
    production = (ROOT / "local/production/credentials.private.json").exists()
    token_path = ROOT / ("local/production/credentials.private.json" if production else "local/credentials.lab.json")
    if not token_path.exists():
        raise OperatorError(
            "Instalação atual não encontrada; copiar config/operator.example.json para configuração privada"
        )
    profiles = {}
    entries = [
        ("main", "home", "home", "daily", "Consulta da casa na base de produção; indexação requer aprovação e PIF operacional"),
        ("personal", "personal", "personal", "daily", "Conhecimento de qualquer tema no domínio genérico de produção"),
        ("review", "owner", "home", "review", "Revisão e administração dos domínios de produção autorizados"),
    ] if production else [
        (
            "main",
            "home-reader",
            "home",
            "daily",
            "Consulta da casa no ambiente principal existente; perfil legado",
        ),
        ("review", "reviewer", "home", "review", "Revisão e administração autorizadas no ambiente principal"),
        ("sample", "sample-reader", "sample", "validation", "Exemplos sintéticos do ambiente principal"),
    ]
    for name, token_key, domain, purpose, description in entries:
        profiles[name] = Profile(
            description=description,
            purpose=purpose,
            api_base="http://127.0.0.1:18081",
            paperless_url="http://127.0.0.1:18080",
            mcp_url="http://127.0.0.1:18082/mcp",
            default_domain=domain,
            token_file=str(token_path.relative_to(ROOT)),
            token_key=token_key,
        )
    for name, directory, ports, description in [
        (
            "ai-private",
            "source050-real",
            (18222, 18223),
            "Validação IA restrita de um documento real; ambiente QA",
        ),
        (
            "ai-generic",
            "source050",
            (18220, 18221),
            "Validação IA genérica com documentos sintéticos; ambiente QA",
        ),
    ]:
        folder = ROOT / "local/e2e_real" / directory
        if (
            not (folder / "state.private.json").exists()
            or not (folder / "app-runtime/credentials.private.json").exists()
        ):
            continue
        state = private_json(folder / "state.private.json")
        profiles[name] = Profile(
            description=description,
            purpose="validation",
            api_base=f"http://127.0.0.1:{ports[0]}",
            paperless_url="http://127.0.0.1:18080",
            mcp_url=f"http://127.0.0.1:{ports[1]}/mcp",
            default_domain=state["domain"]["id"],
            token_file=f"local/e2e_real/{directory}/app-runtime/credentials.private.json",
            token_key="model-reader",
        )
    result = Profiles(default_profile="main", profiles=profiles)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump(result.model_dump(), stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    path.chmod(0o600)
    return {
        "created": str(path),
        "profiles": list(result.profiles),
        "credentials_rotated": False,
        "services_changed": False,
    }


def request(profile, method, path, body=None):
    if not path.startswith("/v1/") or ".." in path:
        raise OperatorError("Rota REST não autorizada pelo cliente")
    try:
        timeout = 330 if path.endswith("/answer") else 45
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=timeout) as client:
            response = client.request(
                method,
                profile.api_base + path,
                json=body,
                headers={"Authorization": "Bearer " + token_for(profile)},
            )
        if response.status_code != 200:
            hint = {
                401: "credencial inválida/expirada",
                403: "domínio/escopo/fonte não autorizado",
                404: "rota ou objeto indisponível",
                503: "dependência indisponível; operação recusada",
            }.get(response.status_code, "pedido recusado")
            raise OperatorError(f"HTTP {response.status_code}: {hint}")
        return response.json()
    except httpx.HTTPError:
        raise OperatorError("Serviço privado indisponível; confirmar perfil e estado dos serviços") from None
    except json.JSONDecodeError:
        raise OperatorError("O serviço não devolveu JSON válido") from None


def selected(args):
    path = Path(args.profiles).expanduser().absolute()
    configuration = Profiles.model_validate(private_json(path))
    name = args.profile or os.environ.get("PDKP_PROFILE") or configuration.default_profile
    if name not in configuration.profiles:
        raise OperatorError("Perfil inexistente; consultar o comando profiles")
    return path, configuration, name, configuration.profiles[name]


def portal_token(profile):
    """Explicit local-terminal reveal; never emit a credential into automation."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise OperatorError("Executar portal-token no teu terminal interativo; não redirecionar para logs ou chat")
    print(token_for(profile))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Consultar a plataforma documental sem passwords PostgreSQL")
    parser.add_argument("--profiles", default=os.environ.get("PDKP_OPERATOR_CONFIG", str(DEFAULT_CONFIG)))
    parser.add_argument("--profile", help="Perfil explícito; alternativa: PDKP_PROFILE")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Criar referências para a instalação atual, sem alterar serviços")
    for name in ["profiles", "links", "status", "domains", "mcp-config", "mcp-stdio", "portal-token"]:
        commands.add_parser(name)
    for name in ["search", "ask", "facts", "documented", "source"]:
        command = commands.add_parser(name)
        command.add_argument("--domain", help="Domínio autorizado; por defeito o do perfil")
        if name in {"search", "ask"}:
            command.add_argument("text")
        if name == "search":
            command.add_argument("--mode", choices=["lexical", "semantic", "hybrid"], default="hybrid")
            command.add_argument("--limit", type=int, choices=range(1, 101), default=10)
        if name == "facts":
            command.add_argument(
                "--state", choices=["confirmed", "proposed", "conflict", "any"], default="confirmed"
            )
        if name == "source":
            command.add_argument("document_id", type=int)
    args = parser.parse_args()
    if args.command == "init":
        result = initialize_current(Path(args.profiles).expanduser().absolute())
    else:
        path, configuration, name, profile = selected(args)
        if args.command == "portal-token":
            portal_token(profile)
            return
        if args.command == "profiles":
            result = {
                "default_profile": configuration.default_profile,
                "profiles": [
                    {
                        "name": key,
                        "purpose": value.purpose,
                        "description": value.description,
                        "default_domain": value.default_domain,
                    }
                    for key, value in configuration.profiles.items()
                ],
            }
        elif args.command == "links":
            result = {
                "profile": name,
                "purpose": profile.purpose,
                "paperless": profile.paperless_url,
                "knowledge": profile.api_base,
                "mcp": profile.mcp_url,
                "password_and_token_are_different": True,
            }
        elif args.command == "mcp-config":
            result = {
                "mcpServers": {
                    "knowledge-" + name: {
                        "command": str(ROOT / ".venv/bin/python"),
                        "args": [
                            "-m",
                            "knowledge.operator",
                            "--profiles",
                            str(path),
                            "--profile",
                            name,
                            "mcp-stdio",
                        ],
                    }
                }
            }
        elif args.command == "mcp-stdio":
            environment = {key: os.environ[key] for key in ["PATH", "LANG", "LC_ALL"] if key in os.environ}
            environment.update(
                PYTHONPATH=str(ROOT / "src"),
                KNOWLEDGE_API_BASE=profile.api_base,
                KNOWLEDGE_API_TOKEN=token_for(profile),
            )
            os.execve(sys.executable, [sys.executable, "-m", "knowledge.mcp_server"], environment)
        elif args.command in {"status", "domains"}:
            domains = request(profile, "GET", "/v1/domains")
            result = (
                domains
                if args.command == "domains"
                else {
                    "profile": name,
                    "purpose": profile.purpose,
                    "api_authenticated": True,
                    "authorized_domain_count": len(domains),
                    "default_domain": profile.default_domain,
                    "inference_executed": False,
                    "production_readiness_certified": False,
                }
            )
        else:
            domain = args.domain or profile.default_domain
            if not domain or not re.fullmatch(r"[a-z][a-z0-9_]{0,48}", domain):
                raise OperatorError("Escolher um domínio válido com --domain")
            base = f"/v1/domains/{domain}"
            if args.command == "search":
                result = request(
                    profile,
                    "POST",
                    base + "/search",
                    {"query": args.text, "mode": args.mode, "limit": args.limit},
                )
            elif args.command == "ask":
                result = request(profile, "POST", base + "/answer", {"question": args.text})
            elif args.command == "facts":
                result = request(profile, "GET", base + "/facts?state=" + args.state)
            elif args.command == "documented":
                result = request(profile, "GET", base + "/documented-entities?limit=100")
            else:
                if args.document_id < 1:
                    raise OperatorError("ID documental tem de ser positivo")
                result = request(profile, "GET", base + f"/sources/{args.document_id}")
    print(json.dumps(result, ensure_ascii=False, indent=2))


def entrypoint():
    try:
        main()
    except OperatorError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, ValueError):
        # No raw exception/HTTP body/config validation dump can reveal a token.
        print(
            "Não foi possível concluir. Rever perfil privado (0600), token, domínio e serviço. Consulte docs/DAILY_USE.md.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(entrypoint())

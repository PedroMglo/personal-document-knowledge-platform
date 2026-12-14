"""Read public release bindings without resolving secrets at parse time."""

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from airflow.sdk.exceptions import AirflowFailException, AirflowSkipException
from resource_gate import project_for

PROJECT = "pdkp"
ENVIRONMENTS = {"conformance", "development", "production"}
IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,62}")
TLS_OPTIONS = {"sslmode", "sslrootcert", "sslcert", "sslkey", "connect_timeout"}
CONNECTION_FIELDS = ("conn_type", "host", "port", "schema", "login")


class Deployment:
    def __init__(self, root):
        self.root = root
        if root.resolve() != Path(__file__).resolve().parents[1]:
            raise AirflowFailException("PDKP deployment bindings must load from the DAG bundle")
        manifest = yaml.safe_load((root / "project.yml").read_text())
        try:
            self.project = project_for(PROJECT + ".documents.drive_archive")
        except FileNotFoundError:
            self.project = None  # Standalone parsing can describe the declared bundle.
        self.environment = self.project["environment"] if self.project is not None else manifest["environment"] or "conformance"
        self.runtime_id = manifest["resources"]["runtime"]
        if (self.environment not in ENVIRONMENTS or manifest["environment"] not in (None, self.environment)
                or self.project is not None and self.project["runtime_id"] != self.runtime_id):
            raise AirflowFailException("PDKP bundle differs from its administrative environment or runtime binding")
        self.resources = {}
        if self.project is not None:
            for envelope in self.project["resource_envelopes"]:
                if envelope["project_id"] != PROJECT or envelope.get("environment", "conformance") != self.environment:
                    raise AirflowFailException("PDKP resource belongs to another deployment environment")
                key = envelope["kind"], envelope["id"]
                if key in self.resources:
                    raise AirflowFailException("PDKP release declares an ambiguous resource")
                self.resources[key] = envelope

    def resource(self, kind, identifier):
        if self.project is not None:
            entry = self.resources.get((kind, identifier))
            if entry is None:
                raise AirflowFailException("PDKP resource is missing from the manager release")
            return entry.get("bindings", {}).get(kind, entry["request"][kind])
        folder = {"connection": "connections", "access": "access"}[kind]
        return yaml.safe_load((self.root / "contracts" / folder / f"{identifier}.yml").read_text())[kind]

    def runtime(self, get_variable, activation_name, enabled_flag):
        activation = get_variable(activation_name, default=None, deserialize_json=True)
        if activation is not None and not isinstance(activation, dict):
            raise AirflowFailException("PDKP activation settings must be an object")
        if activation is None or activation.get(enabled_flag) is not True:
            raise AirflowSkipException("PDKP activation is pending")
        platform = os.environ.get("AIRFLOW_MANAGEMENT_ENVIRONMENT")
        expected = "prd" if self.environment == "production" else "dev"
        if (self.project is None or platform not in (None, expected)
                or self.environment == "production" and platform != expected):
            raise AirflowFailException("PDKP activation requires the registered worker environment")
        approved = get_variable("pdkp_runtime", default=None, deserialize_json=True)
        if (not isinstance(approved, dict) or approved.get("environment") != self.environment
                or approved.get("runtime_id") != self.runtime_id or activation.get("environment") != self.environment):
            raise AirflowFailException("PDKP runtime and activation belong to different releases or environments")
        return approved, activation

    def postgres_target(self, identifier):
        value = self.resource("connection", identifier)
        host, port, name, user = (value.get(field) for field in CONNECTION_FIELDS[1:])
        if (value.get("conn_type") != "postgres" or not host or type(port) is not int or not isinstance(name, str)
                or not IDENTIFIER.fullmatch(name) or not user):
            raise AirflowFailException("PDKP PostgreSQL binding is incomplete")
        return host, port, name

    def postgres(self, identifier, get_connection):
        expected = self.resource("connection", identifier)
        connection = get_connection(identifier)
        tls = connection.extra_dejson
        if (not isinstance(tls, dict) or set(tls) - TLS_OPTIONS or tls.get("sslmode") != "verify-full"
                or tls != expected.get("extra")
                or any(getattr(connection, field, None) != expected[field] for field in CONNECTION_FIELDS)):
            raise AirflowFailException("PDKP PostgreSQL Connection does not match the reviewed target and identity")
        return {"host": connection.host, "port": connection.port, "database": connection.schema,
                "username": connection.login, "password": connection.password, "query": tls}

    def path(self, identifier):
        return Path(self.resource("access", identifier)["mount_path"])

    def https_proxy(self, identifier, destination):
        entry = self.resources.get(("access", identifier), {})
        target = entry.get("request", {}).get("access", {})
        proxy = entry.get("bindings", {}).get("https_proxy", {})
        host, port = proxy.get("host"), proxy.get("port")
        if (target.get("type") != "network" or target.get("protocol") != "tcp"
                or (target.get("host"), target.get("port")) != (destination, 443)
                or not isinstance(host, str) or not re.fullmatch(r"[a-z][a-z0-9-]{1,62}", host)
                or type(port) is not int or not 1024 <= port <= 65535):
            raise AirflowFailException("PDKP Google access requires a reviewed HTTPS proxy binding")
        return f"http://{host}:{port}"

    def private_json(self, path):
        try:
            value = json.loads(path.read_text())
        except (OSError, ValueError):
            raise AirflowFailException("PDKP private settings are unavailable") from None
        if not isinstance(value, dict) or value.get("environment") != self.environment:
            raise AirflowFailException("PDKP private settings belong to another environment")
        return value

    def paperless_target(self):
        value = self.resource("access", "pdkp_paperless_api")
        if value.get("type") != "network" or value.get("protocol") != "tcp":
            raise AirflowFailException("PDKP Paperless endpoint requires a reviewed network binding")
        return value["host"], value["port"]

    def paperless_namespace(self):
        host, port = self.paperless_target()
        return f"paperless://{host}:{port}/{self.environment}"

    def verify_paperless(self, reader):
        try:
            endpoint = urlsplit(reader["base"])
            port = endpoint.port or {"http": 80, "https": 443}.get(endpoint.scheme)
        except (AttributeError, KeyError, TypeError, ValueError):
            raise AirflowFailException("Invalid PDKP Paperless endpoint") from None
        if (endpoint.scheme not in {"http", "https"} or (endpoint.hostname, port) != self.paperless_target()
                or endpoint.username is not None or endpoint.path.rstrip("/") or endpoint.query or endpoint.fragment):
            raise AirflowFailException("PDKP Paperless endpoint does not match the reviewed target")
        return reader


def postgres_namespace(target):
    host, port, database = target
    if ":" in host:
        host = f"[{host}]"
    return f"postgres://{host}:{port}/{database}"

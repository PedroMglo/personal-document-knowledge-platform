"""Apply only the owner's three approved Tailscale Serve HTTPS listeners.

Preserves unrelated Serve/Funnel configuration. No Funnel, VPN, firewall,
authentication-policy or database changes. Host procedure is recorded in
sysworkspace; commits remain suspended. Configuration and rollback stay private.
"""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY

PORTS = {8444: 18080, 8445: 18081, 8446: 18082}
FILES = ["paperless.compose.private.env", "api.runtime.json", "mcp.runtime.json"]
PROCEDURE = Path("/home/pmglo/sysworkspace/docs/reviews/2026-11-03-pdkp-tailnet-https.md")


def preservation(before, after, hostname):
    ports = set(map(str, PORTS))
    web = {hostname + ":" + port for port in ports}
    for key, excluded in [("TCP", ports), ("Web", web), ("AllowFunnel", web)]:
        kept = {k: v for k, v in after.get(key, {}).items() if k not in excluded}
        assert kept == before.get(key, {}), "Unrelated private access configuration changed"
    assert all(not after.get("AllowFunnel", {}).get(key, False) for key in web)
    excluded = {"TCP", "Web", "AllowFunnel"}
    assert {k:v for k,v in before.items() if k not in excluded} == {k:v for k,v in after.items() if k not in excluded}


async def mcp_check(url, token):
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + token, "Origin": url},
                                 trust_env=False, follow_redirects=False, timeout=45) as transport:
        async with streamable_http_client(url + "/mcp", http_client=transport) as streams:
            async with ClientSession(streams[0], streams[1]) as client:
                await client.initialize()
                tools = (await client.list_tools()).tools
                assert len(tools) == 9
                result = await client.call_tool("list_knowledge_domains", {})
                assert not result.isError
                denied = await client.call_tool("search_domain_knowledge", {
                    "domain": "personal", "query": "manual", "mode": "lexical",
                })
                assert denied.isError
    return {"tools": len(tools), "authenticated": True, "cross_domain_denied": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--privilege", choices=["direct", "pkexec"], default="direct")
    parser.add_argument("--adopt-approved-listeners", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    plan = json.loads(args.plan.read_text())
    assert plan["status"] == "PREPARED_NOT_APPLIED" and plan["ports"] == list(PORTS)
    source = args.plan.parent
    for name, digest in plan["files"].items():
        assert hashlib.sha256((source / name).read_bytes()).hexdigest() == digest
    urls = plan["urls"]
    hostname = urlsplit(urls["paperless"]).hostname
    assert hostname and hostname.endswith(".ts.net")
    for name, port in [("paperless",8444),("api",8445),("mcp",8446)]:
        parsed=urlsplit(urls[name])
        assert parsed.scheme=="https" and parsed.hostname==hostname and parsed.port==port
    work = source / "application"
    if work.exists():
        assert args.resume, "Inspect an earlier application journal before repeating"
        previous=json.loads((work / "journal.private.json").read_text())
        assert (
            previous["status"]=="FAILED_ROLLED_BACK" and previous["applied_ports"]==[]
        ) or (
            args.adopt_approved_listeners and previous["status"]=="ROLLBACK_REQUIRED"
            and set(previous["applied_ports"])==set(PORTS) and previous.get("configurations_restored") is True
        )
        for name in FILES:
            assert (DIRECTORY / name).read_bytes()==(work / name).read_bytes(), "Preserve concurrently changed project configuration"
        save(work / "previous-journal.private.json",previous)
    else:
        assert not args.resume
        work.mkdir(mode=0o700)

    def command(arguments, timeout=60):
        if arguments[:2]==["tailscale","serve"] and arguments[2]!="status" and args.privilege=="pkexec":
            allowed=any(arguments==["tailscale","serve","--bg","--https="+str(port),"http://127.0.0.1:"+str(target)]
                        or arguments==["tailscale","serve","--https="+str(port),"off"] for port,target in PORTS.items())
            assert allowed, "Privileged invocation outside the three approved listeners"
            arguments=["pkexec","--disable-internal-agent","/usr/bin/tailscale",*arguments[1:]]
            timeout=300
        result = subprocess.run(arguments, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
        if result.returncode:
            save(work / "command-error.private.json", {
                "tool":arguments[0], "stdout":result.stdout.decode(errors="replace"),
                "stderr":result.stderr.decode(errors="replace"), "returncode":result.returncode,
            })
            raise RuntimeError("Private-access command failed; diagnostics are private")
        return result.stdout

    observed = json.loads(command(["tailscale","serve","status","--json"]))
    funnel = json.loads(command(["tailscale","funnel","status","--json"]))
    before = json.loads((source / "serve-before.private.json").read_text())
    original_funnel = json.loads((source / "funnel-before.private.json").read_text())
    if args.adopt_approved_listeners:
        assert args.resume
        marker=json.loads((source / "native-listeners.private.json").read_text())
        assert marker["status"]=="COMPLETED"
        preservation(before,observed,hostname)
        preservation(original_funnel,funnel,hostname)
        for port,target in PORTS.items():
            assert observed["TCP"][str(port)].get("HTTPS") is True
            handler=observed["Web"][hostname+":"+str(port)]["Handlers"]["/"]
            assert handler.get("Proxy","").rstrip("/")=="http://127.0.0.1:"+str(target)
    else:
        assert observed == before and funnel == original_funnel
        assert not (set(map(str,PORTS)) & set(before.get("TCP",{})))
    node=json.loads(command(["tailscale","status","--json"]))
    assert node["BackendState"]=="Running" and node["Self"]["DNSName"].rstrip(".")==hostname
    for name in FILES:
        if not args.resume:
            shutil.copyfile(DIRECTORY / name, work / name)
            (work / name).chmod(0o600)
    profiles = ROOT / "local/operator/profiles.json"
    shutil.copyfile(profiles, work / "operator-profiles.private.json")
    (work / "operator-profiles.private.json").chmod(0o600)
    if args.resume:
        assert PROCEDURE.is_file()
        with PROCEDURE.open("a") as stream:
            stream.write("\nRetoma autorizada pelo proprietário: autenticação gráfica nativa para executar apenas os três comandos Serve, sem conceder operator global.\n")
    else:
        assert not PROCEDURE.exists(), "Preserve an existing host procedure"
        PROCEDURE.write_text("""# Knowledge Platform — três listeners HTTPS privados\n\nAutorização explícita do proprietário em2026-11-03:8444→Paperless18080,\n8445→API18081 e8446→MCP18082, com Tailscale Serve no nó atual. Nunca Funnel.\nLogin/Bearer mantidos, PostgreSQL/broker/workers não publicados. Não alterar\nProton VPN, firewall, ACL globais ou outros listeners.\n\nAntes: guardar Serve/Funnel e configuração de projeto em ficheiros privados,\nrecusar colisões e alterações concorrentes. Aplicar apenas:\n\n```sh\ntailscale serve --bg --https=8444 http://127.0.0.1:18080\ntailscale serve --bg --https=8445 http://127.0.0.1:18081\ntailscale serve --bg --https=8446 http://127.0.0.1:18082\n```\n\nURLs/CSRF/origens exatas e endpoints privados ficam no projeto Knowledge, não\nneste documento. Validar TLS normal, autenticação, MCP e negações. Teste local\nnão substitui prova entre dispositivos. Rollback remove apenas cada listener\ndesta tarefa com tailscale serve --https=PORTA off, após conferir o target,\ne repõe apenas os ficheiros anteriores do projeto. Nunca reset global.\n\nFonte de execução: scripts/apply_private_access.py no projeto Knowledge;\njournal privado em local/production/private-access-candidate-20261103/application.\nCommits suspensos por ordem do proprietário; hooks/assinatura preservados.\n\nEstado inicial: preparado; resultados abaixo.\n""")
    env=DIRECTORY / "paperless.compose.private.env"
    compose=["docker","compose","--env-file",str(ROOT / "config/office-images.example.env"),"--env-file",str(env),
             "-p","pdkp-production","-f",str(ROOT / "deploy/compose.yaml"),
             "-f",str(ROOT / "deploy/compose.office.yaml"),"-f",str(ROOT / "deploy/compose.knowledge.yaml")]
    applied=list(PORTS) if args.adopt_approved_listeners else []
    changed=False
    state={"status":"PREPARED","applied_ports":applied,"commits_suspended":True,"cross_device":"NOT_RUN"}
    save(work / "journal.private.json",state)
    try:
        if not args.adopt_approved_listeners:
            for port,target in PORTS.items():
                command(["tailscale","serve","--bg","--https="+str(port),"http://127.0.0.1:"+str(target)])
                applied.append(port)
                save(work / "journal.private.json",state)
        for name in FILES:
            temporary=DIRECTORY / (name+".next")
            shutil.copyfile(source / name,temporary)
            temporary.chmod(0o600)
            os.replace(temporary,DIRECTORY / name)
        changed=True
        # Atomic replacement of a file bind-mount requires a new container mount;
        # an unchanged Compose service otherwise retains the old inode/settings.
        command([*compose,"up","-d","--force-recreate","paperless","api","mcp"],timeout=120)
        credentials=json.loads((DIRECTORY / "credentials.private.json").read_text())
        native=json.loads((ROOT / "local/paperless.lab.json").read_text())
        with httpx.Client(trust_env=False,follow_redirects=False,timeout=15) as client:
            deadline=time.monotonic()+150
            while True:
                try:
                    if client.get(urls["paperless"]+"/accounts/login/").status_code==200:
                        break
                except httpx.TransportError:
                    pass
                if time.monotonic()>deadline:
                    raise RuntimeError("Private HTTPS readiness failed")
                time.sleep(2)
            assert client.get(urls["paperless"]+"/api/documents/").status_code in {401,403}
            assert client.get(urls["api"]+"/v1/domains").status_code==401
            assert client.get(urls["mcp"]+"/mcp").status_code==401
            response=client.get(urls["paperless"]+"/api/documents/",params={"page_size":1},headers={"Authorization":"Token "+native["PAPERLESS_ADMIN_TOKEN"]})
            assert response.status_code==200
            for key,expected in [("owner",{"home","personal"}),("home",{"home"}),("personal",{"personal"})]:
                response=client.get(urls["api"]+"/v1/domains",headers={"Authorization":"Bearer "+credentials[key]})
                assert response.status_code==200 and {d["id"] for d in response.json()}==expected
            assert client.get(urls["api"]+"/v1/domains/personal/facts",headers={"Authorization":"Bearer "+credentials["home"]}).status_code==403
            assert client.get("http://127.0.0.1:18080/accounts/login/").status_code==200
        mcp=asyncio.run(mcp_check(urls["mcp"],credentials["home"]))
        after=json.loads(command(["tailscale","serve","status","--json"]))
        preservation(before,after,hostname)
        save(work / "serve-after.private.json",after)
        values=json.loads(profiles.read_text())
        for name in ["main","personal","review"]:
            values["profiles"][name].update(api_base=urls["api"],paperless_url=urls["paperless"],mcp_url=urls["mcp"]+"/mcp")
        save(profiles,values)
        state.update(status="PASS",https_certificate_verified=True,authentication_required=True,
                     unrelated_configuration_preserved=True,funnel_enabled=False,mcp=mcp,
                     same_host_https=True,cross_device="NOT_RUN")
        save(work / "journal.private.json",state)
        with PROCEDURE.open("a") as stream:
            stream.write("\nResultado: PASS no teste HTTPS do próprio anfitrião, REST/MCP autenticados e negações; teste entre dispositivos NOT_RUN. Configuração alheia preservada. Sem Funnel/commits.\n")
        print(json.dumps({k:state[k] for k in ["status","applied_ports","https_certificate_verified","authentication_required","unrelated_configuration_preserved","funnel_enabled","same_host_https","cross_device"]}))
    except BaseException:
        rollback_failures=[]
        for port in reversed(applied):
            try:
                command(["tailscale","serve","--https="+str(port),"off"])
            except Exception:
                rollback_failures.append(port)
        if changed:
            for name in FILES:
                shutil.copyfile(work / name,DIRECTORY / name)
                (DIRECTORY / name).chmod(0o600)
            command([*compose,"up","-d","--force-recreate","paperless","api","mcp"],timeout=120)
        state.update(status="ROLLBACK_REQUIRED" if rollback_failures else "FAILED_ROLLED_BACK",
                     configurations_restored=changed,listener_removal_requires_native_auth=rollback_failures)
        save(work / "journal.private.json",state)
        with PROCEDURE.open("a") as stream:
            stream.write("\nResultado: falha, rollback limitado aos listeners/ficheiros desta tarefa. Diagnóstico privado no projeto.\n")
        raise


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "private-access-error.private.json",{"type":type(exc).__name__,"traceback":traceback.format_exc()})
        print(json.dumps({"status":"FAIL","error_type":type(exc).__name__,"details":"private"}))
        raise SystemExit(1) from None

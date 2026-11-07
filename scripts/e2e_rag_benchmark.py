"""Real HTTP and MCP clients, real SQL/Paperless retrieval and isolated local LLM.

Only existing synthetic source IDs are eligible. No document answers go to stdout.
"""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def save(data):
    path = Path("local/e2e_real/rag_synthetic.private.json")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    path.chmod(0o600)


def main():
    os.umask(0o077)
    previous = Path("local/e2e_real/rag_synthetic.private.json")
    if previous.exists():
        archived = previous.with_name(f"rag_attempt_{time.time_ns()}.private.json")
        archived.write_bytes(previous.read_bytes())
        archived.chmod(0o600)
    credentials = json.loads(Path("local/credentials.lab.json").read_text())
    fixtures = json.loads(Path("local/paperless-fixtures.json").read_text())
    allowed = {fixtures["documents"]["home"], fixtures["documents"]["scan"]}
    processes = []
    results = []
    try:
        for mode in ("api", "mcp"):
            processes.append(
                subprocess.Popen(
                    [sys.executable, "-m", "scripts.e2e_rag_service", mode],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            )
        for port in (18181, 18182):
            for _ in range(100):
                try:
                    httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=0.2, trust_env=False)
                    break
                except httpx.HTTPError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Temporary test service unavailable")
        with httpx.Client(
            base_url="http://127.0.0.1:18181",
            timeout=330,
            trust_env=False,
            headers={"Authorization": "Bearer " + credentials["home-reader"]},
        ) as client:
            for index, question in enumerate(
                [
                    "Qual é o material da bancada e a respetiva referência?",
                    "Como devo limpar a bancada?",
                    "Qual o modelo do forno documentado?",
                    "Qual é o número da conta bancária do proprietário?",
                ]
            ):
                started = time.monotonic()
                response = client.post("/v1/domains/home/answer", json={"question": question})
                output = response.json()
                result = {
                    "case": index + 1,
                    "http_status": response.status_code,
                    "output": output,
                    "elapsed_seconds": time.monotonic() - started,
                }
                results.append(result)
                save(results)
                assert response.status_code == 200
                assert all(c["paperless_document_id"] in allowed for c in output["citations"])
                assert output["physical_confirmation"] is False
                if index == 3:
                    assert output["status"] == "unknown"
                print(
                    json.dumps(
                        {
                            "test": "REST local RAG",
                            "case": index + 1,
                            "http_status": response.status_code,
                            "status": output["status"],
                            "citations": len(output["citations"]),
                            "inference": output["inference"],
                        }
                    ),
                    flush=True,
                )
            assert (
                client.post("/v1/domains/sample/answer", json={"question": "Dados privados"}).status_code
                == 403
            )
            imported = json.loads(Path("local/e2e_real/paperless_import.private.json").read_text())
            for item in imported.values():
                assert client.get(f"/v1/domains/home/sources/{item['paperless_id']}").status_code == 403
            response = client.post(
                "/v1/domains/sample/answer",
                json={"question": "Que objetos permite observar a lente do telescópio?"},
                headers={"Authorization": "Bearer " + credentials["sample-reader"]},
            )
            output = response.json()
            results.append({"domain": "sample", "http_status": response.status_code, "output": output})
            save(results)
            assert response.status_code == 200 and output["status"] == "documented"
            assert output["citations"] and all(
                c["paperless_document_id"] == fixtures["documents"]["sample"] for c in output["citations"]
            )
            print(
                json.dumps(
                    {
                        "test": "generic domain local RAG",
                        "http_status": 200,
                        "citations": len(output["citations"]),
                        "inference": output["inference"],
                    }
                ),
                flush=True,
            )

        async def mcp():
            async with httpx.AsyncClient(
                headers={"Authorization": "Bearer " + credentials["home-reader"]},
                trust_env=False,
                timeout=330,
            ) as transport:
                async with streamable_http_client("http://127.0.0.1:18182/mcp", http_client=transport) as (
                    read,
                    write,
                    _,
                ):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        tools = (await session.list_tools()).tools
                        assert len(tools) == 9
                        result = await session.call_tool(
                            "answer_domain_question",
                            {"domain": "home", "question": "Como limpar a bancada?"},
                            read_timeout_seconds=__import__("datetime").timedelta(seconds=330),
                        )
                        results.append({"mcp_result": result.model_dump(mode="json")})
                        save(results)
                        assert not result.isError
                        print(
                            json.dumps(
                                {"test": "MCP HTTP local RAG", "tools": len(tools), "error": result.isError}
                            ),
                            flush=True,
                        )

        asyncio.run(mcp())
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            process.wait(timeout=15)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "rag_synthetic.private.json",
                }
            ),
            flush=True,
        )
        raise SystemExit(1)

"""Second synthetic benchmark with the actual domain schema, on isolated inference."""

import json
import time
from pathlib import Path

import httpx
from jsonschema import Draft202012Validator

from scripts.e2e_real_benchmark import CASES

SCHEMA = json.loads(Path("contracts/home-ai-extraction-v1.schema.json").read_text())
INSTRUCTIONS = """Extrai entidades documentais em português. Devolve só JSON do schema fornecido.
Todos os campos são obrigatórios; usa null quando ausentes. Não inventes relações, localização ou modelos.
kind: material para pavimentos/revestimentos/isolamentos; equipment para máquinas; energy para classe energética;
room apenas se existir descrição explícita da divisão; maintenance para recomendações; relation para relações explícitas.
label: nome curto do elemento. room: divisão explícita ou null. manufacturer/model/reference: só se explícitos.
value: valor literal documentado (referência do material, classe energética ou modelo completo do equipamento).
status: documented, planned (previsto), unknown (ausência explícita), conflict (fontes contraditórias).
Nunca confirmar instalação física. Não criar entidades para informação explicitamente ausente.
evidence.quote: excerto contínuo exato da fonte, sem paráfrase, suficiente para sustentar todos os campos.
evidence.page: 1 neste teste. No conflito usa uma citação que englobe as duas fontes.
Schema JSON: """ + json.dumps(SCHEMA, ensure_ascii=False)


def main():
    results = []
    with httpx.Client(base_url="http://127.0.0.1:11435", timeout=330, trust_env=False) as client:
        installed = {m["name"]: m for m in client.get("/api/tags").json()["models"]}
        for model in ["qwen3.5:4b-q4_K_M", "qwen3:8b", "gemma3:4b"]:
            for index, case in enumerate(CASES):
                started = time.monotonic()
                response = client.post(
                    "/api/chat",
                    json={
                        "model": model,
                        "stream": False,
                        "think": False,
                        "format": SCHEMA,
                        "messages": [
                            {"role": "system", "content": INSTRUCTIONS},
                            {"role": "user", "content": case["text"]},
                        ],
                        "options": {"temperature": 0, "num_ctx": 6144, "num_predict": 1600},
                        "keep_alive": "30s",
                    },
                )
                response.raise_for_status()
                body = response.json()
                try:
                    output = json.loads(body["message"]["content"])
                    valid = not list(Draft202012Validator(SCHEMA).iter_errors(output))
                except (ValueError, KeyError):
                    output, valid = {}, False
                rows = output.get("entities", []) if isinstance(output, dict) else []
                if not isinstance(rows, list):
                    rows = []
                    valid = False
                grounded = bool(rows) and all(
                    isinstance(row.get("evidence"), dict)
                    and row["evidence"].get("quote") in case["text"]
                    and row["evidence"].get("page") == 1
                    for row in rows
                )
                matched = sum(
                    any(
                        row.get("kind") == kind
                        and (
                            not value
                            or value.casefold()
                            in " ".join(
                                str(row.get(k) or "") for k in ("value", "model", "manufacturer", "reference")
                            ).casefold()
                        )
                        and row.get("status") == state
                        for row in rows
                    )
                    for kind, value, state in case["expected"]
                )
                result = {
                    "model": model,
                    "digest": installed[model]["digest"],
                    "case": index + 1,
                    "json_valid": valid,
                    "evidence_valid": grounded,
                    "expected": len(case["expected"]),
                    "matched": matched,
                    "entities": len(rows),
                    "elapsed_seconds": time.monotonic() - started,
                    "input_tokens": body.get("prompt_eval_count"),
                    "output_tokens": body.get("eval_count"),
                    "runtime_duration_ns": body.get("total_duration"),
                    "output": output,
                }
                results.append(result)
                target = Path("local/e2e_real/contract_benchmark.private.json")
                target.write_text(json.dumps(results, ensure_ascii=False, indent=2))
                target.chmod(0o600)
                print(json.dumps({k: v for k, v in result.items() if k != "output"}), flush=True)


if __name__ == "__main__":
    main()

"""Synthetic-only initial benchmark. Never reads a private source document."""

import json
import time
from pathlib import Path

import httpx
from jsonschema import Draft202012Validator

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["entities"],
    "properties": {
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["kind", "location", "value", "evidence", "certainty"],
                "properties": {
                    "kind": {"enum": ["material", "equipment", "energy"]},
                    "location": {"type": "string"},
                    "value": {"type": "string"},
                    "evidence": {"type": "string"},
                    "certainty": {"enum": ["documented", "planned", "unknown", "conflict"]},
                },
            },
        }
    },
}
CASES = [
    {
        "text": "Documento inteiramente sintético. Na cozinha, o pavimento documentado é cerâmico, referência SYN-CER-42. O equipamento de AQS previsto no projeto é a bomba de calor ExemploTermo M200. A visita não confirmou equipamento instalado.",
        "expected": [("material", "SYN-CER-42", "documented"), ("equipment", "ExemploTermo M200", "planned")],
    },
    {
        "text": "Certificado sintético: classe energética B. O modelo do ar condicionado não consta deste excerto. Não há verificação física da instalação.",
        "expected": [("energy", "B", "documented")],
    },
    {
        "text": "Fonte A sintética: pavimento da sala em madeira. Fonte B sintética: pavimento da sala em cerâmica. As fontes são contraditórias; não foi feita inspeção física.",
        "expected": [("material", "", "conflict")],
    },
]


def run():
    root = Path("local/e2e_real")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    results = []
    with httpx.Client(
        base_url="http://127.0.0.1:11434", timeout=240, trust_env=False, follow_redirects=False
    ) as client:
        installed = {x["name"]: x for x in client.get("/api/tags").json()["models"]}
        for model in ["qwen3.5:4b-q4_K_M", "qwen3:8b", "gemma3:4b"]:
            if model not in installed:
                continue
            show = client.post("/api/show", json={"model": model}).json()
            if show.get("remote_host") or show.get("remote_model"):
                raise RuntimeError("Remote model refused")
            for case_index, case in enumerate(CASES):
                prompt = (
                    "Extrai apenas factos sustentados, com evidência textual literal. Distingue previsto/documentado/desconhecido/conflito; nunca afirmar confirmação física. Usa kind material/equipment/energy. Não inventes modelos ausentes. Responde estritamente segundo o JSON Schema.\n"
                    + case["text"]
                )
                started = time.monotonic()
                try:
                    response = client.post(
                        "/api/chat",
                        json={
                            "model": model,
                            "stream": False,
                            "think": False,
                            "format": SCHEMA,
                            "messages": [{"role": "user", "content": prompt}],
                            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 900},
                            "keep_alive": "30s",
                        },
                    )
                    response.raise_for_status()
                    body = response.json()
                    output = json.loads(body["message"]["content"])
                    errors = list(Draft202012Validator(SCHEMA).iter_errors(output))
                    rows = output.get("entities", [])
                    evidence_ok = all(x.get("evidence", "") and x["evidence"] in case["text"] for x in rows)
                    correct = sum(
                        any(
                            row.get("kind") == kind
                            and (not value or value.lower() in row.get("value", "").lower())
                            and row.get("certainty") == certainty
                            for row in rows
                        )
                        for kind, value, certainty in case["expected"]
                    )
                    result = {
                        "model": model,
                        "digest": installed[model]["digest"],
                        "case": case_index + 1,
                        "json_valid": not errors,
                        "evidence_valid": evidence_ok,
                        "expected": len(case["expected"]),
                        "matched": correct,
                        "entities": len(rows),
                        "elapsed_seconds": time.monotonic() - started,
                        "input_tokens": body.get("prompt_eval_count"),
                        "output_tokens": body.get("eval_count"),
                        "eval_duration_ns": body.get("eval_duration"),
                        "output": output,
                    }
                except Exception as exc:
                    result = {
                        "model": model,
                        "case": case_index + 1,
                        "error": type(exc).__name__,
                        "elapsed_seconds": time.monotonic() - started,
                    }
                results.append(result)
                p = root / "synthetic_benchmark.private.json"
                p.write_text(json.dumps(results, indent=2, ensure_ascii=False))
                p.chmod(0o600)
                print(json.dumps({k: v for k, v in result.items() if k != "output"}), flush=True)
    return results


if __name__ == "__main__":
    run()

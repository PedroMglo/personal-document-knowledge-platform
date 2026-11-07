"""Synthetic image-only Portuguese table: local VLM/GPU readiness, no private PDFs."""

import argparse
import base64
import json
import os
import time
from pathlib import Path

import httpx
from jsonschema import validate
from PIL import Image, ImageDraw, ImageFont


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["gemma3:4b", "qwen3.5:4b-q4_K_M"], default="gemma3:4b")
    model = parser.parse_args().model
    root = Path("local/e2e_real")
    font_path = Path(__import__("reportlab").__file__).parent / "fonts/Vera.ttf"
    font = ImageFont.truetype(str(font_path), 30)
    image = Image.new("RGB", (1200, 550), "white")
    draw = ImageDraw.Draw(image)
    lines = [
        "DOCUMENTO INTEIRAMENTE SINTÉTICO",
        "DIVISÃO | PAVIMENTO | REFERÊNCIA",
        "SALA | MADEIRA | SYN-VLM-42",
        "COZINHA | CERÂMICO | SYN-VLM-11",
        "CLASSE ENERGÉTICA: B",
        "BOMBA DE CALOR: PREVISTA; instalação não verificada.",
    ]
    for index, line in enumerate(lines):
        box = draw.textbbox((30, 30 + index * 75), line, font=font)
        assert box[2] < 1200 and box[3] < 550
        draw.text((30, 30 + index * 75), line, font=font, fill="black")
    path = root / "vision_synthetic.png"
    image.save(path)
    path.chmod(0o600)
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["floor_reference", "energy_class", "equipment_status"],
        "properties": {
            "floor_reference": {"type": "string", "maxLength": 80},
            "energy_class": {"type": "string", "maxLength": 20},
            "equipment_status": {"enum": ["documented", "planned", "unknown", "conflict"]},
        },
    }
    started = time.monotonic()
    with httpx.Client(base_url="http://127.0.0.1:11435", timeout=330, trust_env=False) as client:
        response = client.post(
            "/api/chat",
            json={
                "model": model,
                "stream": False,
                "think": False,
                "format": schema,
                "messages": [
                    {
                        "role": "user",
                        "content": "Lê a imagem. Qual a referência do pavimento da SALA, classe energética e estado do equipamento? Previsto significa planned. Devolve só JSON segundo este schema: "
                        + json.dumps(schema),
                        "images": [base64.b64encode(path.read_bytes()).decode()],
                    }
                ],
                "options": {"num_ctx": 4096, "temperature": 0, "num_predict": 350},
                "keep_alive": "30s",
            },
        )
        response.raise_for_status()
        body = response.json()
        assert body.get("done") is True and body.get("done_reason") == "stop" and body.get("model") == model
        output = json.loads(body["message"]["content"])
        validate(output, schema)
        correct = output == {
            "floor_reference": "SYN-VLM-42",
            "energy_class": "B",
            "equipment_status": "planned",
        }
        result = {
            "model": model,
            "image_only": True,
            "json_valid": True,
            "correct": correct,
            "elapsed_seconds": time.monotonic() - started,
            "input_tokens": body.get("prompt_eval_count"),
            "output_tokens": body.get("eval_count"),
            "gpu": body.get("_local_gpu"),
            "output": output,
        }
        suffix = "gemma3" if model == "gemma3:4b" else "qwen3_5"
        target = root / f"vision_{suffix}_benchmark.private.json"
        target.write_text(json.dumps(result, indent=2))
        target.chmod(0o600)
        print(json.dumps({k: v for k, v in result.items() if k != "output"}), flush=True)
        assert correct and result["gpu"]["gpu_verified"]


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__}), flush=True)
        raise SystemExit(1)

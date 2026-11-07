"""Installed local embeddings: identical synthetic Portuguese retrieval corpus."""

import json
import time
from pathlib import Path

import httpx
import numpy as np
from model2vec import StaticModel

DOCUMENTS = [
    "Na cozinha o revestimento do chão é grés porcelânico antiderrapante.",
    "Na sala foi aplicado soalho de madeira de carvalho.",
    "A bomba de calor destina-se à preparação de água quente sanitária.",
    "O ar condicionado assegura aquecimento e arrefecimento ambiente.",
    "As paredes incluem isolamento térmico de lã mineral.",
    "O certificado atribui à habitação uma classe de eficiência energética B.",
    "Os caixilhos de alumínio incluem corte térmico e vidro duplo.",
    "Para conservação, limpar o filtro e inspecionar o equipamento anualmente.",
]
QUERIES = [
    "Qual é o pavimento da cozinha?",
    "De que material é o chão da sala?",
    "Como é aquecida a água para banhos?",
    "Que sistema climatiza as divisões?",
    "O que reduz as perdas de calor nas paredes?",
    "Qual a classificação energética?",
    "Que janelas e vidros estão documentados?",
    "Que cuidados de manutenção são recomendados?",
]


def score(vectors):
    matrix = np.asarray(vectors, dtype=float)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    similarities = matrix[8:] @ matrix[:8].T
    ranks = [int(np.where(np.argsort(-row) == i)[0][0]) + 1 for i, row in enumerate(similarities)]
    return {
        "top1": sum(x == 1 for x in ranks),
        "queries": len(ranks),
        "mrr": float(np.mean([1 / x for x in ranks])),
        "ranks": ranks,
        "dimension": matrix.shape[1],
    }


def main():
    results = []
    start = time.monotonic()
    model = StaticModel.from_pretrained("local/models/potion")
    vectors = model.encode(DOCUMENTS + QUERIES)
    results.append(
        {
            "model": "minishlab/potion-multilingual-128M",
            "runtime": "model2vec-local",
            "elapsed_seconds": time.monotonic() - start,
            **score(vectors),
        }
    )
    with httpx.Client(base_url="http://127.0.0.1:11435", timeout=330, trust_env=False) as client:
        tags = {m["name"]: m for m in client.get("/api/tags").json()["models"]}
        for name in ["bge-m3:latest", "qwen3-embedding:0.6b"]:
            queries = (
                QUERIES
                if not name.startswith("qwen3")
                else [
                    "Instruct: Given a question in Portuguese, retrieve relevant passages from housing technical documents.\nQuery: "
                    + q
                    for q in QUERIES
                ]
            )
            start = time.monotonic()
            response = client.post(
                "/api/embed", json={"model": name, "input": DOCUMENTS + queries, "keep_alive": "30s"}
            )
            response.raise_for_status()
            body = response.json()
            results.append(
                {
                    "model": name,
                    "digest": tags[name]["digest"],
                    "runtime": "ollama-network-none",
                    "elapsed_seconds": time.monotonic() - start,
                    "input_tokens": body.get("prompt_eval_count"),
                    **score(body["embeddings"]),
                }
            )
    target = Path("local/e2e_real/embedding_benchmark.json")
    target.write_text(json.dumps(results, indent=2))
    target.chmod(0o600)
    print(json.dumps(results), flush=True)


if __name__ == "__main__":
    main()

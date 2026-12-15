import json
import os
import shutil
from pathlib import Path

from .db import connection
from .paperless import Paperless


def model_status(config):
    """Inventory only: never loads a model or submits text for inference."""
    try:
        if config.provider == "model2vec":
            path = Path(os.environ[config.path_env]) / "knowledge-model.json"
            manifest = json.loads(path.read_text())
            return {
                "available": manifest == {"model": config.model, "revision": config.revision},
                "provider": "model2vec",
                "inference_executed": False,
            }
        import httpx

        from .local_ai import ollama_base

        with httpx.Client(
            base_url=ollama_base(config.endpoint_env), timeout=5, trust_env=False, follow_redirects=False
        ) as client:
            tags = client.get("/api/tags")
            tags.raise_for_status()
            installed = {item["name"]: item for item in tags.json()["models"]}
            pinned = installed.get(config.model, {}).get("digest") == config.revision
            if not pinned:
                return {"available": False, "digest_matches": False, "inference_executed": False}
            show = client.post("/api/show", json={"model": config.model})
            show.raise_for_status()
            metadata = show.json()
            capability = "embedding" if hasattr(config, "dimension") else "completion"
            local = not metadata.get("remote_host") and not metadata.get("remote_model")
            compatible = capability in metadata.get("capabilities", [])
            resident = client.get("/api/ps")
            resident.raise_for_status()
            gpu_loaded = any(
                item.get("digest") == config.revision and item.get("size_vram", 0) > 0
                for item in resident.json().get("models", [])
            )
            return {
                "available": bool(local and compatible),
                "digest_matches": pinned,
                "local_model": bool(local),
                "capability_matches": compatible,
                "currently_loaded_on_gpu": gpu_loaded,
                "inference_executed": False,
            }
    except Exception as exc:
        return {"available": False, "error_code": type(exc).__name__, "inference_executed": False}


def diagnose(registry):
    result = {"disk_free_bytes": shutil.disk_usage(".").free, "domains": {}}
    try:
        with connection(os.environ[registry.control_dsn_env]) as conn:
            name = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        result["control"] = {"available": True, "database_matches": name == registry.control_database}
    except Exception as exc:
        result["control"] = {"available": False, "error_code": type(exc).__name__}
    for domain in registry.domains:
        if not domain.enabled:
            continue
        try:
            with connection(domain.dsn()) as conn:
                database = conn.execute("SELECT current_database() AS name").fetchone()["name"]
                vector = conn.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()
                states = conn.execute(
                    "SELECT state,count(*) FROM documents.sources GROUP BY state"
                ).fetchall()
                proposals = conn.execute(
                    """
                    SELECT d.record_type, coalesce(r.decision,'proposed') AS state,count(*)
                    FROM documents.sources s
                    JOIN ingestion.index_documentary_records d ON d.batch_id=s.index_batch_id
                    LEFT JOIN LATERAL (
                        SELECT decision FROM ingestion.index_documentary_reviews r
                        WHERE (r.batch_id,r.record_type,r.entity_id)=(d.batch_id,d.record_type,d.entity_id)
                        ORDER BY created_at DESC,id DESC LIMIT 1
                    ) r ON true
                    WHERE s.state='active' GROUP BY d.record_type,coalesce(r.decision,'proposed')
                    ORDER BY d.record_type,state
                    """
                ).fetchall()
                index = conn.execute(
                    "SELECT (SELECT count(*) FROM documents.airflow_chunks) AS chunks,"
                    "(SELECT count(*) FROM search.airflow_embeddings) AS embeddings"
                ).fetchone()
            result["domains"][domain.id] = {
                "available": True,
                "database_matches": database == domain.database,
                "pgvector": vector["extversion"] if vector else None,
                "source_states": states,
                "proposal_states": proposals,
                "index": index,
                "embedding_model": model_status(domain.embedding),
                "answer_model": model_status(domain.answer_model) if domain.answer_model else None,
            }
        except Exception as exc:
            result["domains"][domain.id] = {"available": False, "error_code": type(exc).__name__}
    client = None
    try:
        client = Paperless(os.environ[registry.paperless_api_env], os.environ[registry.sync_token_env])
        response = client.request("GET", "api/documents/", params={"page_size": 1})
        result["paperless"] = {"available": response is not None, "api_version": 10}
    except Exception as exc:
        result["paperless"] = {"available": False, "error_code": type(exc).__name__}
    finally:
        if client is not None:
            client.close()
    return result

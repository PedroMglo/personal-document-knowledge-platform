import json
import math
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

from pdkp_ai.extraction_contracts import SCHEMAS, extraction_contract
from pdkp_ai.model_policy import CHAT_MODEL, EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, MODELS
from pdkp_ai.private_gateway import PrivateGPU, PrivateInferenceUnavailable
from pdkp_knowledge.enrich_pages import enrich_pages, process_source
from pdkp_knowledge.index_progress import IndexProgress
from pdkp_knowledge.paperless_pages import (
    ObservationChanged,
    ObservedDocument,
    PagePolicy,
    PreparedPages,
    page_windows,
)
from pdkp_paperless import Document
from sources.pdkp_paperless_inventory import PaperlessReader, Route, SourceScope

from knowledge.inference_relay import worker_socket

SOURCE_ID = UUID("95bf12c3-bcc6-4e51-9079-c0b7e7c56e0f")
TEXT = "A ficha documenta a bomba Boreal com caudal de 25 litros."
CLAIM = {"subject": "bomba Boreal", "predicate": "caudal", "value": "25 litros", "documentary_status": "documented",
         "evidence": {"page": 2, "quote": "bomba Boreal com caudal de 25 litros"}}
ENTITY = {"kind": "equipment", "label": "bomba Boreal", "room": None, "manufacturer": None, "model": "Boreal",
          "reference": None, "value": "25", "unit": "litros", "status": "planned",
          "evidence": {"page": 2, "quote": CLAIM["evidence"]["quote"]}}


class FixtureGPU:
    def __init__(self):
        self.active_model = None
        self.gpu_after = True
        self.calls = []
        self.chat_content = {"claims": [CLAIM]}
        self.digests = dict(MODELS)
        self.truncated_output = False

    def call(self, endpoint, payload=None):
        self.calls.append((endpoint, payload))
        if endpoint == "/api/tags":
            return {"models": [{"name": model, "digest": digest} for model, digest in self.digests.items()]}
        if endpoint == "/api/show":
            return {"capabilities": ["embedding" if payload["model"] == EMBEDDING_MODEL else "completion"]}
        if endpoint == "/api/ps":
            return {"models": [{"name": self.active_model, "digest": MODELS[self.active_model], "size_vram": 4096}]
                    if self.active_model else []}
        model = payload["model"]
        if endpoint == "/api/generate" or payload.get("input") == "synthetic GPU readiness":
            self.active_model = model
            return {}
        self.active_model = model if self.gpu_after else None
        if endpoint == "/api/embed":
            assert payload["truncate"] is False
            return {"model": model, "embeddings": [[1.0, *([0.0] * (EMBEDDING_DIMENSIONS - 1))]
                                                   for _ in payload["input"]]}
        return {"model": model, "done": True, "done_reason": "length" if self.truncated_output else "stop",
                "message": {"role": "assistant", "content": json.dumps(self.chat_content)}}


def fixture_pages(domain):
    source = ObservedDocument(domain, uuid4(), 11, 12, "0" * 64, "1" * 64, "2" * 64,
                              1, "paperless-archive-pages-ai-v1", "ready")
    pages = ["Outro texto documental com contexto.", TEXT]
    return PreparedPages(source, SOURCE_ID, "archive", "3" * 64, 2, page_windows(
        pages, source, SOURCE_ID, PagePolicy(extraction_pages=(2,)), "archive", "3" * 64,
    ))


class PrivateInferenceTest(unittest.TestCase):
    def setUp(self):
        state = self.enterContext(TemporaryDirectory())
        self.path = Path(state) / "inference.sock"
        self.ollama = FixtureGPU()
        self.enterContext(patch("knowledge.inference_relay.call", side_effect=self.ollama.call))

    def connection(self, *, worker_uid=None, relay_uid=None):
        self.enterContext(worker_socket(self.path, worker_uid=worker_uid or os.geteuid(), socket_gid=os.getegid()))
        return PrivateGPU(self.path, relay_uid=relay_uid or os.geteuid())

    def test_selected_physical_page_yields_only_grounded_personal_facts_and_embeds_all_pages(self):
        self.ollama.chat_content = {"claims": [
            CLAIM, CLAIM, {**CLAIM, "value": "30 litros"}, {**CLAIM, "evidence": {**CLAIM["evidence"], "page": 1}},
        ]}
        result = enrich_pages(fixture_pages("personal"), uuid4(), self.connection())
        self.assertEqual(len(result.records), 1)
        fact = result.records[0]
        self.assertEqual(fact.data["state"], "proposed")
        self.assertEqual(fact.data["evidence"]["page"], 2)
        self.assertEqual(fact.data["evidence"]["excerpt"], CLAIM["evidence"]["quote"])
        self.assertEqual(fact.data["evidence"]["execution_id"], str(result.execution_id))
        self.assertEqual(fact.window_id, result.windows[1].window.id)
        self.assertEqual(fact.page_revision, result.windows[1].window.page_revision)
        self.assertEqual(fact.gpu.revision, MODELS[CHAT_MODEL])
        self.assertEqual(result.rejected, 2)
        self.assertEqual([item.window.physical_page for item in result.windows], [1, 2])
        self.assertTrue(all(math.hypot(*item.embedding) == 1 for item in result.windows))
        self.assertNotIn(TEXT, repr(result))
        self.assertEqual(sum(endpoint == "/api/chat" for endpoint, _ in self.ollama.calls), 1)

    def test_home_records_use_shared_identity_and_require_review_for_conflicts(self):
        self.ollama.chat_content = {"entities": [
            ENTITY, {**ENTITY, "status": "conflict"}, {**ENTITY, "model": "Inventado"},
        ]}
        connection = self.connection()
        first = enrich_pages(fixture_pages("home"), uuid4(), connection)
        repeated = enrich_pages(fixture_pages("home"), uuid4(), connection)
        self.assertEqual([item.data["record_type"] for item in first.records], ["home.equipment.v1", "home.proposal.v1"])
        self.assertEqual([item.data["entity_id"] for item in first.records],
                         [item.data["entity_id"] for item in repeated.records])
        self.assertEqual(first.rejected, 1)

    def test_unapproved_models_and_incomplete_inference_prevent_delivery(self):
        gateway = self.connection()
        self.ollama.digests[CHAT_MODEL] = "bad-revision"
        with self.assertRaises(PrivateInferenceUnavailable):
            enrich_pages(fixture_pages("personal"), uuid4(), gateway)
        self.assertTrue(all(endpoint != "/api/chat" for endpoint, _ in self.ollama.calls))
        self.ollama.digests = dict(MODELS)
        self.ollama.truncated_output = True
        with self.assertRaises(PrivateInferenceUnavailable):
            enrich_pages(fixture_pages("personal"), uuid4(), gateway)

    def test_gpu_must_remain_resident_through_the_call(self):
        self.ollama.gpu_after = False
        with self.assertRaises(PrivateInferenceUnavailable):
            enrich_pages(fixture_pages("personal"), uuid4(), self.connection())

    def test_worker_uid_is_checked_before_model_metadata_is_read(self):
        gateway = self.connection(worker_uid=os.geteuid() + 1)
        with self.assertRaises(PrivateInferenceUnavailable):
            gateway.verify_models(generation=False)
        self.assertEqual(self.ollama.calls, [])

    def test_relay_uid_must_match_local_socket_permissions(self):
        gateway = self.connection(relay_uid=os.geteuid() + 1)
        with self.assertRaises(PrivateInferenceUnavailable):
            gateway.verify_models(generation=False)
        self.assertEqual(self.ollama.calls, [])

    def test_source_revoked_during_inference_cannot_leave_prepared_outputs(self):
        source = Document(11, "Synthetic", TEXT, frozenset({"Reviewed"}), 9, "",
                          {"page_count": 1, "versions": [{"id": 12}]})
        scope = SourceScope("personal", "fixture", 1, "paperless-single-page-ai-v1", "technical", False,
                            Route(["Reviewed"], [], [9], "Reviewed", [1]))
        observation = ObservedDocument("personal", uuid4(), 11, 12, source.fingerprint, source.metadata_revision,
                                       scope.policy_hash, 1, scope.processing_profile, "ready")
        reader = Mock(spec=PaperlessReader)
        reader.authorized_document.side_effect = [source, source, source, None]
        self.ollama.chat_content = {"claims": [{**CLAIM, "evidence": {**CLAIM["evidence"], "page": 1}}]}
        with self.assertRaises(ObservationChanged):
            process_source(reader, scope, observation, source_uuid=SOURCE_ID, execution_id=uuid4(),
                           page_policy=PagePolicy(), scratch=self.path.parent, pdf_python=Path(sys.executable),
                           gpu=self.connection())
        self.assertEqual(reader.authorized_document.call_count, 4)
        self.assertTrue(any(op == "/api/chat" for op, _ in self.ollama.calls))
        self.assertFalse(any(op == "/api/embed" and isinstance(data.get("input"), list)
                             for op, data in self.ollama.calls))

    def test_long_document_resumes_validated_extractions_and_embeddings(self):
        source = fixture_pages("personal").source
        pages = [f"Página sintética {number}. {TEXT}" + (" termo" * 138 if number <= 61 else "")
                 for number in range(1, 84)]
        windows = page_windows(pages, source, SOURCE_ID, PagePolicy(chunk_size=800), "archive", "3" * 64)
        prepared = PreparedPages(source, SOURCE_ID, "archive", "3" * 64, 83, windows)
        self.assertEqual(len(prepared.windows), 144)
        gateway = self.connection()
        state = self.path.parent / "delivery"
        original_extract = gateway.extract
        original_embed = gateway.embed
        extracts, embeddings = [], []

        def extract(**kwargs):
            if len(extracts) == 72:
                raise PrivateInferenceUnavailable("Fixture paused during extraction")
            extracts.append(kwargs["physical_page"])
            self.ollama.chat_content = {"claims": []}
            return original_extract(**kwargs)

        with patch.object(gateway, "extract", side_effect=extract):
            with self.assertRaisesRegex(PrivateInferenceUnavailable, "paused during extraction"):
                enrich_pages(prepared, uuid4(), gateway, progress=IndexProgress(state))
        self.assertEqual(len(extracts), 72)

        def embed(texts):
            if embeddings:
                raise PrivateInferenceUnavailable("Fixture paused during embedding")
            embeddings.append(len(texts))
            return original_embed(texts)

        with patch.object(gateway, "extract", wraps=original_extract) as resumed_extract, patch.object(
            gateway, "embed", side_effect=embed,
        ):
            with self.assertRaisesRegex(PrivateInferenceUnavailable, "paused during embedding"):
                enrich_pages(prepared, uuid4(), gateway, progress=IndexProgress(state))
        self.assertEqual(resumed_extract.call_count, 72)
        self.assertEqual(embeddings, [32])

        with patch.object(gateway, "extract", wraps=original_extract) as recovered_extract, patch.object(
            gateway, "embed", wraps=original_embed,
        ) as recovered_embed:
            result = enrich_pages(prepared, uuid4(), gateway, progress=IndexProgress(state))
        recovered_extract.assert_not_called()
        self.assertEqual([len(call.args[0]) for call in recovered_embed.call_args_list], [32, 32, 32, 16])
        self.assertEqual({row.window.physical_page for row in result.windows}, set(range(1, 84)))
        self.assertEqual(len(result.windows), 144)

    def test_airflow_bundle_contracts_match_existing_documentary_contracts(self):
        root = Path(__file__).resolve().parents[3]
        for domain, filename in SCHEMAS.items():
            self.assertEqual(extraction_contract(domain)[0], json.loads((root / "contracts" / filename).read_text()))

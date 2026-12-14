"""Synthetic documentary inference against an explicitly supplied offline GPU fixture."""

import math
import os
import unittest
from pathlib import Path
from uuid import uuid4

from pdkp_ai.model_policy import CHAT_MODEL, EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, MODELS
from pdkp_ai.private_gateway import PrivateGPU
from pdkp_knowledge.enrich_pages import enrich_pages
from pdkp_knowledge.paperless_pages import ObservedDocument, PagePolicy, PreparedPages, page_windows

DOCUMENTS = {
    "home": "A documentação indica que a bomba hidráulica Boreal 200 está prevista para a Cozinha, "
            "com caudal de 25 litros.",
    "personal": "O telescópio Boreal-120 tem abertura de 120 mm. A garantia do telescópio Boreal-120 é de 24 meses.",
}


@unittest.skipUnless("PDKP_GPU_FIXTURE_SOCKET" in os.environ, "requires the isolated synthetic GPU fixture")
class PrivateGPUFixtureTest(unittest.TestCase):
    def test_domain_records_are_grounded_and_the_offline_worker_receives_gpu_proof(self):
        self.assertEqual(os.listdir("/sys/class/net"), ["lo"])
        self.assertFalse(Path("/dev/nvidiactl").exists())
        gateway = PrivateGPU(Path(os.environ["PDKP_GPU_FIXTURE_SOCKET"]),
                             relay_uid=int(os.environ["PDKP_GPU_FIXTURE_RELAY_UID"]), timeout=160)
        for domain, content in DOCUMENTS.items():
            with self.subTest(domain=domain):
                source = ObservedDocument(domain, uuid4(), 11, 12, "0" * 64, "1" * 64, "2" * 64, 1,
                                          "paperless-archive-pages-ai-v1", "ready")
                source_uuid = uuid4()
                windows = page_windows((content, "Página sintética de contexto."), source, source_uuid,
                                       PagePolicy(extraction_pages=(1,)), "archive", "3" * 64)
                result = enrich_pages(PreparedPages(source, source_uuid, "archive", "3" * 64, 2, windows),
                                      uuid4(), gateway)
                self.assertEqual([item.window.physical_page for item in result.windows], [1, 2])
                self.assertTrue(result.records)
                for item in result.windows:
                    self.assertEqual(len(item.embedding), EMBEDDING_DIMENSIONS)
                    self.assertTrue(math.isclose(math.hypot(*item.embedding), 1.0))
                    self.assertEqual(item.gpu.revision, MODELS[EMBEDDING_MODEL])
                    self.assertGreater(item.gpu.vram_bytes, 0)
                for item in result.records:
                    self.assertEqual(item.window_id, windows[0].id)
                    self.assertEqual(item.gpu.revision, MODELS[CHAT_MODEL])
                    self.assertGreater(item.gpu.vram_bytes, 0)

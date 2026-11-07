UV_CACHE_DIR ?= /tmp/pdkp-uv
export UV_CACHE_DIR
.PHONY: help git-hooks profiles links status portal-token production-status renew-pif-credentials diagrams docs-check setup qa-pif-env validate test lint preflight lab-up lab-down lab-import lab-test lab-restore lab-serve model sync sync-local serve mcp runtime-lock
help:
	@python3 scripts/repository_help.py
git-hooks:
	.venv/bin/python -m scripts.configure_git_hooks
profiles:
	.venv/bin/python -m knowledge.operator profiles
links:
	.venv/bin/python -m knowledge.operator links
status:
	.venv/bin/python -m knowledge.operator status
portal-token:
	.venv/bin/python -m knowledge.operator portal-token
production-status:
	.venv/bin/python -m scripts.production_status
renew-pif-credentials:
	.venv/bin/python -m scripts.renew_pif_credentials
diagrams:
	.venv/bin/python scripts/render_architecture.py
docs-check:
	.venv/bin/python scripts/check_docs.py
setup:
	uv sync --extra dev --extra embeddings --extra pif --locked
qa-pif-env:
	uv pip install --python .venv/bin/python -r requirements.qa-pif.txt
runtime-lock:
	uv export --locked --extra pif --extra embeddings --no-dev --no-emit-project --format requirements.txt --output-file deploy/requirements.runtime.txt >/dev/null
preflight:
	python3 scripts/preflight.py
validate:
	.venv/bin/knowledge validate
test:
	.venv/bin/pytest -q --tb=no -m 'not integration'
lint:
	.venv/bin/ruff check src scripts tests processors/home_ai/pif_home_ai processors/document_ai/pif_document_ai
lab-up:
	.venv/bin/python -m scripts.lab_bootstrap
lab-down:
	docker compose -f deploy/compose.lab.yaml down
model:
	.venv/bin/python scripts/download_model.py
lab-import:
	.venv/bin/python -m scripts.lab_paperless
lab-test:
	PDKP_LAB_DB=yes PDKP_E2E=yes .venv/bin/pytest -q --tb=no
lab-restore:
	.venv/bin/python -m scripts.lab_full_restore
lab-serve:
	.venv/bin/python -m scripts.lab_run knowledge serve
sync:
	.venv/bin/knowledge sync --mode pif
sync-local:
	.venv/bin/knowledge sync --mode local
serve:
	.venv/bin/knowledge serve
mcp:
	.venv/bin/knowledge-mcp

.DEFAULT_GOAL := help

.PHONY: help sync check clean backend-env backend-sync backend-start backend-test backend-lint backend-typecheck evaluation-test evaluation-lint evaluation-typecheck corpus-curate corpus-fetch corpus-check-updates corpus-diff corpus-validate corpus-coverage corpus-approve corpus-export corpus-package corpus-verify-release frontend-sync frontend-start frontend-test frontend-lint frontend-typecheck frontend-build observability-up observability-down observability-status observability-logs

# =============================================================================
# Help
# =============================================================================

help:
	@printf '%s\n' 'E3SM AI Platform commands:' '' \
	  '  sync                          Synchronize all Python and frontend dependencies' \
	  '  check                         Run backend and evaluation checks' \
	  '  clean                         Remove generated files and local caches' '' \
	  'Backend:' \
	  '  backend-env                   Create backend/.env from the example when absent' \
	  '  backend-sync                  Synchronize backend Python dependencies only' \
	  '  backend-start                 Run the FastAPI service with reload' \
	  '  backend-test                  Run backend tests' \
	  '  backend-lint                  Run Ruff on the backend' \
	  '  backend-typecheck             Run ty on the backend' '' \
	  'Frontend:' \
	  '  frontend-sync                 Synchronize frontend dependencies only' \
	  '  frontend-start                Run the Vite development server' \
	  '  frontend-test                 Run frontend tests' \
	  '  frontend-lint                 Run ESLint' \
	  '  frontend-typecheck            Run TypeScript type checks' \
	  '  frontend-build                Build the frontend for production' '' \
	  'Evaluation:' \
	  '  evaluation-test               Run E3SM Assist contract evaluation' \
	  '  evaluation-lint               Run Ruff on evaluation code' \
	  '  evaluation-typecheck          Run ty on evaluation code' '' \
	  'Corpus:' \
	  '  corpus-curate                 Download selected sources and build the local corpus (CACHE_FROM=dir reuses unchanged files)' \
	  '  corpus-fetch [VERSION=x]      Download and verify a full corpus release (default: 0.1.0)' \
	  '  corpus-check-updates          Report upstream updates per source refresh policy (PROPOSE=path writes a candidate scope)' \
	  '  corpus-diff BASELINE=dir      Compare a baseline build with the local build and write changes.json' \
	  '  corpus-validate               Validate the local corpus build offline' \
	  '  corpus-coverage               Benchmark a build (COVERAGE_MODE=lexical|semantic|hybrid|all)' \
	  '  corpus-approve                Record review approval on the verified local build' \
	  '  corpus-export                 Write the build as a runtime corpus for CORPUS_PATH' \
	  '  corpus-package VERSION=x      Write full and runtime archives for an approved corpus build' \
	  '  corpus-verify-release VERSION=x  Check the packaged archives and checksums offline' '' \
	  'Observability:' \
	  '  observability-up              Start the local Collector and Jaeger stack' \
	  '  observability-down            Stop the local observability stack' \
	  '  observability-status          Show local observability stack status' \
	  '  observability-logs            Follow local observability stack logs'

# =============================================================================
# Quality checks
# =============================================================================

sync:
	uv sync --all-packages --all-groups
	$(MAKE) frontend-sync

check: backend-test backend-lint backend-typecheck evaluation-test evaluation-lint evaluation-typecheck

# =============================================================================
# Backend
# =============================================================================

backend-env:
	@if [ -e backend/.env ]; then \
	  printf '%s\n' 'backend/.env already exists; leaving it unchanged.'; \
	else \
	  cp backend/.env.example backend/.env; \
	  printf '%s\n' 'Created backend/.env from backend/.env.example.'; \
	fi

backend-sync:
	uv sync --package e3sm-ai-platform-backend --all-groups

backend-start:
	uv run --all-packages --directory backend uvicorn e3sm_ai_platform.api.app:app --reload

backend-test:
	uv run --all-packages pytest backend/tests

backend-lint:
	uv run --all-packages ruff check backend

backend-typecheck:
	uv run --all-packages ty check backend

# =============================================================================
# Frontend
# =============================================================================

frontend-sync:
	npm --prefix frontend ci

frontend-start:
	npm --prefix frontend run dev

frontend-test:
	npm --prefix frontend test -- --run

frontend-lint:
	npm --prefix frontend run lint

frontend-typecheck:
	npm --prefix frontend run typecheck

frontend-build:
	npm --prefix frontend run build

# =============================================================================
# Evaluation
# =============================================================================

evaluation-test:
	@set -eu; \
	stage=$$(mktemp -d); \
	trap 'rm -rf "$$stage"' EXIT; \
	archive="$$stage/corpus.tar.gz"; \
	curl --fail --silent --show-error --location --retry 2 --max-time 60 \
	  'https://github.com/E3SM-Project/e3sm-ai-platform/releases/download/corpus-v0.1.0/e3sm-docs-corpus-0.1.0-runtime.tar.gz' \
	  -o "$$archive"; \
	printf '%s  %s\n' 'aab08e8a42be6375339d19673da1923fa6381ff0500329780ae7ea532268f5f5' "$$archive" | shasum -a 256 -c -; \
	tar -xOzf "$$archive" e3sm-corpus-0.1.0-runtime/runtime-corpus.json > "$$stage/runtime-corpus.json"; \
	EVALUATION_CORPUS_PATH="$$stage/runtime-corpus.json" \
	  E3SM_ASSIST_EVALUATOR=e3sm_ai_platform.evaluation:evaluate_curated \
	  uv run --all-packages pytest evaluation

evaluation-lint:
	uv run --all-packages ruff check evaluation

evaluation-typecheck:
	uv run --all-packages ty check evaluation

# =============================================================================
# Corpus
# =============================================================================

CORPUS_BUILD ?= corpus/local/corpus
CORPUS_RELEASE ?= corpus/local/release
COVERAGE_MODE ?= lexical
COVERAGE_OUTPUT ?= corpus/local/coverage.json
CORPUS_CLI = uv run --all-packages python backend/scripts/corpus.py

corpus-curate:
	$(CORPUS_CLI) curate corpus/sources.json $(CORPUS_BUILD) --overwrite \
	  $(if $(CACHE_FROM),--cache-from $(CACHE_FROM))

corpus-check-updates:
	$(CORPUS_CLI) check-updates corpus/sources.json --output corpus/local/updates.json \
	  $(if $(PROPOSE),--propose $(PROPOSE))

corpus-diff:
	@test -n "$(BASELINE)" || { printf '%s\n' 'Set BASELINE, e.g. make corpus-diff BASELINE=corpus/local/baseline'; exit 2; }
	$(CORPUS_CLI) diff $(BASELINE) $(CORPUS_BUILD) --scope corpus/sources.json \
	  --output corpus/local/changes.json --markdown corpus/local/changes.md

corpus-fetch: export CORPUS_FETCH_VERSION = $(if $(filter command line,$(origin VERSION)),$(VERSION),0.1.0)
corpus-fetch:
	@set -eu; \
	version="$$CORPUS_FETCH_VERSION"; \
	case "$$version" in \
	  ''|[!a-zA-Z0-9]*|*[!a-zA-Z0-9._-]*|*-[rR][uU][nN][tT][iI][mM][eE]) \
	    printf '%s\n' 'Invalid corpus release VERSION (for example, 0.1.0).' >&2; exit 2 ;; \
	esac; \
	root="e3sm-corpus-$$version"; \
	destination="corpus/local/$$root"; \
	if [ -e "$$destination" ] || [ -L "$$destination" ]; then \
	  printf 'Corpus destination already exists: %s\n' "$$destination" >&2; exit 1; \
	fi; \
	mkdir -p corpus/local; \
	stage=$$(mktemp -d corpus/local/.fetch.XXXXXX); \
	trap 'rm -rf "$$stage"' EXIT; \
	trap 'exit 1' HUP INT TERM; \
	url="https://github.com/E3SM-Project/e3sm-ai-platform/releases/download/corpus-v$$version"; \
	archive="e3sm-docs-corpus-$$version.tar.gz"; \
	for asset in "$$archive" "$$archive.sha256"; do \
	  curl --fail --silent --show-error --location --retry 2 --max-time 60 \
	    "$$url/$$asset" -o "$$stage/$$asset"; \
	done; \
	if ! digest=$$(awk -v name="$$archive" \
	  'NR == 1 && NF == 2 && $$2 == name && length($$1) == 64 && $$1 !~ /[^[:xdigit:]]/ { digest = $$1 } END { if (NR != 1 || !digest) exit 1; print digest }' \
	  "$$stage/$$archive.sha256"); then \
	  printf 'Invalid checksum file for %s\n' "$$archive" >&2; exit 1; \
	fi; \
	printf '%s  %s\n' "$$digest" "$$stage/$$archive" | shasum -a 256 -c -; \
	tar -xzf "$$stage/$$archive" -C "$$stage"; \
	if [ -L "$$stage/$$root" ] || [ ! -f "$$stage/$$root/acquisition.json" ] || \
	   [ ! -f "$$stage/$$root/captured/snapshot.json" ]; then \
	  printf 'Expected a full corpus build in %s\n' "$$root" >&2; exit 1; \
	fi; \
	mv -n "$$stage/$$root" corpus/local/; \
	if [ -d "$$stage/$$root" ]; then \
	  printf 'Corpus destination already exists: %s\n' "$$destination" >&2; exit 1; \
	fi; \
	printf 'make corpus-coverage CORPUS_BUILD=%s COVERAGE_MODE=lexical\n' "$$destination"

corpus-validate:
	$(CORPUS_CLI) validate-sources corpus/sources.json
	$(CORPUS_CLI) verify-build $(CORPUS_BUILD) --scope corpus/sources.json

corpus-coverage:
	$(CORPUS_CLI) coverage "$(CORPUS_BUILD)" corpus/questions.json \
	  --retrieval-mode "$(COVERAGE_MODE)" --output "$(COVERAGE_OUTPUT)" \
	  $(if $(COVERAGE_EMBEDDING_MODEL),--embedding-model "$(COVERAGE_EMBEDDING_MODEL)")

corpus-approve:
	$(CORPUS_CLI) approve $(CORPUS_BUILD) \
	  $(if $(SNAPSHOT_SHA256),--snapshot-sha256 $(SNAPSHOT_SHA256)) \
	  $(if $(ACQUISITION_SHA256),--acquisition-sha256 $(ACQUISITION_SHA256))

corpus-export:
	$(CORPUS_CLI) export $(CORPUS_BUILD) corpus/local/runtime-corpus.json

corpus-package:
	@test -n "$(VERSION)" || { printf '%s\n' 'Set VERSION, e.g. make corpus-package VERSION=0.1.0'; exit 2; }
	$(CORPUS_CLI) package $(CORPUS_BUILD) $(CORPUS_RELEASE) --version $(VERSION)

corpus-verify-release:
	@test -n "$(VERSION)" || { printf '%s\n' 'Set VERSION, e.g. make corpus-verify-release VERSION=0.1.0'; exit 2; }
	$(CORPUS_CLI) verify-release $(CORPUS_RELEASE) --version $(VERSION) \
	  --manifest $(CORPUS_RELEASE)/release-manifest.json

# =============================================================================
# Maintenance
# =============================================================================

clean:
	rm -rf .pytest_cache .ruff_cache .coverage coverage dist
	rm -rf backend/.data backend/.pytest_cache backend/.ruff_cache backend/dist
	rm -rf evaluation/.pytest_cache evaluation/.ruff_cache evaluation/dist
	rm -rf frontend/dist frontend/coverage
	python3 -c "from pathlib import Path; import shutil; [shutil.rmtree(path) for path in Path('.').rglob('__pycache__')]; [path.unlink() for path in Path('.').rglob('*.py[cod]')]"

# =============================================================================
# Observability
# =============================================================================

observability-up:
	docker compose -f deploy/observability/docker-compose.yml up -d --wait

observability-down:
	docker compose -f deploy/observability/docker-compose.yml down

observability-status:
	docker compose -f deploy/observability/docker-compose.yml ps

observability-logs:
	docker compose -f deploy/observability/docker-compose.yml logs -f

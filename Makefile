PY := uv run
LANGS := fr en
COMPOSE := docker compose --env-file .env -f deploy/compose.yaml
LANGFUSE := $(COMPOSE) -f deploy/compose.langfuse.yaml
OTELCOL := docker run --rm -e VAULT_INGEST_TOKEN=x -e LANGFUSE_BASIC_AUTH=x -v $(CURDIR)/collector:/c:ro otel/opentelemetry-collector-contrib:0.166.0 validate
DATASET ?= Hand-Crafted

.PHONY: help install check lint format test lab lab-solution validate env up up-langfuse down e2e eval eval-live shared docs parity preview clean

help:           ## List the targets
	@grep -E '^[a-z0-9-]+:.*##' Makefile | sed -E 's/:.*## /\t/' | expand -t 16

install:        ## Install every dependency
	uv sync --all-extras

lint:           ## Static checks
	$(PY) ruff check .
	$(PY) ruff format --check .

format:         ## Format the code
	$(PY) ruff format .
	$(PY) ruff check --fix .

test:           ## Offline tests (no network, no LLM)
	$(PY) pytest

check: lint test ## What to run before a commit

lab:            ## Run the lab tests on YOUR version (6 failures at first)
	LAB=exercise $(PY) pytest lab

lab-solution:   ## Run the lab tests on the reference solution
	LAB=solution $(PY) pytest lab

validate:       ## Validate the Collector configurations (Docker)
	$(OTELCOL) --config=/c/loadbalancer.yaml
	$(OTELCOL) --config=/c/sampling.yaml
	$(OTELCOL) --config=/c/sampling.yaml --config=/c/langfuse.yaml

env:            ## Create .env with random secrets, once
	@$(PY) python scripts/make_env.py

up: env         ## Start the stack
	$(COMPOSE) up -d --build

up-langfuse: env ## Start the stack with Langfuse (about 3 GB of images)
	$(LANGFUSE) up -d --build

down:           ## Stop everything, keep the data
	$(LANGFUSE) down

e2e:            ## Send 5,000 trajectories and check every store
	$(PY) --env-file .env flightrec e2e --out results/e2e.json

eval:           ## Every free evaluation (downloads Who&When, mock judge)
	$(PY) flightrec bench --out results/bench.json
	$(PY) flightrec sampling --out results/sampling.json
	$(PY) flightrec replay-demo --out results/replay_demo.json
	$(PY) flightrec rules --dataset fixture --out results/rules_fixture.json
	$(PY) flightrec rules --dataset Hand-Crafted --out results/rules_hand_crafted.json
	$(PY) flightrec rules --dataset Algorithm-Generated --out results/rules_algorithm_generated.json
	$(PY) flightrec localize --price-in 0.40 --out results/localize_fixture_mock.json

eval-live:      ## Localizers with a REAL model, costs money (LLM_MODEL, OPENAI_API_KEY)
	$(PY) flightrec localize --live --dataset $(DATASET) --out results/localize_$(DATASET)_live.json

shared:
	@for l in $(LANGS); do mkdir -p src/$$l/shared && cp -r src/shared/* src/$$l/shared/; done

docs: shared    ## Execute and render both sites, check parity, assemble _site/
	for l in $(LANGS); do QUARTO_PYTHON=$(CURDIR)/.venv/bin/python quarto render src/$$l || exit 1; done
	$(MAKE) parity
	rm -rf _site && mkdir _site && cp -r fr en _site/ && cp src/shared/root-index.html _site/index.html && touch _site/.nojekyll

parity:         ## Every FR page has an EN twin, and the reverse
	$(PY) python scripts/check_parity.py

preview:        ## Serve the built site on http://localhost:8010
	cd _site && python3 -m http.server 8010 --bind 127.0.0.1

clean:
	rm -rf fr en _site src/fr/shared src/en/shared src/*/.quarto

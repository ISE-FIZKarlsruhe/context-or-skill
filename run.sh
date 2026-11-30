#!/usr/bin/env bash
# run.sh — one-shot setup and smoke test of the service (Docker)
# Usage: bash run.sh
set -uo pipefail

# ── 0. Config ────────────────────────────────────────────────────────────────
# Copy the example env file if .env doesn't exist yet
if [ ! -f .env ]; then
  cp .env.example .env
  echo "[setup] Created .env from .env.example — edit it before continuing."
fi

# Load .env so model names, provider, etc. are available to this script
set -a
# shellcheck disable=SC1091
source .env
set +a

# ── 1. Start Docker services ─────────────────────────────────────────────────
# --build: an image from an earlier version lacks the embedder (sentence-transformers)
echo "[docker] Building and starting services…"
docker compose up --build -d

# ── 2. Wait for Ollama to be healthy and pull the model ──────────────────────
# (Skipped if LLM_PROVIDER is not ollama)
LLM_PROVIDER="${LLM_PROVIDER:-ollama}"

if [ "$LLM_PROVIDER" = "ollama" ]; then
  echo "[ollama] Waiting for Ollama to be ready…"
  for i in $(seq 1 30); do
    if curl -sf http://localhost:11434/api/tags > /dev/null 2>&1; then
      echo "[ollama] Ready."
      break
    fi
    echo "[ollama]   attempt $i/30 — sleeping 5s…"
    sleep 5
  done

  GEN_MODEL="${GEN_MODEL:-qwen3.5:27b}"
  echo "[ollama] Pulling generation model: $GEN_MODEL"
  docker compose exec ollama ollama pull "$GEN_MODEL"

  # the evaluated embedder is local (sentence-transformers); an Ollama embedder only if chosen
  if [ "${EMBED_PROVIDER:-local}" = "ollama" ]; then
    echo "[ollama] Pulling embedding model: ${EMBED_MODEL:-nomic-embed-text}"
    docker compose exec ollama ollama pull "${EMBED_MODEL:-nomic-embed-text}"
  fi
fi

# ── 3. Wait for the API ──────────────────────────────────────────────────────
echo "[api] Waiting for API to be ready…"
for i in $(seq 1 20); do
  if curl -sf http://localhost:8000/health > /dev/null 2>&1; then
    echo "[api] Ready."
    break
  fi
  echo "[api]   attempt $i/20 — sleeping 3s…"
  sleep 3
done

# ── 4. Build the retrieval indexes inside the running container ──────────────
# the ontology elements from the graphs the endpoint serves, and the service's index of the
# 22 published SPARQL queries (data/service/index), as evaluated
echo "[api] Building the retrieval indexes…"
docker compose exec -T api bash scripts/rebuild_indexes.sh
curl -s http://localhost:8000/health | python3 -m json.tool 2>/dev/null || true

# ── 5. Smoke-test ────────────────────────────────────────────────────────────
# S2 (SPARQL query examples): one LLM call. The first inference can be slow (model load).
echo "[test] Smoke-test /ask with config S2 (may take 60–120 s on first run)…"
SMOKE=$(curl -s --max-time 300 -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{
    "question": "Which organizations are in the graph and what are their ROR IDs?",
    "config": "S2",
    "execute": false
  }' 2>&1) || true
echo "$SMOKE" | python3 -m json.tool 2>/dev/null || echo "$SMOKE"

echo ""
echo "════════════════════════════════════════════════════════"
echo " Services running:"
echo "   API (REST + Swagger UI) → http://localhost:8000/docs"
echo "   Docs (MkDocs)           → http://localhost:8001"
if [ "$LLM_PROVIDER" = "ollama" ]; then
  echo "   Ollama                  → http://localhost:11434"
fi
echo ""
echo " MCP server (for Claude Code / Claude Desktop):"
echo "   docker compose exec -T api python -m app.mcp_server"
echo ""
echo " To switch LLM provider, set LLM_PROVIDER in .env:"
echo "   ollama | openai | gemini | anthropic | huggingface"
echo "════════════════════════════════════════════════════════"

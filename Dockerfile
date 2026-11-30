FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # the embedder model (all-mpnet-base-v2) is downloaded once into a volume (docker-compose.yml)
    HF_HOME=/app/data/hf_cache \
    # the evaluated settings as the service's defaults (app/service_profile.py); a value set in
    # .env wins, and SERVICE_PROFILE=off there keeps the library defaults
    SERVICE_PROFILE=evaluated

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential curl && rm -rf /var/lib/apt/lists/*

# CPU build of torch for sentence-transformers: the embedder needs no GPU, and the default
# (CUDA) wheels add several GB to the image
RUN pip install --no-cache-dir torch==2.6.0 --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY data ./data
# scripts/rebuild_indexes.sh builds the retrieval indexes inside the container
COPY scripts ./scripts
# the sparql-kg-qa skill: its kgq tool is the endpoint tool of the agents A1 and A2 (app/agent.py)
COPY .claude/skills ./.claude/skills
COPY README.md .

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

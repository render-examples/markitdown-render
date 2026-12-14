# MarkItDown on Render: an authenticated HTTP API and remote MCP server.
# To upgrade, change the pins in requirements.txt, commit, and redeploy.
FROM python:3.13-slim-trixie

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ORT_DISABLE_TELEMETRY=1 \
    EXIFTOOL_PATH=/usr/bin/exiftool

# exiftool adds image and media metadata to the Markdown output.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libimage-exiftool-perl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY server.py .

USER nobody
CMD ["sh", "-c", "exec uvicorn server:app --host 0.0.0.0 --port ${PORT:-10000} --no-server-header"]

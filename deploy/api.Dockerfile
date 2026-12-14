# The FastAPI app (api/main.py) as a container image. docker-compose.yml builds it with the
# repo root as the build context, so the paths below are relative to the repo root.

# Python 3.11, the version the API was built and tested with (.venv on the Windows machine).
FROM python:3.11-slim-bookworm

# No .pyc files in the image; print logs straight away instead of buffering them.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install packages first: Docker caches this layer, so editing api/ doesn't reinstall them.
COPY deploy/api-requirements.txt .
RUN pip install --no-cache-dir -r api-requirements.txt

COPY api/ api/

# Run as an ordinary user, not root.
RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000

# Caddy strips /api before forwarding, and --root-path /api tells FastAPI it lives there, so
# the interactive docs at /api/docs load /api/openapi.json. --proxy-headers trusts Caddy's
# X-Forwarded-* headers; only Caddy can reach this port.
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--root-path", "/api", "--proxy-headers", "--forwarded-allow-ips", "*"]

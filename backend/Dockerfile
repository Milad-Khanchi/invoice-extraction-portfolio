FROM python:3.12-slim-bookworm AS dependencies
WORKDIR /app
RUN pip install --no-cache-dir uv==0.11.22
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-python-downloads

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates poppler-utils tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 invoice \
    && install -d -o invoice -m 700 /data/originals
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app/src PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 INVOICE_STORAGE_DIR=/data/originals
COPY --from=dependencies /app/.venv ./.venv
COPY alembic.ini ./
COPY migrations ./migrations
COPY src ./src
USER invoice
RUN python -c "from invoices.api.main import app" && tesseract --list-langs | grep -qx eng && pdfinfo -v
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=5 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health/ready', timeout=4)"]
CMD ["uvicorn", "invoices.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

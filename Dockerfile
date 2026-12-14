FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY config/ ./config/
COPY watchkeeper/ ./watchkeeper/
COPY scripts/ ./scripts/
COPY static/ ./static/
COPY data/ ./data/

RUN python -m scripts.build_seed

EXPOSE 8000

CMD ["sh", "-c", "uvicorn watchkeeper.api:app --host 0.0.0.0 --port ${PORT:-8000}"]

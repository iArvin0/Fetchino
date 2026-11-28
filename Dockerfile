FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/app/data
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates nodejs \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home fetchino
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY fetchino ./fetchino
RUN pip install --no-cache-dir . \
    && mkdir -p /app/data && chown -R fetchino:fetchino /app/data
USER fetchino
VOLUME ["/app/data"]
CMD ["python", "-m", "fetchino.main"]

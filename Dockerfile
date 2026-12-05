# BLUEPRINT: targets src/voxguard (not yet implemented). Backend image for api, worker and migrate services.
FROM python:3.12.8-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY alembic.ini ./
COPY migrations ./migrations
COPY src ./src
COPY data ./data
COPY scripts ./scripts
COPY tests ./tests
ENV PYTHONPATH=/app/src
RUN useradd --system --uid 10001 voxguard && chown -R voxguard /app
USER voxguard
EXPOSE 8000
CMD ["uvicorn", "voxguard.main:app", "--host", "0.0.0.0", "--port", "8000"]

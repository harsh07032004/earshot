# One image, two Cloud Run services: APP=earshot.api:app or APP=earshot.worker:app
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 APP=earshot.api:app PORT=8080
WORKDIR /srv/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/earshot ./earshot
COPY pipelines /srv/pipelines
RUN useradd --no-create-home --uid 10001 app
USER app
CMD exec uvicorn "$APP" --host 0.0.0.0 --port "$PORT"

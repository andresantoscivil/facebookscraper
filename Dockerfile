FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

COPY config ./config

VOLUME ["/app/data", "/app/exports"]
EXPOSE 8000

# Secrets come from the environment (docker run --env-file .env ...).
CMD ["scout", "api", "--host", "0.0.0.0", "--port", "8000"]

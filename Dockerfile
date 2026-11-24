FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

WORKDIR /data
EXPOSE 8000
CMD ["idler", "hub", "-c", "/data/idler.yaml"]

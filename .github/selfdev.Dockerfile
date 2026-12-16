# Контекст сборки содержит только requirements.txt из запущенной версии Веги.
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends git fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
USER 65534:65534
ENV HOME=/tmp TZ=Europe/Moscow PYTHONDONTWRITEBYTECODE=1
WORKDIR /work

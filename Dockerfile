FROM python:3.11-slim AS builder

WORKDIR /build
COPY requirements.txt .
# pip 25.1+ can resume a download that stalls halfway; the version in the base image cannot
RUN --mount=type=cache,target=/root/.cache/pip pip install --retries 10 pip==26.3.1
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --require-hashes --timeout 30 --retries 10 --resume-retries 50 --prefix=/install -r requirements.txt

FROM python:3.11-slim

RUN useradd --uid 10001 --create-home sma && install -d -o sma -g sma /data
WORKDIR /app
COPY --from=builder /install /usr/local
COPY . .

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 SMA_DATA_DIR=/data
USER 10001
VOLUME /data
ENTRYPOINT ["python", "main.py"]
CMD ["chat"]

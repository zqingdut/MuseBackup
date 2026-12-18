FROM python:3.12-alpine

WORKDIR /app
COPY musebackup/ /app/musebackup/
COPY scripts/muse_sync.py /app/scripts/muse_sync.py
COPY web/ /app/web/
COPY musebackup.py /app/musebackup.py

ENV MUSEBACKUP_HOST=0.0.0.0
ENV MUSEBACKUP_PORT=7332
ENV MUSEBACKUP_VAULT=/data/vault

VOLUME ["/data/vault"]
EXPOSE 7332

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7332/health', timeout=3)" || exit 1

CMD ["python3", "musebackup.py", "serve", "--host", "0.0.0.0", "--port", "7332", "--vault", "/data/vault"]

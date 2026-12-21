FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CW_HOME=/data \
    PORT=8765
WORKDIR /app
# The image runs the packaged HTTP hub. Native hooks and the optional Codex socket stay on the device.
RUN mkdir -p /data && chown 10001:10001 /data && chmod 700 /data
COPY app.py manage.py cyberctl cyber-sync LICENSE THIRD_PARTY_NOTICES.md ./
COPY cw/ ./cw/
COPY extensions/ ./extensions/
COPY examples/ ./examples/
COPY static/ ./static/
USER 10001:10001
EXPOSE 8765
HEALTHCHECK --interval=20s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/healthz',timeout=3).read()"]
CMD ["python", "app.py", "--host", "0.0.0.0"]

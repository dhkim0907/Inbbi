FROM mcr.microsoft.com/playwright/python:v1.63.0-resolute

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/home/inbbi \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
WORKDIR /app
# Upstream creates pwuser but does not guarantee its UID. Reuse/create UID 1000.
RUN getent group 1000 >/dev/null || groupadd --gid 1000 inbbi
RUN getent passwd 1000 >/dev/null || useradd --uid 1000 --gid 1000 --no-create-home inbbi
RUN mkdir -p /home/inbbi && chown 1000:1000 /home/inbbi
COPY server/requirements.lock.txt /app/server/requirements.lock.txt
RUN python -m pip install --no-cache-dir -r /app/server/requirements.lock.txt \
    && python -c "from importlib.metadata import version; assert version('playwright') == '1.63.0'"
COPY server/inbbi_server/ /app/server/inbbi_server/
USER 1000:1000
EXPOSE 8766
ENTRYPOINT ["python", "-m", "server.inbbi_server.main"]
CMD ["--config", "/run/secrets/server_config", "--port", "8766"]

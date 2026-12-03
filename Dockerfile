# SaisPress Studio on a server (VPS, Render, Railway, Fly...). Needs 2 GB RAM or more (upscale + ffmpeg).
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libraqm0 libfribidi0 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY studio ./studio
COPY vendor ./vendor
ENV HOST=0.0.0.0 PORT=8765 STUDIO_ONLINE=1 PYTHONUNBUFFERED=1
EXPOSE 8765
# Settings (GEMINI_API_KEY, BOT_PUBLISH_SECRET, STUDIO_PASSWORD...) come from the host's environment variables.
CMD ["python", "-m", "studio.app"]

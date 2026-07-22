# Placeholder Dockerfile for med-integration-301 (dialogue app).
# Build context should be the repository root.
FROM nvidia/cuda:12.1.0-runtime-ubuntu22.04

WORKDIR /app
COPY apps/dialogue/backend/requirements.txt /app/apps/dialogue/requirements.txt
# RUN pip install -r /app/apps/dialogue/requirements.txt

COPY apps/dialogue /app/apps/dialogue
COPY shared /app/shared
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 8000 5173
ENTRYPOINT ["/entrypoint.sh"]

# Mem0 OSS behind a small REST surface, so the Windows agent never loads its native stack.
#
# Pinned on purpose: the versions here are the ones the integration evidence was produced
# with, and an unpinned image would quietly re-answer questions the tests already settled.
FROM python:3.12-slim

# Runs as a non-root user. The service holds an OpenAI key in its environment and writes
# a vector store; neither needs root, and a container that does not need it should not
# have it.
RUN useradd --create-home --uid 10001 mem0
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
RUN mkdir -p /data && chown -R mem0:mem0 /data /app
USER mem0

EXPOSE 8077
# One worker: Mem0 keeps an on-disk Qdrant in process, and a second worker would open the
# same path twice.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8077", "--workers", "1"]

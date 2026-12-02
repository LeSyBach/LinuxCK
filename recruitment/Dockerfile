FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY worker/requirements.txt worker/requirements.txt
COPY distributed/requirements.txt distributed/requirements.txt
RUN pip install --no-cache-dir -r distributed/requirements.txt \
    && useradd -u 10001 -m linuxck && install -d -o linuxck /data
COPY worker/models.py worker/models.py
COPY distributed/broker.py distributed/broker.py
COPY recruitment/*.py /app/recruitment/
USER linuxck

FROM runtime AS server
ENV JOBS_INSTALL_ROLE=server
COPY recruitment/admin/ /app/recruitment/admin/
COPY recruitment/server.compose.yml /opt/linuxck-jobs/compose.yaml
COPY recruitment/server.ai.compose.yml /opt/linuxck-jobs/compose.ai.yaml
COPY recruitment/server.env.example /opt/linuxck-jobs/example.env
CMD ["python", "-m", "recruitment.server"]

FROM runtime AS worker
ENV JOBS_INSTALL_ROLE=worker
COPY recruitment/worker.compose.yml /opt/linuxck-jobs/compose.yaml
COPY recruitment/worker.ai.compose.yml /opt/linuxck-jobs/compose.ai.yaml
COPY recruitment/worker.env.example /opt/linuxck-jobs/example.env
CMD ["python", "-m", "recruitment.worker"]

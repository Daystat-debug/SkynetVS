FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /app
COPY modules/runtime_observation_trace.py modules/
COPY modules/diagnostic_sync/__init__.py modules/diagnostic_sync/schema.py modules/diagnostic_sync/
COPY server/diagnostic_sync/receiver.py .
RUN mkdir /store && chown 65534:65534 /store
USER 65534:65534
CMD ["python", "-B", "receiver.py"]

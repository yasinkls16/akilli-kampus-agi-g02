ARG PYTHON_IMAGE=python:3.12.7-slim-bookworm
FROM ${PYTHON_IMAGE}
WORKDIR /app
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl iproute2 iputils-ping netcat-openbsd \
 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY mqtt_common.py collector.py sensor.py mqtt_probe.py .
CMD ["python", "-u", "collector.py"]

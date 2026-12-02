FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    iproute2 \
    netcat-openbsd \
    procps \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --system --create-home webapp
WORKDIR /opt/webapp

COPY app/requirements.txt /opt/webapp/requirements.txt
RUN pip install --no-cache-dir -r /opt/webapp/requirements.txt

COPY app /opt/webapp/app
COPY scripts/verify_health.sh /usr/local/bin/verify_health.sh
RUN chmod 0755 /usr/local/bin/verify_health.sh && chown -R webapp:webapp /opt/webapp

USER webapp
EXPOSE 5000

CMD ["gunicorn", "--workers", "2", "--threads", "2", "--bind", "0.0.0.0:5000", "--access-logfile", "-", "--error-logfile", "-", "app.wsgi:app"]

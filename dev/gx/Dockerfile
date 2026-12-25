FROM python:3.14-slim-trixie

RUN apt-get update && apt-get install -y --no-install-recommends mosquitto openssl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /lab
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py dashboard.html pytest.ini dev/gx/
COPY tests/*.py dev/gx/tests/
USER mosquitto
CMD ["python", "-u", "-m", "dev.gx.lab", "--compose"]

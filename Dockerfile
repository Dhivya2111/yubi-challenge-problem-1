FROM python:3.12.11-slim-bookworm@sha256:519591d6871b7bc437060736b9f7456b8731f1499a57e22e6c285135ae657bf7

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && python -m pip check

COPY src/ src/
COPY sample_data/ sample_data/
COPY tests/ tests/
COPY benchmarks/ benchmarks/

USER 65534:65534
CMD ["python", "-m", "src.main", "sample_data/portfolio.json", "--format", "summary"]

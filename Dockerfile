FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Jakarta

WORKDIR /app

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --create-home --shell /usr/sbin/nologin app

COPY main.py web.py replace_pdf_logo.py ./
COPY logo.jpg logo-turnitin.svg logo-ithenticate.svg ./
COPY assets/ ./assets/
COPY templates/ ./templates/

USER app
EXPOSE 8000

CMD ["python", "web.py", "--host", "0.0.0.0", "--port", "8000"]

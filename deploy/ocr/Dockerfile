FROM python:3.14-slim
WORKDIR /srv/ocr
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-pil poppler-utils tesseract-ocr tesseract-ocr-chi-sim tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
ENV OMP_THREAD_LIMIT=2
COPY server.py ./
USER 10001:10001
CMD ["/usr/bin/python3", "-I", "-B", "server.py"]

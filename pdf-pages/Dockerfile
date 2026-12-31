# File reader for the ops connector: PyMuPDF, LibreOffice, pandoc, 7zip, unar and the Office libraries. Look-only service.
# Big image (about 1.5 to 2 GB, mostly LibreOffice); the first build takes a few minutes.
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
      libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui \
      pandoc 7zip unar fonts-dejavu fonts-liberation fonts-liberation2 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /srv/requirements.txt
RUN pip install --no-cache-dir -r /srv/requirements.txt
COPY server.py /srv/server.py
EXPOSE 8090
CMD ["python", "/srv/server.py"]

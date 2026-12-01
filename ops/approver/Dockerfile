FROM python:3.13-slim
RUN useradd -r -u 10002 approver && mkdir /data && chown approver /data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py .
USER approver
VOLUME /data
CMD ["python", "-u", "server.py"]

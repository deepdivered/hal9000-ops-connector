FROM python:3.13-slim
RUN useradd -r -u 10001 ops
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py docker_api.py ./
USER ops
EXPOSE 8000
CMD ["python", "server.py"]

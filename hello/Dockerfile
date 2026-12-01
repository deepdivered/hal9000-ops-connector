FROM python:3.13-slim
RUN useradd -r -u 10001 hello
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py .
USER hello
EXPOSE 8000
CMD ["python", "server.py"]

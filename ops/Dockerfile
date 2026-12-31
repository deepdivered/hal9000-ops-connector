FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client && rm -rf /var/lib/apt/lists/*
RUN useradd -r -u 10001 ops
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py docker_api.py shell.py browser.py browser_control.py pool_files.py pool_outside.py harvest_tools.py screen_tools.py claude_code_tools.py pdf_tools.py ./
USER ops
EXPOSE 8000
CMD ["python", "server.py"]

FROM hal9000-chromium:chrome
USER root
RUN apt-get update && apt-get install -y --no-install-recommends tigervnc-standalone-server && rm -rf /var/lib/apt/lists/*

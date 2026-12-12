FROM debian:bookworm-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    wget xvfb x11vnc openbox xdotool python3 python3-pil python3-tk python3-xlib x11-utils gnupg procps ca-certificates \
    fonts-liberation fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*
RUN wget -q -O /tmp/c.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y /tmp/c.deb && rm -rf /tmp/c.deb /var/lib/apt/lists/*
COPY start.sh /start.sh
COPY panel.py /panel.py
COPY scrolld.py /scrolld.py
COPY slowscroll /slowscroll
RUN chmod +x /start.sh
ENTRYPOINT ["/start.sh"]

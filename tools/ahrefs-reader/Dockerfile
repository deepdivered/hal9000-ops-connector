# Weekly Ahrefs reader. Built FROM the connector image (it ships browser.py/browser_control.py and httpx/websockets).
# Build the connector first:  docker build -t ${SERVER_NAME}-ops-connector:local ../../ops   then:
#   docker build --build-arg BASE=${SERVER_NAME}-ops-connector:local -t ${SERVER_NAME}-ahrefs-reader:local .
# Needs the owner's Ahrefs account signed in inside the HAL browser (the owner signs in; Claude never types the password).
ARG BASE=hal9000-ops-connector:local
FROM ${BASE}
COPY reader.py /app/reader.py
CMD ["python", "/app/reader.py"]

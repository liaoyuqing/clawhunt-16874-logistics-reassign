# Fixed, offline-at-test-time runtime for the RelayShift task.
FROM python:3.11.9-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# git is only needed by the grader to apply candidate patches.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /task
COPY . /task

# Smoke-check the environment at build time (no network required by the tests).
RUN python tools/grade.py --quick > /tmp/build-quick.log && tail -n 20 /tmp/build-quick.log

CMD ["python", "tools/grade.py", "--quick"]

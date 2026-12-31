FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends openssl && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir robotframework==7.5.1 \
    && useradd --uid 1000 --create-home robot
WORKDIR /tests
COPY library ./library
COPY suites ./suites
USER robot
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
CMD ["sh", "-c", "exec robot --include \"$E2E\" --pythonpath library --outputdir /results --consolewidth 100 suites"]

FROM python:3.13-slim-trixie
COPY docker/search-requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt \
    && useradd --uid 1000 --no-create-home search
USER search
ENV PYTHONUNBUFFERED=1
CMD ["duckduckgo-mcp-server", "--transport", "streamable-http", "--host", "0.0.0.0", "--port", "8000"]

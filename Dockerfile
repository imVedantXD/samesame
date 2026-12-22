# SameSame in one command, with nothing installed but Docker:
#
#     docker build -t samesame .
#     docker run --rm -p 8000:8000 samesame            then open http://localhost:8000
#     docker run --rm samesame python -m pytest tests -q -p no:cacheprovider       the tests
#
# The image holds Python for the service and the Go toolchain for the ranker, so the demo
# header shows "Ranker: Go" and the test that compares Go with Python runs as well.

FROM golang:1.24-alpine AS go

FROM python:3.13-slim
COPY --from=go /usr/local/go /usr/local/go
ENV PATH="/usr/local/go/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

# The service runs as an ordinary user and writes only inside /app.
RUN useradd --create-home app && install -d -o app -g app /app
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=app:app . .
USER app
# Compile the ranker once here, so that the start does not wait for the compiler.
RUN mkdir -p bin && cd ranker && go build -o ../bin/samesame-ranker . && go vet ./...

EXPOSE 8000
# `docker stop` then ends the service the way Ctrl+C does, also while it is still starting.
STOPSIGNAL SIGINT
HEALTHCHECK --interval=10s --timeout=3s --start-period=40s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/healthz', timeout=2)"
CMD ["python", "run.py", "--host", "0.0.0.0"]

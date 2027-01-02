FROM python:3.12-slim

# Not root: whoever breaks into the API or an agent gets an account that owns nothing outside /app.
# On a Linux server, APP_UID must be the id of the user that owns the repo's folder (`id -u`).
ARG APP_UID=1000
RUN useradd --create-home --uid "$APP_UID" app
WORKDIR /app
RUN chown app:app /app

# Project uses uv (pyproject.toml + uv.lock), not raw pip/requirements.txt
COPY --from=ghcr.io/astral-sh/uv:0.12.8 /uv /uvx /usr/local/bin/
USER app

# Install deps first so this layer caches independently of app code changes
COPY --chown=app:app pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Sentence tokenizer used by the RFP readability metrics
RUN uv run --no-sync python -m nltk.downloader -d /home/app/nltk_data punkt_tab

COPY --chown=app:app . .
RUN uv sync --frozen --no-dev

EXPOSE 8000

# Open event streams never end by themselves: without the timeout, a reload would wait for them forever.
# Development. docker-compose.prod.yml replaces it with one that doesn't reload.
CMD ["uv", "run", "--frozen", "--no-dev", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--timeout-graceful-shutdown", "3"]

FROM python:3.12-slim

WORKDIR /app

# Project uses uv (pyproject.toml + uv.lock), not raw pip/requirements.txt
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

# Install deps first so this layer caches independently of app code changes
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

# Sentence tokenizer used by the RFP readability metrics
RUN uv run --no-sync python -m nltk.downloader -d /usr/local/share/nltk_data punkt_tab

COPY . .
RUN uv sync --frozen

EXPOSE 8000

# Open event streams never end by themselves: without the timeout, a reload would wait for them forever.
CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--timeout-graceful-shutdown", "3"]

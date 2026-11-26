FROM python:3.14-slim

# Database type (postgres, mysql, or sqlite)
ARG DATABASE_TYPE=sqlite
ENV UV_SYSTEM_PYTHON=1
ENV UV_PROJECT_ENVIRONMENT=/usr/local

RUN apt-get update && \
  rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY app app
RUN mkdir -p data
COPY images images

RUN uv sync --group ${DATABASE_TYPE} --no-dev --frozen

# Migrate the database schema first, then start the bot.
CMD ["sh", "-c", "python3 -m app.migrate && exec python3 app/__main__.py"]

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HIVEMIND_HEADLESS=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY prompts ./prompts

# data/incoming holds the raw body of every request, so the agent must be able to
# write it: /app itself stays root-owned, which is why the directory is made here
# rather than left to the first request, which would fail with a permission error.
RUN useradd --create-home agent \
    && mkdir -p .secrets data/incoming \
    && chown -R agent .secrets data
USER agent

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

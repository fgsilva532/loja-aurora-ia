# API image: the program and everything it needs. The same image goes to staging and to production.
# The keys do not go in here. Each environment receives its own when the container is created.
FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# The libraries come before the code: while they do not change, Docker reuses this part.
COPY requirements.txt .
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt

COPY store_ai store_ai
COPY documents documents
COPY ontology ontology
COPY prompts prompts
COPY evaluation evaluation

# Fictional data and trained models. The volume of a new environment starts with a copy of /app/data.
RUN python -m store_ai.sample_data && python -m store_ai.churn_risk && python -m store_ai.sales_forecast \
 && useradd --uid 10001 --no-create-home store && chown -R store data

# No administrator powers: a flaw in the API does not give control of the container.
USER store
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=180s --start-interval=2s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
CMD ["python", "-m", "uvicorn", "store_ai.api:app", "--host", "0.0.0.0", "--port", "8000"]

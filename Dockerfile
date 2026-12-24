# Imagem da API: o programa e tudo de que ele precisa. A mesma imagem vai para a homologação e para a produção.
# As chaves não entram aqui. Cada ambiente recebe as suas quando o contêiner é criado.
FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# As bibliotecas vêm antes do código: enquanto elas não mudam, o Docker reaproveita esta parte.
COPY requirements.txt .
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt

COPY store_ai store_ai
COPY documentos documentos
COPY ontologia ontologia
COPY prompts prompts
COPY avaliacao avaliacao

# Dados fictícios e modelos treinados. O volume de um ambiente novo começa com uma cópia de /app/dados.
RUN python -m store_ai.sample_data && python -m store_ai.churn_risk && python -m store_ai.sales_forecast \
 && useradd --uid 10001 --no-create-home loja && chown -R loja dados

# Sem poderes de administrador: uma falha na API não dá controle do contêiner.
USER loja
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=180s --start-interval=2s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
CMD ["python", "-m", "uvicorn", "store_ai.api:app", "--host", "0.0.0.0", "--port", "8000"]

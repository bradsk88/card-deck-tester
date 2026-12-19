FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml ./
COPY card_deck_tester/ ./card_deck_tester/
RUN pip install --no-cache-dir .

# Game plugins: every folder in plugins/ is pip-installed
COPY plugins/ ./plugins/
RUN for p in plugins/*/; do [ -f "$p/pyproject.toml" ] && pip install --no-cache-dir --no-deps "$p" || true; done

ENV DATA_DIR=/data
EXPOSE 8081
VOLUME ["/data"]

CMD ["uvicorn", "card_deck_tester.main:app", "--host", "0.0.0.0", "--port", "8081"]

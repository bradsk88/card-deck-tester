FROM python:3.13-slim

WORKDIR /app

# Dependencies first, read from pyproject.toml, so code changes reuse this cached layer
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" > /tmp/requirements.txt \
 && pip install --no-cache-dir -r /tmp/requirements.txt setuptools

COPY card_deck_tester/ ./card_deck_tester/
RUN pip install --no-cache-dir --no-deps --no-build-isolation .

# Game plugins: every folder in plugins/ with a pyproject.toml is pip-installed; a failed install fails the build
COPY plugins/ ./plugins/
RUN for p in plugins/*/; do \
      if [ -f "$p/pyproject.toml" ]; then pip install --no-cache-dir --no-deps "$p" || exit 1; fi; \
    done

# Which commit each repo is on (only .git's HEAD and refs come in, see .dockerignore), kept for bug reports
COPY .git/ ./.git/
RUN python -m card_deck_tester.build /app > /app/VERSION && cat /app/VERSION && rm -rf .git plugins/*/.git
ENV VERSION_FILE=/app/VERSION

ENV DATA_DIR=/data
EXPOSE 8081
VOLUME ["/data"]

CMD ["uvicorn", "card_deck_tester.main:app", "--host", "0.0.0.0", "--port", "8081"]

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CANTELL_DATA_DIR=/var/lib/cantell-dox

RUN groupadd --system --gid 10001 dox \
    && useradd --system --uid 10001 --gid dox --no-create-home dox \
    && install -d -o dox -g dox -m 0700 /var/lib/cantell-dox

WORKDIR /app
COPY requirements.txt ./
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN pip install --no-cache-dir -r requirements.txt && python -m playwright install --with-deps chromium && chmod -R a+rX /ms-playwright
COPY --from=ca4b46d5e117acr.azurecr.io/dox-data:dgr68-3970c268495a /dgr68-delta.json ./
COPY list-layout.xlsx sea_text.py public_list.py list-extra.json.gz sea-cards.json.gz sea-provisions.json.gz ./
COPY tracking.py server.py billing.py payments.py uniconta_integration.py server_render.py pdf-pagination.js catalog-2027.json catalog-da-draft.json imdg-defaults.json imdg-segregation.json imdg-supplement.json liquids.json packaging.json ./
COPY public ./public
COPY licenses ./licenses

USER dox
EXPOSE 8000
ENTRYPOINT ["python", "server.py"]
CMD ["--bind", "0.0.0.0", "--origin", "http://127.0.0.1:8000"]

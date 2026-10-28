FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Seoul
WORKDIR /app

COPY requirements.txt requirements-deploy.txt ./
RUN pip install --no-cache-dir -r requirements-deploy.txt

COPY nongboard ./nongboard
COPY app ./app
COPY assets ./assets
COPY scripts ./scripts
COPY .streamlit ./.streamlit
COPY data/panel ./seed/panel
COPY docker/entrypoint.sh /entrypoint.sh

RUN useradd --create-home --uid 1000 nong && mkdir -p /app/data && chown -R nong /app/data
USER nong
VOLUME /app/data
ENTRYPOINT ["/entrypoint.sh"]
CMD ["uvicorn", "nongboard.api:app", "--host", "0.0.0.0", "--port", "8000"]

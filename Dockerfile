# Built on the official GDAL image: GDAL 3.11 with Python bindings, NumPy,
# PROJ, GEOS, and the GRIB, COG, GPKG, and ESRIJSON drivers.
FROM ghcr.io/osgeo/gdal:ubuntu-small-3.11.0 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3-venv \
    && rm -rf /var/lib/apt/lists/*

# --system-site-packages: reuse the image's GDAL bindings and the NumPy they
# were compiled against, instead of pip-installing a mismatched pair.
RUN python3 -m venv --system-site-packages /opt/venv

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app


# `docker compose run --rm test` runs the whole suite, GDAL and PostGIS tests included.
FROM base AS test
COPY requirements-dev.txt pytest.ini ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests ./tests
CMD ["pytest"]


FROM base AS runtime
RUN useradd --create-home appuser && mkdir -p /data && chown appuser /data
USER appuser
ENV DATA_DIR=/data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

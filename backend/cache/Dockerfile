# Candidate only: build with linux/amd64 and exact checked snapshot files.
FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir osmium==4.4.0
COPY cache_api.py gtfs_cache.py osm_places.py public_api.py /app/
COPY --chmod=0444 data/gtfs.sqlite data/osm.sqlite /app/data/
USER 65532:65532
ENV PYTHONDONTWRITEBYTECODE=1
EXPOSE 10000
CMD ["python", "-B", "public_api.py", "/app/data/gtfs.sqlite", "/app/data/osm.sqlite", "--host", "0.0.0.0", "--concurrency", "4"]

# Postgres 17 with pgvector (vector search) and Apache AGE (graph queries in Cypher).
# AGE comes from the PostgreSQL project's own apt repository, already set up in the base image.
FROM pgvector/pgvector:pg17
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-17-age=1.7.0~rc0-1.pgdg13+2 \
 && rm -rf /var/lib/apt/lists/*
# loaded at start, so every session (and the non-superuser request role) can call ag_catalog.cypher
CMD ["postgres", "-c", "shared_preload_libraries=age"]

# ADR-0002: Published API package in the local Compose stack

Status: accepted for local development.

The local stack installs the published, pinned `repolens-api` package with pip instead of requiring
a sibling source checkout. PostgreSQL remains owned by the API; the worker does not gain a database
or import API internals during normal processing.

The current API wheel does not contain its Alembic migration files. To keep the demonstration
self-contained, the local API container creates tables from SQLAlchemy metadata before starting
Uvicorn. This is explicitly not a production migration strategy. Production deployments must use
versioned migrations distributed and operated by RepoLens API.

Project and ingestion-token creation happen through public API endpoints. The bootstrap script
passes the captured credentials to the worker through environment variables and stores a local
copy in an ignored, mode-restricted file. Tokens never enter queue messages.

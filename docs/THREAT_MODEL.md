# Threat model

Assets are the worker host, API credentials, job integrity, and repository-derived results.
Relevant attackers include a malicious job sender, a malicious public repository, and a hostile
network endpoint.

Controls: strict HTTPS GitHub allow-list; no credentials, IP literals, query strings or unsafe
ports; result-client redirects disabled; structured subprocess arguments with `shell=False`;
shallow clone, timeout and checkout resource limits; no repository code execution/import;
temporary-directory cleanup in a context manager; non-root/read-only container; logs contain only
job IDs and metadata, never tokens or complete payloads. Zip-bomb-like expansion is reduced
because the worker does not unpack archives and bounds checked-out files and bytes. A production
deployment must additionally account for temporary Git object-transfer size. Private repositories
and arbitrary providers are intentionally rejected.

API ingestion credentials are process environment values, not message fields. Local bootstrap
stores them in an ignored file with restrictive permissions. The Compose admin key and automatic
SQLAlchemy schema creation are development conveniences and must be replaced by managed secrets,
TLS and migrations in production.

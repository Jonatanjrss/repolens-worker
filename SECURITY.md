# Security policy

Please report vulnerabilities privately to the repository maintainers; do not include secrets in
issues. The worker rejects private/local targets, does not execute checkout code, and should run
with least privilege. See `docs/THREAT_MODEL.md` for the intended controls.

Local credentials belong in `.env`/`.env.local`, both ignored by Git. The default admin key in
Compose is development-only. A token exposed in terminal transcripts, issues or shared logs must
be considered compromised and replaced. Queue messages must never contain API credentials.

# data-mcp

MCP servers of the data platform: the tools the AI agent uses to query data. `cube-mcp/` queries the semantic layer (image `mdb/cube-mcp`), `dbhub/` serves fixed reports (image `mdb/dbhub`).

- Tools: `inspect_cube_model` (cubes and their members) and `run_cube_query` (a structured Cube query; unknown members and a `limit` above 1000 are rejected before Cube is called).
- It serves streamable HTTP on port 8001 and has no authentication of its own: it is meant to be reached only from inside the VPC.
- Configuration: `CUBE_API_URL` (default `http://localhost:4000/cubejs-api/v1`) and `CUBEJS_API_SECRET`. Each call to Cube carries a JWT signed with the secret that expires after 5 minutes.
- Dependencies and the base image are pinned in `cube-mcp/requirements.txt` and `cube-mcp/Dockerfile`. To upgrade, change them together.
- Tests: `docker build --target test cube-mcp`
- CI runs the tests and builds both images on every PR, and pushes them to ECR (`mdb/cube-mcp`, `mdb/dbhub`) from `main`.
- `dbhub/` is the report side: upstream [DBHub](https://github.com/bytebase/dbhub) 1.4.0 (pinned by digest) with `dbhub.toml`, which exposes only fixed, read-only reports (15 tools, from `list_branches` to `get_cash_variances`). They read the dbt marts in PostgreSQL itself with a read-only login (the connection string comes from `DBHUB_DSN`; the login's `search_path` is the schema `marts`). The agent picks a report and fills its parameters; it does not write SQL. Image `mdb/dbhub`, built and pushed like the first one.
- Report tests: `TEST_DATABASE_URL=<a PostgreSQL URL> python -m unittest discover -s dbhub/tests` runs the real SQL on fixtures in a private schema of that server (`pip install "psycopg[binary]"`); CI starts a PostgreSQL service. `dbhub/tests/smoke_reports.py` checks every report and the totals between reports against the running stack through a port forward (needs `langchain-mcp-adapters`).

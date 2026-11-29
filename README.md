# data-mcp

MCP server of the data platform: the tools the AI agent uses to query the semantic layer.

- Tools: `inspect_cube_model` (cubes and their members) and `run_cube_query` (a structured Cube query; unknown members and a `limit` above 1000 are rejected before Cube is called).
- It serves streamable HTTP on port 8001 and has no authentication of its own: it is meant to be reached only from inside the VPC.
- Configuration: `CUBE_API_URL` (default `http://localhost:4000/cubejs-api/v1`) and `CUBEJS_API_SECRET`. Each call to Cube carries a JWT signed with the secret that expires after 5 minutes.
- Dependencies and the base image are pinned in `requirements.txt` and the `Dockerfile`. To upgrade, change them together.
- Tests: `docker build --target test .`
- CI runs the tests and builds both images on every PR, and pushes them to ECR (`mdb/cube-mcp`, `mdb/dbhub`) from `main`.
- `dbhub/` is the SQL side: upstream [DBHub](https://github.com/bytebase/dbhub) 1.4.0 (pinned by digest) with `dbhub.toml`, which has the read-only tools `search_objects` and `execute_sql` over Cube's SQL API (the connection string comes from `DBHUB_CUBE_DSN`). Image `mdb/dbhub`, built and pushed like the first one.

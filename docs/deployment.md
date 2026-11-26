# Deploying to production

This repository ships with a complete CI/CD pipeline (`.github/workflows/ci.yml`). Once the secrets below
are set, every push to `main` that passes the tests and evals is live a few minutes later, with no manual steps.

```mermaid
flowchart LR
  push["git push main"] --> ci["CI: lint · 70+ tests<br/>safety check · 46 evals"]
  ci -->|"all green"| img["Publish image<br/>ghcr.io/…:latest, :sha-xxxxxxx"]
  img --> mig["Migrate DB<br/>erp-copilot init-db + ingest"]
  mig --> dep["Render deploys<br/>that exact image digest"]
  dep --> smoke["Smoke test<br/>/healthz 200 · /mcp 401"]
  ci -->|"any red"| stop["Stop: production<br/>keeps the old version"]
```

## Architecture

| Piece | Where | Credentials it holds |
|---|---|---|
| MCP server (Docker image) | Render web service, HTTPS at `https://<name>.onrender.com/mcp` | read-only `DATABASE_URL`, auth token |
| Postgres 16 + pgvector | Neon (managed, backups included) | |
| Migrations and document indexing | GitHub Actions `deploy` job | admin connection string, only during the job |
| Images | GitHub Container Registry, one tag per commit | |

The running server never holds admin credentials (`INGEST_ON_START=false`). Schema changes and document
indexing happen in the pipeline, so a compromised server could still only read.

## One-time setup (about 20 minutes)

### 1. Database: Neon

1. Create a free project at [neon.tech](https://neon.tech). Pick the AWS region closest to your Render region
   (Render's default is Oregon, so `us-west-2`).
2. In **Databases**, create a database named `erp` (or keep `neondb` and use that name below).
3. **Connection details**: switch **Connection pooling off** and copy the connection string for the owner role.
   This is the **direct** host, without `-pooler` in the name. The server sets read-only options when it connects,
   which a connection pooler would reject. The string looks like
   `postgresql://neondb_owner:...@ep-xxx-123.us-west-2.aws.neon.tech/erp?sslmode=require`.
4. Generate a password for the read-only role:
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

### 2. GitHub secrets

Repository **Settings > Secrets and variables > Actions**:

| Name | Kind | Value |
|---|---|---|
| `PROD_ADMIN_DATABASE_URL` | Secret | the owner connection string from step 1.3 |
| `PROD_READONLY_PASSWORD` | Secret | the password from step 1.4 |

Then push any commit to `main`, or use **Actions > CI/CD > Run workflow**. The `deploy` job creates the
read-only role, schema, sample data and document index on Neon. It also publishes the image.

### 3. Make the image public (once)

GitHub creates new container images as private. Open your profile > **Packages** > `erp-copilot-mcp` >
**Package settings** > **Change visibility** > **Public**. (Alternatively, keep it private and add a GitHub
token as a registry credential in Render.)

### 4. Server: Render

1. [render.com](https://render.com) > **New > Blueprint** > connect this repository. Render reads `render.yaml`.
2. When asked for `DATABASE_URL`, enter the **read-only** connection string: the step 1.3 string with the user
   and password replaced, e.g.
   `postgresql://copilot_ro:<PROD_READONLY_PASSWORD>@ep-xxx-123.us-west-2.aws.neon.tech/erp?sslmode=require`
3. Apply. After the first deploy, open `https://<service>.onrender.com/healthz`: `{"status":"ok",...}`.
4. Service **Settings > Deploy Hook**: copy the URL.
5. Service **Environment**: copy the generated `MCP_DEV_TOKEN`. Clients use it as `Authorization: Bearer <token>`.

### 5. Close the loop

| Name | Kind | Value |
|---|---|---|
| `RENDER_DEPLOY_HOOK_URL` | Secret | the deploy hook from step 4.4 |
| `PRODUCTION_URL` | **Variable** (Variables tab) | `https://<service>.onrender.com` |

From now on every green push to `main` deploys automatically and is smoke-tested. The run page shows the live
URL under the `production` environment.

## Day-to-day

| Task | How |
|---|---|
| Ship a change | Open a PR (CI runs), merge to `main` (CI/CD deploys) |
| Release a version | `git tag v0.2.0 && git push --tags` publishes `:0.2.0` and `:0.2` images |
| Roll back | **Actions > Rollback > Run workflow**, tag `sha-<commit>` from a previous run (or Render's own **Rollback** button) |
| Rotate the read-only password | Update `PROD_READONLY_PASSWORD` in GitHub and `DATABASE_URL` in Render, then re-run CI/CD |
| Read the audit log | Render **Logs**: every tool call is one JSON line (`AUDIT_LOG_PATH=-`) |
| Require approval before deploys | **Settings > Environments > production > Required reviewers** |

## Connecting clients to the live server

- **MCP Inspector**: Streamable HTTP, `https://<service>.onrender.com/mcp`, header `Authorization: Bearer <token>`.
- **Claude Desktop / claude.ai**: add it as a custom remote connector with the same URL. Connectors that sign
  users in need OAuth (below); the dev token is for demos and testing.

## Before real users or real data

The demo deployment uses fictional data and a single shared token. For a client deployment:

1. **OAuth instead of the dev token.** Register the server as an API in your identity provider (Auth0, Okta,
   Microsoft Entra ID, Keycloak), set `OAUTH_ISSUER`, `OAUTH_AUDIENCE`, `OAUTH_JWKS_URL` and
   `OAUTH_REQUIRED_SCOPES` in Render, and remove `MCP_DEV_TOKEN`. The server then validates each user's access
   token and publishes OAuth metadata at `/.well-known/oauth-protected-resource`.
2. **Point `DATABASE_URL` at a read replica** of the real ERP, through a role created the same way as `copilot_ro`.
3. **Staging first**: a second Render service and Neon branch, deployed from a `staging` branch, with required
   reviewers on the `production` environment.
4. **Always-on plan** (no idle sleep), log drain to your SIEM, and uptime alerts on `/healthz`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `deploy` job: `READONLY_PASSWORD is required` | Add the `PROD_READONLY_PASSWORD` secret |
| Render: `failed to pull image` | Make the package public (step 3) or add a registry credential |
| `HTTP 421 Misdirected Request` | Host check: set `MCP_ALLOWED_HOSTS=<host>` and `MCP_PUBLIC_URL=https://<host>` in Render (they are filled in automatically from Render's `RENDER_EXTERNAL_*` variables) |
| `unsupported startup parameter: options` | `DATABASE_URL` points at the pooled host; use the direct one (no `-pooler`) |
| First request after a while takes ~1 minute | Free instances sleep when idle; use a paid instance type for always-on |

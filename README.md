# CareCompanion: end-to-end healthcare AI assistant on Microsoft Foundry

Companion code for the K21 Academy project guide *Building an End-to-End Healthcare
AI Assistant with Microsoft Foundry*. The guide explains every file.

- **Labs 1–7** (`src/`) build the AI pieces one at a time, from the terminal.
- **Sections 12–17** turn those same pieces into a production web app:
  - a FastAPI back end and web interface (`app/`)
  - deployment to Vercel or Azure App Service
  - automatic tests with GitHub Actions
  - monitoring with Application Insights
  - optional Microsoft sign-in

All data is synthetic. Never use real patient data in a lab environment.

## What's in the folder

| Path | What it is |
|---|---|
| `src/lab01_chat.py` … `src/lab07_mcp.py` | The lab scripts (Labs 1–7) |
| `src/hospital_tools.py` | Patient and appointment tools, shared by the labs and the web app. |
| `src/record_store.py` | Saves new patients and bookings: in Postgres when `DATABASE_URL` is set, otherwise in JSON files |
| `src/lab07_cleanup.py` | Deletes vector stores, uploaded files and the agent |
| `data/` | Mock patient records, policies (RAG) and the discharge note |
| `app/main.py` | Web API, security headers, rate limiting, health check |
| `app/services/` | The assistants: CareCompanion (RAG), scheduling, care coordinator, Azure docs (MCP), discharge |
| `app/static/` | Web interface (plain HTML, CSS and JavaScript, no build step) |
| `tests/` | Unit tests. All AI calls are faked, so tests are free and need no Azure. |
| `.github/workflows/ci-cd.yml` | Lint and test |
| `vercel.json` | Vercel function settings |
| `.env` / `.env.sample` | Settings. `.env` is never committed. |

## Run the labs (Sections 6–11)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
az login
cd src
python lab01_chat.py
```

## Run the web app on your machine (Section 12)

From the **project folder** (not `src`), with the virtual environment active:

```powershell
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. The app signs in with your `az login`, exactly like the labs.

Run the tests: `pip install -r requirements-dev.txt` then `pytest`.

## Azure App Service settings (Section 13)

| Setting | Value |
|---|---|
| Runtime | Python 3.12, Linux, plan **Basic B1** |
| Startup command | `gunicorn -w 1 -k uvicorn.workers.UvicornWorker --timeout 600 app.main:app` |
| Identity | System assigned **On**, with the **Foundry User** role (formerly Azure AI User) on the Foundry resource |
| Health check path | `/health` |

Environment variables:

| Name | Value |
|---|---|
| `FOUNDRY_PROJECT_ENDPOINT` | Your project endpoint |
| `FOUNDRY_RESOURCE_ENDPOINT` | Resource root, ending `.services.ai.azure.com/` |
| `FOUNDRY_MODEL_DEPLOYMENT_NAME` | `gpt-5-mini` |
| `CARECOMPANION_AGENT_NAME` | `carecompanion-agent` |
| `CARECOMPANION_DATA_DIR` | `/home/data` |
| `SCM_DO_BUILD_DURING_DEPLOYMENT` | `true` |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | From Application Insights (Section 16) |

## Deploy to Vercel

Import the GitHub repository in Vercel. It detects FastAPI by itself. Add these
environment variables before the first deployment:

| Name | Value |
|---|---|
| `FOUNDRY_PROJECT_ENDPOINT` | Your project endpoint |
| `FOUNDRY_RESOURCE_ENDPOINT` | Resource root, ending `.services.ai.azure.com/` |
| `FOUNDRY_MODEL_DEPLOYMENT_NAME` | Your model deployment name |
| `CARECOMPANION_AGENT_NAME` | `carecompanion-agent` |
| `APP_PASSWORD` | A long password. Visitors type any user name and this password. |
| `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET` | A service principal with the **Foundry User** role on the Foundry resource |

Without `APP_PASSWORD` the site stays closed.

**Database:** in the Vercel project, open **Storage**, create a free **Neon** Postgres
database and connect it to the project with no custom prefix. This adds
`DATABASE_URL`. Redeploy, and the sidebar shows "Records saved in: Database".
The app creates its own table. Without a database, new patients and bookings on
Vercel are temporary. The scheduling chat's memory is always temporary.

## CI/CD

Every push to `main` is linted and tested by GitHub Actions. Vercel deploys it
separately and does not wait for the tests.

## Clean up

```powershell
cd src
python lab07_cleanup.py
az group delete --name K21-project-rg --yes
```

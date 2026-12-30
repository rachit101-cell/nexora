# NEXORA AI 2.0

**Autonomous operations for retail inventory, software services, and the models they depend on.**

A store can run short of stock even when its forecast is accurate. NEXORA checks whether the forecast needs repair or the store needs to move stock.

In a local sandbox, NEXORA monitors both. An operator sets a goal and approves limits once. A background worker can then compare actions, execute an authorized change, and check the result without waiting for another click.

[Quick start](#quick-start) · [Render Free](#render-free-judge-demo) · [Try the demo](#try-the-demo) · [How it works](#how-it-works) · [Benchmark results](#benchmark-results) · [Development](#development)

## One coordinator, two businesses

| | Retail inventory | SaaS job queue |
|---|---|---|
| **Goal** | Keep projected shortage at or below 2 items | Stop the backlog from growing |
| **Signals** | Forecast, shelf stock, reserve stock | Incoming jobs, workers, processing capacity |
| **Allowed action** | Move up to 10 items from reserve to the shelf | Add up to 2 workers through a local HTTP service |
| **Guardrail** | Leave at least 10 items in reserve | Keep the total at or below 5 workers |
| **Evidence** | Recalculate the shortage for the same product | Recalculate backlog growth from arrivals and capacity |

The [retail](contracts/business-retail.json) and [SaaS](contracts/business-saas.json) catalogs define different resources, dependencies, units, and reversible actions. Both use the same [workflow planner](backend/business/planner.py) and [execution runtime](backend/business/runtime.py).

> **Scope**  
> This is a single-tenant demonstration with synthetic workloads. Keep the local Docker Compose stack on localhost. For trusted reviewers, use the separate password-protected Render demo below. Neither configuration supports independent customer accounts. The demo requires no API key or paid service.

## Quick start

Install Git and a current version of Docker Desktop or Docker Engine with Docker Compose. The Compose plugin must support the `!override` tag. Start Docker, then run these commands in a terminal.

```sh
git clone https://github.com/rachit101-cell/nexora.git
cd nexora
docker compose -f compose.yaml -f compose.v2.yaml up -d --build
```

Open **[localhost:3210](http://localhost:3210)**. The first launch builds the application, applies database migrations, and prepares the seeded models. The `init` service should exit successfully. The API, worker, and frontend stay running.

Check [readiness](http://localhost:3210/api/v1/ready) before starting the demo. Both `database` and `worker` should be `true`. If either is unavailable, inspect the startup logs.

```sh
docker compose -f compose.yaml -f compose.v2.yaml logs --tail=60 init api worker
```

Use both Compose files. The [v2 override](compose.v2.yaml) enables business automation, uses a separate local data volume, and selects the rules planner. It ignores the parent environment file and disables Gemini for this stack.

## Render Free judge demo

The [Render Blueprint](render.yaml) creates one **Free** Docker web service. It serves the exported dashboard, API, and one background worker in a single Python process. The [image build](Dockerfile.render) runs migrations and seeds synthetic models before startup. There is no paid database or separate worker.

1. In the [Render Dashboard](https://dashboard.render.com/), choose **New → Blueprint**. Connect this repository and select `main`.
2. Use `render.yaml` at the repository root. Confirm that the preview lists only **one free web service** before selecting **Deploy Blueprint**.
3. Open the web service's **Environment** page and reveal the generated `JUDGE_PASSWORD`. Use **judge** as the username in the browser sign-in prompt. Keep `SESSION_SECRET` private and share the judge password only with trusted reviewers.
4. Use the service's default HTTPS URL. The application reads `RENDER_EXTERNAL_URL` for its origin checks. Request `/api/v1/ready` on that URL to check database and worker readiness without credentials. Allow time for cold starts.
5. Open the base URL without a run ID. On **Overview**, select **Retail**, **SaaS**, or **Model recovery** to inspect a recorded decision. Switch between **Stock replay**, **Service replay**, and **Current session** to compare the seeded graphs with current readings.

**How the examples are produced.** The [build script](backend/showcase.py) runs 25 accelerated monitoring cycles against synthetic data, injects a forecast fault and activates two bounded sandbox goals. It checks the recorded evidence and revokes business write permissions before the image can be published. The deployment resumes monitoring with those results available. Resetting starts a fresh session and preserves the replay links. Live graphs and new outcomes depend on what happens in the current session.

**Access.** Judge access provides a shared operator workspace with synthetic data. Role switching, reviewer mode, live benchmark jobs and Gemini are disabled in this deployment. The recorded business comparison remains available.

**Shared CPU.** Run one demo at a time. The judge worker batches model predictions for 30 synthetic cycles at a time. Faults, decisions and verification still run per cycle. The first cycle in a batch can take longer. The worker readiness window is 60 seconds in judge mode.

**Temporary storage.** Render Free can spin down after inactivity. A spin-down, restart, or redeploy can erase sessions, evidence and learned scores. A health monitor cannot guarantee uptime or preserve that history. Use the local Compose stack for persistent demonstrations. See [Render Free limits](https://render.com/docs/free).

## Try the demo

For a separate experiment, on **Overview** select **New run** if the setup form is hidden. Keep **Learn from results** selected and choose **Start run**. Use the **Operator** role locally. The Render judge session selects it automatically.

### 1. Break a forecast and watch the agents respond

1. Open **Fault lab**, choose **Forecast was consistently off**, then select **Queue fault**.
2. Open **Incidents**. Watch the new incident progress without selecting a repair yourself.
3. Compare the candidates under **Shadow comparison**. Follow the **Agent timeline** to see which component made each decision.
4. Read **Independent verification** when it appears. Compare the old and new versions on the same batch. The initial alert can come from a different batch.

### 2. Give the worker a business goal

1. Open **Business** and select **Local SaaS**. Choose **Connect read only**, then **Discover resources**. If discovery has already completed, go straight to the goal.
2. Set the growth target to **0** and select **Save proposed goal**.
3. Review **Business permissions**, select **Autonomous sandbox**, then choose **Activate goal** and confirm.
4. Leave the run active. After two consecutive breaches, the worker can act within the approved limits. Follow **Workflow history** and choose **Review a decision** to inspect the evidence.

The starting service receives 37 jobs per cycle. Two workers can process 20, so the queue grows by 17. Four workers can process 40. **Zero growth means the service can keep up with incoming work.** Older jobs may still be waiting.

Repeat the exercise in **Retail sandbox** with a target of **2**. The worker waits for a qualifying shortage. Stock levels and the selected product can change between checks.

### 3. Review or repeat

- **Memory** shows how previous outcomes affect strategy scores. **Benchmarks** shows recorded experiments separately from the current run.
- **Governance** lets the operator pause automation or revoke permission.
- **Overview → Reset demo → Start fresh** prepares a new judge session with both catalogs discovered. It pauses the previous judge session, revokes its grants, and preserves its evidence. New actions require fresh authorization.

## How it works

```mermaid
flowchart TD
    A[Observe models and business signals] --> B{What needs attention?}
    B -->|Model incident| C[Investigate and compare repairs]
    B -->|Goal breach| D[Simulate permitted business actions]
    C --> E{Policy allows the change?}
    D --> E
    E -->|No| F[Abstain or escalate]
    E -->|Yes| G[Save checkpoint and execute]
    G --> H{Independently verified?}
    H -->|Yes| I[Record the outcome]
    H -->|No| J[Restore if safe or escalate]
    J --> I
    I --> K[Update strategy scores]
    K --> A
```

**Model recovery.** The observer, investigator, planner, simulator, governor, executor, verifier, and learner share an incident record. The [model verifier](backend/verifier.py) checks the effect of a repair before the system records a successful recovery.

**Business automation.** Each workflow carries one bounded action, the expected state, and the relevant revisions. The [business verifier](backend/business/verify.py) compares the receipt with two fresh observations, recomputes the metric, and checks protected state. A missing receipt or an intervening change can make reversal unsafe. In that case, NEXORA escalates the case for review.

**Learning.** Verified outcomes change how the planner ranks comparable strategies. A successful reversal can protect the previous state while the original goal remains unmet. Learning updates operational scores and leaves foundation model weights unchanged.

## Benchmark results

The [recorded experiment](frontend/releaseTrials.json) contains **84 synthetic trials** across seeds 101 and 102. It uses 18 training trials and 66 evaluation trials. Each policy faced 14 initially feasible breaches during evaluation.

| Policy | Verified corrections | Correction rate |
|---|---:|---:|
| Observe only | 0 / 14 | 0.00% |
| Fixed | 4 / 14 | 28.57% |
| Adaptive | **6 / 14** | **42.86%** |

Both active policies corrected the same four ordinary cases. The adaptive policy gained **14.29 percentage points** over fixed because it corrected two additional [retry-load cases](benchmarks/business_fixture.py). In those cases, adding one worker triggered extra work. Previous failures changed which action ranked first.

There were **zero interventions across 12 healthy controls**. These figures describe the designed sandbox workloads. They do not estimate production reliability or financial savings.

## Development

The frontend uses Next.js, React, and TypeScript. FastAPI serves the API and streams events to the browser. A separate Python worker continues monitoring while the browser is closed. SQLite stores operational history, and Docker volumes retain the database and model artifacts.

| Area | Source |
|---|---|
| Dashboard and decision review | [Frontend](frontend) · [Business](frontend/Business.tsx) · [Decisions](frontend/Decision.tsx) |
| Monitoring and recovery | [Worker](backend/worker.py) · [Agents](backend/agents.py) · [Learning](backend/learning.py) |
| Goals and execution | [Discovery](backend/business/discovery.py) · [Goals](backend/business/goals.py) · [Connectors](backend/business/connectors.py) |
| Storage and integration | [Migrations](migrations) · [Monitor-only Python SDK](sdk) · [SDK example](sdk/example.py) |
| Validation | [Tests](tests) · [Business experiment](benchmarks/business.py) |

### Run the tests and reproduce the benchmark

From the repository root, use Python 3.12 in a virtual environment. On Windows PowerShell, run the following commands.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m benchmarks.business
```

On macOS or Linux, create the environment with `python3.12 -m venv .venv` and use `.venv/bin/python` for the remaining commands.

The experiment runs a bounded number of coordinator cycles. Results can vary even with fixed seeds. In two local reruns, adaptive verified 6 of 14 breaches both times. Fixed verified 3 and 4 respectively. In the first run, one retail trial ended without a decision.

The experiment uses temporary databases and writes `trials.csv` and `summary.json` to `docs/evidence/v2/`. Running it replaces those local reports. The dashboard keeps its bundled experiment data separate.

### Stop the local stack

```sh
docker compose -f compose.yaml -f compose.v2.yaml down
```

The named volumes remain available for the next start. Avoid `down -v` if you want to keep your sessions and evidence.

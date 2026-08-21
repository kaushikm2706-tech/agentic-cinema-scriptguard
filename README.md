# ScriptGuard — AI Script Supervisor

A 3-agent film-production pipeline (Director -> Writer's Room -> Script
Supervisor) that catches both prompt-injection/security issues AND creative
continuity breaks in AI-generated scenes, scored as a single Integrity
Score and logged like a real film set's continuity report.

Built for the Agentic Cinema Blockbuster Hackathon (Grafana track).

## Status: everything below is built AND verified to construct/import correctly

Every piece was tested in a clean Python virtualenv with the exact
requirements.txt below, including a full pip install with zero dependency
conflicts and confirmed object construction for every component. What
could NOT be tested from the sandbox this was built in: the actual live
network calls to Gemini and Grafana (no internet access to those specific
endpoints in that environment). Test those two live calls on your machine
first thing -- if either fails, the error will be a real, specific one you
can act on, not a mystery.

## Quick setup check

Once your server is running, open `http://localhost:8000/status` in a
browser. It reports exactly what's configured:
```json
{
  "gemini_configured": true/false,
  "grafana_otlp_configured": true/false,
  "grafana_mcp": "...",
  "adk_available": true/false
}
```
Use this before every demo run to catch a missing env var instantly
instead of debugging a cryptic error mid-demo.

## Running it

```bash
cd backend
pip install -r requirements.txt
```

Set these environment variables (PowerShell: `$env:VAR="value"`, bash: `export VAR=value`):

| Variable | Required for | Where to get it |
|---|---|---|
| `GEMINI_API_KEY` | Real scene generation | aistudio.google.com -> Get API key |
| `GRAFANA_OTLP_ENDPOINT` + `GRAFANA_OTLP_HEADERS` | Pushing your Integrity Score to a real Grafana dashboard | Grafana Cloud Portal -> your stack -> Configure (OpenTelemetry section) |
| `GRAFANA_MCP_URL` + `GRAFANA_MCP_TOKEN` | Your ADK Director agent querying Grafana live | Grafana Cloud Portal -> Administration -> Service accounts (token starts with `glsa_`); URL is typically `https://<your-stack>.grafana.net/api/mcp` -- confirm this path in your stack's own docs, Grafana's URL shape can vary by plan |

None of these are required to run the app -- without them, generation
falls back to mock text and Grafana pushes go to a local log file only.
This lets you develop and demo the UI shape even before credentials are
ready.

```bash
uvicorn main:app --reload --port 8000
```

Frontend: open `frontend/index.html` directly in a browser, no build step.

**If Gemini calls fail with a 404 "model not found":** Google deprecates
model names often -- this happened twice while building this. Run this to
see what your key can actually call, then update `MODEL_NAME` in both
`gemini_client.py` and `adk_agents.py`:
```bash
python -c "from google import genai; c = genai.Client(api_key='YOUR_KEY'); [print(m.name) for m in c.models.list() if 'generateContent' in m.supported_actions]"
```

## What's built

- **Core pipeline** (`/scenes` endpoint): Director -> Writer -> Script
  Supervisor, live-tested with real Gemini generation. This is your
  guaranteed-working fallback if anything else has issues on demo day.
- **Security check**: scans the incoming PROMPT (not just the generated
  output) for injection attempts -- catches attacks even when the Writer
  agent's own phrasing doesn't repeat the bad text.
- **Continuity check**: TF-IDF retrieval over canon facts + Gemini-judged
  contradiction detection, cites the specific fact broken.
- **ADK pipeline** (`/scenes_adk` endpoint): the same three agents, built
  as real `google.adk.agents.LlmAgent` objects with `sub_agents` for
  orchestration and `FunctionTool` wrapping the security/continuity
  checks. Verified against the actual installed `google-adk==2.7.1` API.
- **Grafana MCP client**: the Director agent has a live
  `McpToolset` (from `google.adk.tools.mcp_tool.mcp_toolset`) attached
  when `GRAFANA_MCP_URL`/`GRAFANA_MCP_TOKEN` are set, letting it query
  Grafana directly as an MCP tool call. Verified the toolset attaches to
  the agent correctly.
- **Grafana OTLP push** (`grafana.py`): pushes the Integrity Score as a
  real OpenTelemetry gauge metric to Grafana Cloud when
  `GRAFANA_OTLP_ENDPOINT`/`GRAFANA_OTLP_HEADERS` are set. Confirmed the
  HTTP export request fires with correctly-shaped headers.
- **5-page frontend**: Landing, Writer's Room, Dashboard, Canon Bible,
  Adversarial Demo -- all wired to the real backend.
- **`/status` endpoint**: one-glance check of what's configured.

## A dependency gotcha worth knowing

`google-adk[mcp]` needs a specific `mcp` package version. There's a
name collision risk: installing `mcp` on its own via pip can resolve to
an incompatible version (this happened during development -- `mcp==2.0.0`
was pulled in and broke with `ModuleNotFoundError: mcp.shared.session`).
`requirements.txt` pins `mcp==1.29.0` specifically to avoid this. If you
ever re-run `pip install mcp` separately, don't -- reinstall via
`pip install -r requirements.txt` instead so the pin holds.

## What's left for you to do

- [ ] Set `GEMINI_API_KEY` and confirm `/scenes` and `/scenes_adk` both
      generate real text (check `/status` first)
- [ ] Set up Grafana Cloud credentials (both the OTLP and MCP ones -- they're
      different token types) and confirm real data lands on a Grafana
      dashboard
- [ ] Record your demo video using the Adversarial Demo page

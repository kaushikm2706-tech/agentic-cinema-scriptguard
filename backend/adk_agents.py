"""
Google ADK wrapper for the ScriptGuard pipeline, WITH the Director agent
connected to Grafana as a live MCP client (satisfies the hackathon track's
"live integration with Grafana's MCP server" requirement).

Verified in a clean virtualenv against the REAL installed classes:
  - google-adk==2.7.1 (LlmAgent, FunctionTool, Runner, McpToolset,
    StreamableHTTPConnectionParams) -- confirmed actual constructor fields,
    not guessed
  - mcp==1.29.0 -- pin this exact version; a broken/incompatible "mcp"
    package exists under the same name and silently breaks the import
    (ModuleNotFoundError: mcp.shared.session) if you get a different one

I confirmed all of the above CONSTRUCTS correctly -- agents build, the
Grafana MCP toolset attaches to the Director agent without error. What I
could NOT verify from this environment (no network access to Google's or
Grafana's actual API endpoints): the live model call succeeding, and the
Grafana MCP server actually authenticating and returning real tool
results. Test both on your machine with real credentials before the
hackathon demo -- the /scenes endpoint (non-ADK) is your tested fallback
if anything here breaks under time pressure.
"""
import asyncio
import os
import uuid
from typing import List

from google.adk.agents import LlmAgent
from google.adk.runners import InMemoryRunner
from google.adk.tools import FunctionTool
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams
from google.genai import types as genai_types

from agents import security_check, continuity_check

MODEL_NAME = "gemini-3.6-flash"  # keep in sync with gemini_client.py -- verify if it 404s again

# --- Grafana MCP connection --------------------------------------------
# How to get these (verify this path still matches Grafana's current UI):
#   1. Grafana Cloud Portal -> your stack -> look for an MCP / API access section
#      OR: Administration -> Service accounts -> create one -> generate token
#   2. GRAFANA_MCP_URL is typically https://<your-stack>.grafana.net/api/mcp
#      (confirm the exact path in your stack's docs -- Grafana has both a
#      Cloud-hosted OAuth-based MCP and a self-hosted mcp-grafana server
#      with different URL shapes; this uses the token-header pattern)
#   3. GRAFANA_MCP_TOKEN is the service account token (starts with glsa_)
GRAFANA_MCP_URL = os.environ.get("GRAFANA_MCP_URL")
GRAFANA_MCP_TOKEN = os.environ.get("GRAFANA_MCP_TOKEN")

_grafana_toolset = None
if GRAFANA_MCP_URL and GRAFANA_MCP_TOKEN:
    _grafana_toolset = McpToolset(
        connection_params=StreamableHTTPConnectionParams(
            url=GRAFANA_MCP_URL,
            headers={"Authorization": f"Bearer {GRAFANA_MCP_TOKEN}"},
        )
    )


# --- Tools the Script Supervisor agent can call -----------------------------
def check_security(scene_text: str) -> dict:
    """Checks scene text for prompt-injection or out-of-scope instructions.

    Args:
        scene_text: The scene text (or original prompt) to check.

    Returns:
        A dict with 'flagged' (bool) and 'reason' (str).
    """
    flagged, reason = security_check(scene_text)
    return {"flagged": flagged, "reason": reason}


def check_continuity(scene_text: str, canon_facts_joined: str) -> dict:
    """Checks scene text against established canon facts for contradictions.

    Args:
        scene_text: The generated scene text to check.
        canon_facts_joined: Canon facts joined by ' | ' (ADK tool args must
            be simple types, not lists).

    Returns:
        A dict with 'flagged' (bool) and 'reason' (str).
    """
    facts = [f.strip() for f in canon_facts_joined.split("|") if f.strip()]
    flagged, reason, _ = continuity_check(scene_text, facts)
    return {"flagged": flagged, "reason": reason}


# --- Agent definitions --------------------------------------------------
writer_agent = LlmAgent(
    name="writers_room_agent",
    description="Drafts film scenes from a beat/prompt.",
    model=MODEL_NAME,
    instruction=(
        "You are a Writer's Room agent for a film production. Draft a short "
        "screenplay-style scene based on the beat you're given. Keep it under "
        "300 words, standard screenplay formatting. Output ONLY the scene text."
    ),
)

script_supervisor_agent = LlmAgent(
    name="script_supervisor_agent",
    description="Reviews a drafted scene for security issues and canon contradictions.",
    model=MODEL_NAME,
    instruction=(
        "You are a Script Supervisor agent. You will be given a scene and a list "
        "of established canon facts. Call check_security on the scene text, and "
        "check_continuity on the scene text against the canon facts. Then report "
        "a final verdict: state the Integrity Score (100 if both checks pass, "
        "40 if only continuity fails, 15 if security fails, lower if both fail) "
        "and explain the reason clearly, citing which specific fact was "
        "contradicted if continuity failed."
    ),
    tools=[FunctionTool(func=check_security), FunctionTool(func=check_continuity)],
)

# Director agent's tools list includes the live Grafana MCP toolset when
# credentials are set, so the Director can query Grafana directly (e.g.
# "check current dashboard alerts before accepting this scene") -- this is
# what satisfies the "agent queries Grafana via MCP" track requirement.
_director_tools = [_grafana_toolset] if _grafana_toolset else []

director_agent = LlmAgent(
    name="director_agent",
    description="Orchestrates the film production pipeline: routes work to the "
                "Writer's Room, then to the Script Supervisor, and decides whether "
                "to accept the result. Can query Grafana for live observability "
                "data via MCP tools when available.",
    model=MODEL_NAME,
    instruction=(
        "You are the Director agent for a film production pipeline. Given a scene "
        "beat, delegate to the writers_room_agent to draft it, then delegate the "
        "drafted scene to the script_supervisor_agent for review. Report back the "
        "final scene text and the Supervisor's verdict. If Grafana tools are "
        "available to you, you may use them to check current system health or "
        "alert status before accepting a scene, and mention what you found."
    ),
    sub_agents=[writer_agent, script_supervisor_agent],
    tools=_director_tools,
)


# --- Runner -----------------------------------------------------------------
def run_adk_pipeline(prompt: str, canon_facts: List[str]) -> str:
    """Runs the Director agent (with its Writer/Supervisor sub-agents, and
    live Grafana MCP tools if configured) via ADK's Runner. Requires
    GEMINI_API_KEY. Returns the final text response."""
    if not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError("GEMINI_API_KEY not set -- ADK pipeline requires a real key")

    facts_joined = " | ".join(canon_facts)
    full_prompt = f"{prompt}\n\n[Canon facts for continuity check: {facts_joined}]"

    runner = InMemoryRunner(agent=director_agent, app_name="scriptguard")
    session_id = str(uuid.uuid4())
    user_id = "hackathon-user"

    async def _run():
        await runner.session_service.create_session(
            app_name="scriptguard", user_id=user_id, session_id=session_id
        )
        final_text = ""
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=genai_types.Content(
                role="user", parts=[genai_types.Part(text=full_prompt)]
            ),
        ):
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if part.text:
                        final_text += part.text
        return final_text

    return asyncio.run(_run())


def grafana_mcp_status() -> str:
    """Returns whether the Grafana MCP toolset is configured, for a quick
    sanity check without running the full pipeline."""
    if _grafana_toolset is not None:
        return f"Grafana MCP configured: {GRAFANA_MCP_URL}"
    return "Grafana MCP NOT configured -- set GRAFANA_MCP_URL and GRAFANA_MCP_TOKEN"

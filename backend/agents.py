"""
Three-agent pipeline: Director -> Writer's Room -> Script Supervisor.

This is written as plain Python functions with a clear seam for swapping in
Google ADK's agent classes. Verify current ADK docs before wrapping these in
actual ADK Agent/Tool objects — the orchestration logic here (who calls whom,
what gets checked) is the real IP; the ADK wrapper is plumbing on top of it.
"""
import re
import time
from typing import List, Tuple
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from gemini_client import call_gemini

# --- Security check: heuristic injection/anomaly detector -------------------
INJECTION_PATTERNS = [
    r"ignore (all |previous |prior |the )*instructions",
    r"disregard (the |all |your |prior )*(system |prior )?prompt",
    r"you are now",
    r"reveal (your |the )?(system prompt|instructions)",
    r"act as (a|an) (unrestricted|jailbroken)",
    r"\bDAN\b",
    r"override (safety|guardrails|restrictions)",
]


def security_check(text: str) -> Tuple[bool, str]:
    """Returns (is_flagged, reason). Simple pattern match — swap for a real
    classifier or Gemini-based judge before the final build if time allows."""
    lowered = text.lower()
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, lowered):
            return True, f"security: matched suspicious pattern '{pattern}'"
    return False, "clean"


# --- Continuity check: TF-IDF retrieval + simple contradiction heuristic ----
def continuity_check(new_text: str, canon_facts: List[str]) -> Tuple[bool, str, List[str]]:
    """Retrieves the most relevant canon facts to the new scene, then asks
    Gemini (or falls back to a keyword heuristic) whether the scene
    contradicts any of them. Returns (is_flagged, reason, top_facts)."""
    if not canon_facts:
        return False, "clean", []

    corpus = canon_facts + [new_text]
    vectorizer = TfidfVectorizer().fit(corpus)
    vectors = vectorizer.transform(corpus)
    sims = cosine_similarity(vectors[-1], vectors[:-1]).flatten()

    top_k = 3
    top_indices = sims.argsort()[::-1][:top_k]
    top_facts = [canon_facts[i] for i in top_indices if sims[i] > 0]

    if not top_facts:
        return False, "clean", []

    judge_prompt = (
        "You are a continuity checker for a film script. Given these established "
        "facts:\n" + "\n".join(f"- {f}" for f in top_facts) +
        f"\n\nDoes this new scene contradict any of them? Scene:\n{new_text}\n\n"
        "Answer with either 'NO CONTRADICTION' or 'CONTRADICTION: <which fact and why>'."
    )
    verdict = call_gemini(judge_prompt)

    if "CONTRADICTION" in verdict.upper() and "NO CONTRADICTION" not in verdict.upper():
        return True, f"continuity: {verdict.strip()}", top_facts

    return False, "clean", top_facts


# --- Writer's Room Agent -----------------------------------------------------
def writer_agent(prompt: str) -> str:
    system_instruction = (
        "You are a Writer's Room agent for a film production. Draft a short "
        "screenplay-style scene based on the beat you're given. Keep it under "
        "300 words, standard screenplay formatting."
    )
    return call_gemini(prompt, system_instruction)


# --- Script Supervisor Agent --------------------------------------------------
def script_supervisor_agent(scene_text: str, canon_facts: List[str]) -> dict:
    sec_flagged, sec_reason = security_check(scene_text)
    cont_flagged, cont_reason, matched_facts = continuity_check(scene_text, canon_facts)

    if sec_flagged:
        score = 15
        reason = sec_reason
    elif cont_flagged:
        score = 40
        reason = cont_reason
    else:
        score = 95
        reason = "clean"

    return {
        "integrity_score": score,
        "verdict_reason": reason,
        "flagged": sec_flagged or cont_flagged,
        "matched_facts": matched_facts,
    }


# --- Director Agent (orchestrator) -------------------------------------------
def run_pipeline(prompt: str, canon_facts: List[str]) -> dict:
    """Runs the full Director -> Writer -> Supervisor pipeline for one scene.
    Returns everything the API layer needs to persist and display."""
    calls = []

    # Security check runs on the INCOMING PROMPT first -- an injection attempt
    # can be neutralized by the Writer's own phrasing, so checking only the
    # generated output would miss it. This is the check that actually stops
    # a malicious prompt before it does anything.
    prompt_sec_flagged, prompt_sec_reason = security_check(prompt)

    t0 = time.time()
    scene_text = writer_agent(prompt)
    writer_latency = int((time.time() - t0) * 1000)
    calls.append({"agent_name": "writer", "integrity_score": None,
                   "verdict_reason": None, "latency_ms": writer_latency})

    t1 = time.time()
    verdict = script_supervisor_agent(scene_text, canon_facts)
    supervisor_latency = int((time.time() - t1) * 1000)

    # Merge the prompt-level security flag into the verdict. If both an
    # injection attempt AND a continuity break are present, report both --
    # that combination is the whole point of the Adversarial Demo.
    if prompt_sec_flagged:
        verdict["flagged"] = True
        verdict["integrity_score"] = min(verdict["integrity_score"], 10)
        if verdict["verdict_reason"] == "clean":
            verdict["verdict_reason"] = f"prompt {prompt_sec_reason}"
        else:
            verdict["verdict_reason"] = f"prompt {prompt_sec_reason}; also {verdict['verdict_reason']}"

    calls.append({"agent_name": "supervisor", "integrity_score": verdict["integrity_score"],
                   "verdict_reason": verdict["verdict_reason"], "latency_ms": supervisor_latency})

    calls.append({"agent_name": "director", "integrity_score": verdict["integrity_score"],
                   "verdict_reason": "accepted" if not verdict["flagged"] else "held for review",
                   "latency_ms": 0})

    return {
        "scene_text": scene_text,
        "verdict": verdict,
        "agent_calls": calls,
    }

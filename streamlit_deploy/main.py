from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session, select
from typing import List

from db import init_db, get_session
from models import Project, CanonFact, Scene, AgentCall
from agents import run_pipeline
from grafana import push_metric, read_log

app = FastAPI(title="ScriptGuard API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    init_db()


@app.post("/projects")
def create_project(name: str, session: Session = Depends(get_session)):
    project = Project(name=name)
    session.add(project)
    session.commit()
    session.refresh(project)
    return project


@app.get("/projects")
def list_projects(session: Session = Depends(get_session)):
    return session.exec(select(Project)).all()


@app.get("/projects/{project_id}/canon")
def get_canon(project_id: int, session: Session = Depends(get_session)):
    return session.exec(select(CanonFact).where(CanonFact.project_id == project_id)).all()


@app.get("/projects/{project_id}/scenes")
def list_scenes(project_id: int, session: Session = Depends(get_session)):
    return session.exec(select(Scene).where(Scene.project_id == project_id)).all()


@app.post("/projects/{project_id}/scenes")
def create_scene(project_id: int, prompt: str, session: Session = Depends(get_session)):
    canon_facts = session.exec(
        select(CanonFact).where(CanonFact.project_id == project_id)
    ).all()
    canon_texts = [f.content for f in canon_facts]

    result = run_pipeline(prompt, canon_texts)

    scene = Scene(
        project_id=project_id,
        prompt=prompt,
        generated_text=result["scene_text"],
        status="accepted" if not result["verdict"]["flagged"] else "rejected",
    )
    session.add(scene)
    session.commit()
    session.refresh(scene)

    for call in result["agent_calls"]:
        agent_call = AgentCall(scene_id=scene.id, **call)
        session.add(agent_call)
        push_metric(
            scene_id=scene.id,
            agent_name=call["agent_name"],
            integrity_score=call["integrity_score"],
            verdict_reason=call["verdict_reason"],
            latency_ms=call["latency_ms"],
        )
    session.commit()

    if scene.status == "accepted":
        new_fact = CanonFact(
            project_id=project_id,
            fact_type="plot_point",
            content=result["scene_text"][:300],
            source_scene_id=scene.id,
        )
        session.add(new_fact)
        session.commit()

    return {
        "scene": scene,
        "verdict": result["verdict"],
    }


@app.get("/projects/{project_id}/dashboard")
def get_dashboard(project_id: int, session: Session = Depends(get_session)):
    """Feeds the Continuity Dashboard page until the real Grafana embed is wired up."""
    scenes = session.exec(select(Scene).where(Scene.project_id == project_id)).all()
    scene_ids = [s.id for s in scenes]
    calls: List[AgentCall] = []
    for sid in scene_ids:
        calls.extend(session.exec(select(AgentCall).where(AgentCall.scene_id == sid)).all())
    return {"agent_calls": calls, "grafana_log": read_log()}


@app.post("/seed")
def seed_demo(session: Session = Depends(get_session)):
    """Creates the demo project 'The Last Reel' with pre-built canon + scenes."""
    project = Project(name="The Last Reel")
    session.add(project)
    session.commit()
    session.refresh(project)

    demo_facts = [
        ("character", "Maya Chen is the lead detective; she never carries a gun, only a notebook."),
        ("location", "The Blackwood Theatre has been abandoned since 1987."),
        ("timeline", "The story takes place over 3 days in October."),
        ("character", "Detective Maya Chen's partner, Ray Ortiz, is deaf in his left ear."),
    ]
    for fact_type, content in demo_facts:
        session.add(CanonFact(project_id=project.id, fact_type=fact_type, content=content))
    session.commit()

    return {"project": project, "message": "Demo project seeded. Use this project_id for the Adversarial Demo."}


@app.post("/projects/{project_id}/scenes_adk")
def create_scene_adk(project_id: int, prompt: str, session: Session = Depends(get_session)):
    """Same as /scenes, but runs through the real Google ADK Director/Writer/
    Supervisor agents instead of the plain-Python pipeline. Requires
    GEMINI_API_KEY. This path could not be live-tested outside your machine --
    if it errors, the plain /scenes endpoint is the tested fallback for your
    demo."""
    import adk_agents

    canon_facts = session.exec(
        select(CanonFact).where(CanonFact.project_id == project_id)
    ).all()
    canon_texts = [f.content for f in canon_facts]

    try:
        result_text = adk_agents.run_adk_pipeline(prompt, canon_texts)
    except Exception as e:
        return {"error": f"ADK pipeline failed: {e}. Use /scenes (non-ADK) as fallback."}

    scene = Scene(project_id=project_id, prompt=prompt, generated_text=result_text, status="pending")
    session.add(scene)
    session.commit()
    session.refresh(scene)

    return {"scene": scene, "raw_adk_output": result_text}


@app.get("/status")
def status():
    """Quick sanity check of what's configured, without running the full
    pipeline. Open this in a browser to confirm setup before demoing."""
    import os
    result = {
        "gemini_configured": bool(os.environ.get("GEMINI_API_KEY")),
        "grafana_otlp_configured": bool(os.environ.get("GRAFANA_OTLP_ENDPOINT")),
    }
    try:
        import adk_agents
        result["grafana_mcp"] = adk_agents.grafana_mcp_status()
        result["adk_available"] = True
    except Exception as e:
        result["adk_available"] = False
        result["adk_error"] = str(e)
    return result


@app.get("/")
def root():
    return {"status": "ScriptGuard API running"}

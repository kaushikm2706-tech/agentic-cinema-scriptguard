"""
SQLModel data models for ScriptGuard.
Mirrors the schema in the build brief: Project, CanonFact, Scene, AgentCall.
"""
from datetime import datetime
from typing import Optional
from sqlmodel import SQLModel, Field


class Project(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    created_at: datetime = Field(default_factory=datetime.utcnow)


class CanonFact(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id")
    fact_type: str  # "character" | "plot_point" | "location" | "timeline"
    content: str
    source_scene_id: Optional[int] = Field(default=None, foreign_key="scene.id")
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Scene(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id")
    prompt: str
    generated_text: str = ""
    status: str = "pending"  # "pending" | "accepted" | "rejected"
    created_at: datetime = Field(default_factory=datetime.utcnow)


class AgentCall(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    scene_id: int = Field(foreign_key="scene.id")
    agent_name: str  # "director" | "writer" | "supervisor"
    integrity_score: Optional[int] = None  # 0-100, only set by supervisor calls
    verdict_reason: Optional[str] = None  # "clean" | "security: ..." | "continuity: ..."
    latency_ms: int = 0
    created_at: datetime = Field(default_factory=datetime.utcnow)

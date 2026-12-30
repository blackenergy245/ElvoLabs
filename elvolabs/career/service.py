"""Lazy accessor for the real ElvoCareer LangGraph supervisor workflow.

The graph lives in ElvoCareer/Agents/career_profile.py (12 specialist agents
behind a supervisor). It is imported lazily so the web app never pays the
embedding-model / Chroma cost at startup and never crashes without GROQ_API_KEY.
"""
from __future__ import annotations

import threading
from typing import Any

_graph = None
_lock = threading.Lock()

# Output state key produced by each specialist agent.
AGENT_OUT_KEYS = {
    "career_profile": "carr_out",
    "gap_analyzer": "gap_out",
    "resume_intelligence": "resume_out",
    "resume_builder": "build_out",
    "ats_analyzer": "ats_out",
    "jd_analyzer": "jd_out",
    "job_matching": "match_out",
    "cover_letter": "cover_out",
    "interview_prep": "prep_out",
    "career_roadmap": "road_out",
    "career_research": "research_out",
    "portfolio_builder": "port_out",
}

ALL_OUT_KEYS = tuple(AGENT_OUT_KEYS.values())

# Workspace section -> ordered agent chain. Chains respect the supervisor's
# documented dependencies so every agent receives the outputs it needs.
SECTION_CHAINS: dict[str, list[str]] = {
    "career_profile": ["career_profile"],
    "skills_gap": ["career_profile", "gap_analyzer"],
    "resume_intelligence": ["resume_intelligence"],
    "resume_builder": ["career_profile", "resume_intelligence", "resume_builder"],
    "ats_analysis": ["career_profile", "resume_intelligence", "resume_builder", "ats_analyzer"],
    "jd_analysis": ["jd_analyzer"],
    "job_matching": ["career_profile", "job_matching"],
    "cover_letter": ["career_profile", "resume_intelligence", "jd_analyzer", "cover_letter"],
    "interview_prep": ["career_profile", "resume_intelligence", "jd_analyzer", "interview_prep"],
    "career_roadmap": ["career_profile", "gap_analyzer", "jd_analyzer", "career_research", "career_roadmap"],
    "career_research": ["career_research"],
    "portfolio_builder": ["career_profile", "resume_intelligence", "career_research", "portfolio_builder"],
}

# Minimum ElvoCareer tier required per workspace section.
SECTION_MIN_TIER: dict[str, str] = {
    "career_profile": "Basic",
    "skills_gap": "Basic",
    "resume_intelligence": "Basic",
    "resume_builder": "Basic",
    "ats_analysis": "Basic",
    "jd_analysis": "Basic",
    "job_matching": "Pro",
    "cover_letter": "Pro",
    "interview_prep": "Pro",
    "career_roadmap": "Pro",
    "career_research": "Pro",
    "portfolio_builder": "Pro",
}

SECTION_LABELS: dict[str, str] = {
    "career_profile": "Career Profile",
    "skills_gap": "Skills Gap Analysis",
    "resume_intelligence": "Resume Intelligence",
    "resume_builder": "Resume Builder",
    "ats_analysis": "ATS Analysis",
    "jd_analysis": "Job Description Analysis",
    "job_matching": "Job Matching",
    "cover_letter": "Cover Letter",
    "interview_prep": "Interview Preparation",
    "career_roadmap": "Career Roadmap",
    "career_research": "Career Research",
    "portfolio_builder": "Portfolio Builder",
}


def get_graph():
    """Return the compiled ElvoCareer LangGraph (imported lazily, once)."""
    global _graph
    if _graph is None:
        with _lock:
            if _graph is None:
                from ElvoCareer.Agents import career_profile
                _graph = career_profile.graph
    return _graph


def agent_catalog() -> list[dict[str, Any]]:
    """Metadata for the 12 specialist agents, for status/UI display."""
    return [
        {"id": name, "label": SECTION_LABELS.get(name, name.replace("_", " ").title()), "out_key": out_key}
        for name, out_key in AGENT_OUT_KEYS.items()
    ]

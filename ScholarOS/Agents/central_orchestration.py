
from langchain_groq.chat_models import ChatGroq
from langgraph.graph import StateGraph, START, END
from dotenv import load_dotenv
from typing import TypedDict, Annotated
import re

# Import departmental graphs
from Agents.academic_intelligence import app as academic_app
from Agents.learning_intelligence import app as learning_app
from Agents.research_intelligence import app as research_app
from Agents.research_management import app as management_app
from Agents.academic_progress import app as progress_app

load_dotenv()

llm = ChatGroq(model="openai/gpt-oss-20b")


# Merge outputs from parallel departments
def merge_outputs(curr: dict, new: dict):
    return {**(curr or {}), **(new or {})}


class State(TypedDict, total=False):
    prompt: str

    student_results: dict
    student_answers: dict
    student_data: dict
    practice_out: str
    analytics_out: str

    departments_out: list
    outputs: Annotated[dict, merge_outputs]


# --------------------------------
# 1. Selection Agent
# --------------------------------

def selection_agent(state: State):

    prompt = f"""
    You are the Central Orchestration Agent of ScholarOS.

    Analyze the student's request and determine which
    departments are required to fulfill it.

    Available departments:

    academic_intelligence:
    Analyzes syllabus, examination papers, student results,
    academic performance and conceptual weaknesses.

    learning_intelligence:
    Generates practice questions, evaluates answers,
    recommends learning resources and creates revision plans.

    research_intelligence:
    Discovers academic papers, analyzes literature,
    identifies research gaps, manages citations
    and generates research proposals.

    research_management:
    Retrieves saved research, tracks research progress
    and compares academic papers.

    academic_progress:
    Analyzes long-term academic performance,
    creates academic targets and generates study plans.

    RULES:
    - Select only departments needed for the request.
    - Multiple departments can be selected.
    - Select departments based on task dependencies.
    - Do not select unrelated departments.
    - Return ONLY department names separated by commas.
    - Do not provide explanations.

    Student Request:
    {state['prompt']}

    Example:
    academic_intelligence, academic_progress
    """

    response = llm.invoke(prompt)

    available = {
        "academic_intelligence",
        "learning_intelligence",
        "research_intelligence",
        "research_management",
        "academic_progress"
    }

    selected = re.findall(
        r"academic_intelligence|learning_intelligence|research_intelligence|research_management|academic_progress",
        response.content.lower()
    )

    selected = list(dict.fromkeys(
        department for department in selected
        if department in available
    ))

    if not selected:
        raise ValueError("Central orchestrator could not identify a valid department.")

    return {"departments_out": selected}


# --------------------------------
# 2. Department Routing
# --------------------------------

def router(state: State):
    return state["departments_out"]


# --------------------------------
# 3. Department Nodes
# --------------------------------

def academic_intelligence(state: State):

    result = academic_app.invoke({
        "prompt": state["prompt"],
        "student_results": state.get("student_results", {}),
        "student_answers": state.get("student_answers", {})
    })

    return {"outputs": {
        "academic_intelligence": result
    }}


def learning_intelligence(state: State):

    result = learning_app.invoke({
        "prompt": state["prompt"],
        "student_answers": state.get("student_answers", {}),
        "practice_out": state.get("practice_out", "")
    })

    return {"outputs": {
        "learning_intelligence": result
    }}


def research_intelligence(state: State):

    result = research_app.invoke({
        "prompt": state["prompt"]
    })

    return {"outputs": {
        "research_intelligence": result
    }}


def research_management(state: State):

    result = management_app.invoke({
        "prompt": state["prompt"]
    })

    return {"outputs": {
        "research_management": result
    }}


def academic_progress(state: State):

    result = progress_app.invoke({
        "prompt": state["prompt"],
        "analytics_out": state.get("analytics_out", ""),
        "student_data": state.get("student_data", {})
    })

    return {"outputs": {
        "academic_progress": result
    }}


# --------------------------------
# 4. Build Central Graph
# --------------------------------

graph = StateGraph(State)

# Register nodes
graph.add_node("selection", selection_agent)

graph.add_node("academic_intelligence", academic_intelligence)
graph.add_node("learning_intelligence", learning_intelligence)
graph.add_node("research_intelligence", research_intelligence)
graph.add_node("research_management", research_management)
graph.add_node("academic_progress", academic_progress)


# Entry point
graph.add_edge(START, "selection")


# Conditional parallel routing
graph.add_conditional_edges(
    "selection",
    router,
    {
        "academic_intelligence": "academic_intelligence",
        "learning_intelligence": "learning_intelligence",
        "research_intelligence": "research_intelligence",
        "research_management": "research_management",
        "academic_progress": "academic_progress"
    }
)


# Department outputs
graph.add_edge("academic_intelligence", END)
graph.add_edge("learning_intelligence", END)
graph.add_edge("research_intelligence", END)
graph.add_edge("research_management", END)
graph.add_edge("academic_progress", END)


# Compile
app = graph.compile()

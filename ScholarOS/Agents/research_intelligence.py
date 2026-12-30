from langchain_groq import ChatGroq
from dotenv import load_dotenv
from langgraph.graph import StateGraph,START,END
from typing import TypedDict
import requests
import os

load_dotenv()
llm = ChatGroq(model = "openai/gpt-oss-20b")

class State(TypedDict):
    prompt:str
    structured:str
    research_out:str
    liter_out:str
    gap_out:str
    cit_out:str
    final_out:str

def prompt_structurer(state:State):
    prompt = f"""
    Convert the student's research request into a concise academic search query
    for OpenAlex.
    Preserve the main research topic, important keywords, and relevant field.
    Remove unnecessary wording. Do not answer the research question.
    Student request: {state['prompt']}
    Return only the search query.
    """
    response = llm.invoke(prompt)
    return {"structured":response.content}

def research_discovery(state:State):
    api  = os.getenv("OPENALEX_API_KEY")
    url = "https://api.openalex.org/works"
    params = {
        "search":state['structured'],
        "per_page":10,
        "api_key":api
    }
    response = requests.get(url,params=params,timeout=20)
    return {"research_out":response.text}

def literature_analysis(state:State):
    prompt = f"""
       Analyze the following academic papers and produce a concise literature review.
    For each paper, identify:
    - Main research objective
    - Methodology
    - Key findings
    Then compare the papers, highlighting:
    - Common themes and conclusions
    - Differences in methodologies and findings
    - Limitations mentioned by the authors
    Base your analysis only on the provided papers. Do not invent information.
    Academic Papers:
    {state['research_out']}
    """
    response = llm.invoke(prompt)
    return {"liter_out":response.content}

def research_gap(state:State):
    prompt = f"""   
    Analyze the following literature review and identify potential research gaps.
    Identify:
    - Underexplored research areas
    - Limitations in existing studies
    - Unanswered research questions
    - Missing methodologies or perspectives
    - Potential future research directions
    Suggest specific research opportunities.
    Base all gaps on the provided literature. Do not invent unsupported claims.
    Literature Review:
    {state['liter_out']}
    """
    response = llm.invoke(prompt)
    return {"gap_out":response.content}

def citation_management(state:State):
    prompt =f"""
    Organize the following academic papers into a properly formatted reference list.
    For each paper:
    - Extract title, authors, publication year, journal or venue, and DOI.
    - Generate APA 7th edition and IEEE citations.
    - Organize references alphabetically by first author's surname for APA.
    Use only the provided metadata. Do not invent missing authors,
    publication details, or DOIs. Clearly mark unavailable information.
    Academic Papers:
    {state['research_out']}"""
    response = llm.invoke(prompt)
    return {"cit_out":response.content}

def research_proposal(state:State):
    prompt = f"""
    Create a structured academic research proposal based on the student's
    research interest, literature review, and identified research gaps.
    Include:
    1. Research title
    2. Introduction and background
    3. Problem statement
    4. Research questions
    5. Research objectives
    6. Proposed methodology
    7. Expected contributions
    8. References
    Ensure the methodology addresses the research questions
    and the research gaps justify the proposed study.
    Use only evidence from the provided literature.
    Do not invent sources, findings, or references.
    Research Interest:
    {state['prompt']}
    Literature Review:
    {state['liter_out']}
    Research Gaps:
    {state['gap_out']}
    Academic Papers:
    {state['research_out']}
    """
    response = llm.invoke(prompt)
    return {"final_out":response.content}

graph = StateGraph(State)

graph.add_node("prompt",prompt_structurer)
graph.add_node("research",research_discovery)
graph.add_node("literature",literature_analysis)
graph.add_node("gap",research_gap)
graph.add_node("citation",citation_management)
graph.add_node("proposal",research_proposal)

graph.add_edge(START,"prompt")
graph.add_edge("prompt","research")
graph.add_edge("research","literature")
graph.add_edge("literature","gap")
graph.add_edge("research","citation")
graph.add_edge("gap","proposal")
graph.add_edge("proposal",END)
graph.add_edge("citation",END)

app = graph.compile()

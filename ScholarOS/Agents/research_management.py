from langchain_community.vectorstores import Chroma
from langchain_huggingface.embeddings import HuggingFaceEmbeddings
from langchain_groq.chat_models import ChatGroq
from langchain_core.prompts import ChatPromptTemplate
from dotenv import load_dotenv
from langgraph.graph import StateGraph,START,END
from typing import TypedDict,Annotated

load_dotenv()
embed = HuggingFaceEmbeddings(model_name = "sentence-transformers/all-MiniLM-L6-v2")
llm = ChatGroq(model ="openai/gpt-oss-20b")

def combiner(curr: dict, new: dict):
    return {**(curr or {}), **(new or {})}

class State(TypedDict):
    prompt : str
    combined_out:Annotated[dict,combiner]
    selection_out:str

research_db = Chroma(
    embedding_function=embed,
    persist_directory="ResearchDB"
)
research_ret  = research_db.as_retriever(search_kwargs = {"k":3})

def research_knowledge(state:State):
    context = research_ret.invoke(state['prompt'])
    context = "\n".join(doc.page_content for doc in context)
    prompt = ChatPromptTemplate([
        ("system","""
        You are a Research Knowledge Agent.
    Answer the student's question using the retrieved research documents.
    Summarize relevant findings, identify connections between papers,
    and organize information clearly.
    Use only the provided context. If information is missing, say so.
    Context: {context}
        """),
        ("human","{query}")
    ])
    final_prompt = prompt.invoke({
        "context":context,
        "query":state['prompt']
    })
    response = llm.invoke(final_prompt)
    return {"combined_out":{"research_out":response.content}}

def research_progress(state:State):
    prompt = f"""
    You are a Research Progress Agent.
    Analyze the student's research progress and provide:
    - Completed tasks and milestones
    - Pending tasks
    - Missed or approaching deadlines
    - Overall progress
    - Recommended next steps

    Base your analysis only on the provided data. Do not invent progress.

    Research Data:
    {state['prompt']}
    """
    response = llm.invoke(prompt)
    return {"combined_out":{"progress_out":response.content}}
    
def research_comparison(state:State):
    prompt = f"""
    You are a Research Comparison Agent.
    Compare the provided academic papers based on:
    - Research objectives
    - Methodologies
    - Datasets and evaluation metrics
    - Key findings and results
    - Strengths and limitations
    Highlight similarities, differences, and overall conclusions.
    Use only the provided information. Do not invent findings.
    Research Papers:
    {state['prompt']}
        """
    response = llm.invoke(prompt)
    return {"combined_out":{"comparison_out":response.content}}

def selection_agent(state:State):
    prompt = f"""
    Classify the student's research management request.

    Return only:
    1 = Research Knowledge
    2 = Research Progress
    3 = Research Comparison
    4 = Knowledge + Progress
    5 = Knowledge + Comparison
    6 = Progress + Comparison
    7 = All three agents

    Request: {state['prompt']}
    """
    response = llm.invoke(prompt)
    return {"selection_out":response.content.strip()}

def router(state: State):
    mapping = {
        "1": ["knowledge"],
        "2": ["progress"],
        "3": ["comparison"],
        "4": ["knowledge", "progress"],
        "5": ["knowledge", "comparison"],
        "6": ["progress", "comparison"],
        "7": ["knowledge", "progress", "comparison"],
    }
    return mapping.get(state.get("selection_out", "1"), ["knowledge"])

graph = StateGraph(State)
graph.add_node("knowledge", research_knowledge)
graph.add_node("progress", research_progress)
graph.add_node("comparison", research_comparison)
graph.add_node("selection", selection_agent)

graph.add_edge(START, "selection")
graph.add_conditional_edges(
    "selection",
    router,
    {
        "knowledge": "knowledge",
        "progress": "progress",
        "comparison": "comparison",
    },
)
graph.add_edge("knowledge", END)
graph.add_edge("progress", END)
graph.add_edge("comparison", END)

app = graph.compile()
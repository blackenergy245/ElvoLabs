from langchain_groq.chat_models import  ChatGroq
from langchain_huggingface.embeddings import HuggingFaceEmbeddings
from langchain_community.vectorstores import Chroma
from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import StateGraph,START,END
from typing import TypedDict,Annotated
from dotenv import load_dotenv

load_dotenv()
llm = ChatGroq(model = "openai/gpt-oss-20b")
embedding = HuggingFaceEmbeddings(model_name = "sentence-transformers/all-MiniLM-L6-v2")

exam_db = Chroma(
    embedding_function=embedding,
    persist_directory="ExamDB"
)
exam_ret = exam_db.as_retriever(search_kwargs = {"k":3})

class State(TypedDict, total=False):
    prompt: str
    analyst_out: str
    analytics_out: str
    student_data: dict  # should be handled by backend from frontend's input
    plan_out: str

def academics_analyst(state:State):
    context = exam_ret.invoke(state['prompt'])
    context = "\n".join(doc.page_content for doc in context)
    prompt= ChatPromptTemplate([
        ("system","""
        You are an Academic Analytics Agent in ScholarOS.

Your responsibility is to analyze a student's academic performance
using the provided examination data and student results.

Analyze the data and provide:

1. Subject-wise performance:
   - Marks obtained and total marks
   - Percentages
   - Strongest and weakest subjects

2. Performance trends:
   - Compare results across previous examinations.
   - Identify improving or declining performance.
   - Highlight significant changes.

3. Topic-wise performance:
   - Identify strong and weak topics using available question classifications.
   - Highlight topics requiring additional attention.

4. Academic insights:
   - Identify performance patterns.
   - Highlight areas requiring improvement.
   - Explain the student's overall academic standing.

5. Recommendations:
   - Suggest areas to prioritize.
   - Recommend practical improvements based on the evidence.

IMPORTANT RULES:
- Base your analysis only on the provided data.
- Never invent marks, percentages, subjects, or examination results.
- Do not assume a student is weak in a topic merely because of
  limited available data.
- Clearly identify missing or insufficient information.
- Use a clear, structured and student-friendly format.
- Do not perform unreliable calculations; use supplied metrics
  where available.

Examination Context:
{context}
        """),
        ("human","{query}")
    ])
    final_prompt = prompt.invoke({
        "context":context,
        "query":state['prompt']
    })
    response = llm.invoke(final_prompt)
    return {"analyst_out": response.content, "analytics_out": response.content}

def academic_planning(state:State):
    prompt = f"""
    You are an Academic Planning Agent in ScholarOS.
    Your responsibility is to create personalized academic
    improvement plans based on the student's performance,
    academic goals and available study time.
    Analyze the provided information and generate:
    1. Academic Goals:
       - Recommend realistic academic targets.
       - Identify subjects requiring priority.
       - Define measurable improvement objectives.
    2. Study Allocation:
       - Allocate study hours across subjects.
       - Prioritize weak subjects and topics.
       - Maintain a balanced study schedule.
    3. Study Schedule:
       - Create a structured daily or weekly timetable.
       - Include subjects, topics and allocated time.
       - Consider upcoming examination dates.

    4. Improvement Strategy:
       - Recommend practical study techniques.
       - Suggest ways to improve weak areas.
       - Include revision and practice sessions.
    5. Progress Tracking:
       - Define measurable academic milestones.
       - Explain how the student can evaluate progress.
       - Suggest when the study plan should be reviewed.
    IMPORTANT RULES:
    - Base recommendations only on the provided information.
    - Do not invent examination dates, marks or available hours.
    - Make plans realistic and achievable.
    - Do not overload the student's daily schedule.
    - Clearly mention missing information.
    - Prioritize weak areas identified in academic analytics.
    Academic Analytics:
    {state['analytics_out']}
    Student Information:
    {state['student_data']}
    """
    response = llm.invoke(prompt)
    return {"plan_out":response.content}

graph = StateGraph(State)
graph.add_node("analyst",academics_analyst)
graph.add_node("planning",academic_planning)

graph.add_edge(START,"analyst")
graph.add_edge("analyst","planning")
graph.add_edge("planning",END)

app = graph.compile()
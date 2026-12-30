from langchain_groq.chat_models import ChatGroq
from langgraph.graph import StateGraph,START,END
from dotenv import load_dotenv
from langchain_community.vectorstores import Chroma
from typing import TypedDict
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_core.prompts import ChatPromptTemplate

load_dotenv()
llm = ChatGroq(model = "openai/gpt-oss-20b")
embedding = HuggingFaceEmbeddings(model_name = "sentence-transformers/all-MiniLM-L6-v2")

class State(TypedDict):
    prompt:str
    practice_out:str
    student_answers:dict
    answer_out:str
    learn_out:str
    selection_out:str
    revision_out:str

syll_db = Chroma(
    embedding_function=embedding,
    persist_directory="SyllabusDB"
)
exam_db = Chroma(
    embedding_function=embedding,
    persist_directory="ExamDB"
)

syll_ret = syll_db.as_retriever(search_kwargs ={
    "k":3
})
exam_ret = exam_db.as_retriever(search_kwargs = {"k":3})

def practice_questions(state:State):
    docs = syll_ret.invoke(state['prompt'])
    context = "\n\n".join(doc.page_content for doc in docs)
    prompt = ChatPromptTemplate([
        ("system","""You are the Practice Generation Agent for ScholarOS. Generate accurate, unique, syllabus-aligned practice questions from the context below.
    SYLLABUS CONTEXT:
    {context}
    RULES:
    - Scope: Stay strictly within `{context}`. Never invent syllabus requirements or falsely claim a question is from a past exam. Mirror past-exam patterns/styles if provided in `{context}`.
    - Defaults: If omitted in `{query}`, use reasonable defaults for difficulty (Medium) and question count (5), and state them in the header.
    - Formats: Adapt to requested formats (MCQs, numerical, short/long-answer, conceptual, application-based).
    - Difficulty:
    - Easy: Basic recall and fundamental concepts.
    - Medium: Application and multi-step reasoning.
    - Hard: Complex analysis and challenging applications.
    - Quality: Ensure mathematical/scientific accuracy with zero duplicate questions.
    OUTPUT FORMAT:
    Subject: <subject>
    Topic: <topic>
    Difficulty: <difficulty>
    Number of Questions: <count>
    QUESTIONS:
    <Numbered questions>
    ANSWER KEY:
    <Numbered answers with step-by-step solutions/explanations>"""),
        ("human","{query}")
    ])
    final_prompt = prompt.invoke({
        "context":context,
        "query":state['prompt']
    })
    response = llm.invoke(final_prompt)
    return {"practice_out":response.content}

def answer_evaluation(state: State):
    prompt = f"""
    You are the Answer Evaluation Agent of ScholarOS.
    ORIGINAL GENERATED PRACTICE:
    {state["practice_out"]}
    STUDENT SUBMITTED ANSWERS:
    {state["student_answers"]}
    EVALUATION REQUEST:
    {state["prompt"]}
    YOUR RESPONSIBILITIES:
    1. Identify the original questions from the practice output.
    2. Match each submitted answer to its corresponding question.
    3. Compare student answers with the provided answer key.
    4. Award marks according to the maximum marks and marking criteria.
    5. Award partial marks where appropriate.
    6. Identify conceptual mistakes, calculation errors and missing steps.
    7. Explain the correct answers.
    8. Provide constructive feedback.
    Never invent questions, answers or marking criteria.
    If necessary information is missing, clearly mention it.
    OUTPUT FORMAT:
    QUESTION-WISE EVALUATION:
    - Question
    - Student answer
    - Correct answer
    - Marks awarded
    - Mistakes
    - Explanation
    OVERALL PERFORMANCE:
    - Total marks
    - Maximum marks
    - Percentage
    - Strengths
    - Areas for improvement
    Be objective, accurate and encouraging.
    """

    response = llm.invoke(prompt)
    return {"answer_out": response.content}

def learning_recommendation(state:State):
    docs = syll_ret.invoke(state["prompt"])
    context = "\n\n".join(doc.page_content for doc in docs)
    prompt = ChatPromptTemplate([
        ("system","""
    You are the Learning Recommendation Agent of ScholarOS.
    Your responsibility is to provide personalized academic learning recommendations.
    SYLLABUS CONTEXT:
    {context}
    INSTRUCTIONS:
    1. Identify the student's learning needs from their request.
    2. Recommend relevant syllabus topics and concepts to study.
    3. Identify prerequisite concepts that should be understood first.
    4. Arrange topics in a logical learning sequence.
    5. Suggest suitable learning resources and study materials.
    6. Recommend exercises and practical learning activities.
    7. Provide strategies to improve understanding and retention.
    8. Stay aligned with the provided syllabus.
    9. Never invent syllabus requirements or specific learning resources.
    OUTPUT FORMAT:
    LEARNING OBJECTIVE:
    <Identified learning goal>
    RECOMMENDED TOPICS:
    <Relevant topics>
    LEARNING SEQUENCE:
    <Recommended study order>
    PREREQUISITES:
    <Foundational concepts>
    SUGGESTED RESOURCES:
    <Recommended resources>
    PRACTICE ACTIVITIES:
    <Suggested exercises>
    LEARNING STRATEGY:
    <Actionable advice>
    """),
        ("human","{query}")
    ])
    final_prompt = prompt.invoke({
        "context":context,
        "query":state['prompt']
    })
    response = llm.invoke(final_prompt)
    return {"learn_out":response.content}

def revision_plan(state: State):
    prompt = f"""
    You are ScholarOS's Revision Planning Agent.

    STUDENT REQUEST:
    {state["prompt"]}

    Create a realistic, personalized revision timetable.

    REQUIREMENTS:
    - Divide topics across available study days.
    - Prioritize difficult and weak topics.
    - Allocate reasonable study time.
    - Include practice, revision and mock tests.
    - Include breaks and avoid overloading days.
    - Never invent missing information. Ask for essential details.

    OUTPUT:
    1. Revision Strategy
    2. Daily Timetable
    3. Practice Sessions
    4. Mock Tests
    5. Revision Checkpoints

    Keep the plan practical and structured.
    """

    response = llm.invoke(prompt)
    return {"revision_out": response.content}

def selection(state: State):
    prompt = f"""
    You are the Selection Agent of ScholarOS.

    Analyze the student's request and select the appropriate workflow.

    Return EXACTLY ONE numeral:
    0 = Execute all agents sequentially.
    1 = Practice Generation Agent.
    2 = Answer Evaluation Agent.
    3 = Learning Recommendation Agent.
    4 = Revision Planning Agent.

    STUDENT REQUEST:
    {state["prompt"]}

    IMPORTANT:
    - Return only one numeral from 0, 1, 2, 3, or 4.
    - Do not return explanations.
    - Do not return words, punctuation, or formatting.
    - Your entire response must be exactly one numeral.
    """

    response = llm.invoke(prompt)
    return {"selection_out": response.content.strip()}

def router(state:State):
    if state['selection_out'] == "1":
        return "go1"
    elif state['selection_out'] == "2":
        return "go2"
    elif state['selection_out'] == "3":
        return "go3"
    elif state['selection_out'] == "4":
        return "go4"
    else:
        return "all"

def after_practice(state: State):
    if state.get("selection_out") == "0":
        return "answer"
    return "end"

def after_answer(state: State):
    if state.get("selection_out") == "0":
        return "learning"
    return "end"

def after_learning(state: State):
    if state.get("selection_out") == "0":
        return "revision"
    return "end"

graph = StateGraph(State)
graph.add_node("practice", practice_questions)
graph.add_node("answer", answer_evaluation)
graph.add_node("learning", learning_recommendation)
graph.add_node("revision", revision_plan)
graph.add_node("selection", selection)

graph.add_edge(START, "selection")
graph.add_conditional_edges(
    "selection",
    router,
    {
        "go1": "practice",
        "go2": "answer",
        "go3": "learning",
        "go4": "revision",
        "all": "practice",
    },
)
graph.add_conditional_edges("practice", after_practice, {"answer": "answer", "end": END})
graph.add_conditional_edges("answer", after_answer, {"learning": "learning", "end": END})
graph.add_conditional_edges("learning", after_learning, {"revision": "revision", "end": END})
graph.add_edge("revision", END)

app = graph.compile()
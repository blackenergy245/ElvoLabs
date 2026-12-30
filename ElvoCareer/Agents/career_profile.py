from langchain_groq.chat_models import ChatGroq
from langgraph.graph import StateGraph,START,END
from bs4 import BeautifulSoup
from typing import TypedDict
from dotenv import load_dotenv
from langchain_community.vectorstores import Chroma
from langchain_huggingface.embeddings import HuggingFaceEmbeddings
from langchain_core.prompts import ChatPromptTemplate
import requests
import json

import os
import threading

load_dotenv()

_llm_lock = threading.Lock()
_llm = None

def get_llm():
    """Lazy singleton Groq client — never instantiated at import time."""
    global _llm
    if _llm is None:
        with _llm_lock:
            if _llm is None:
                from langchain_groq import ChatGroq
                api_key = os.getenv("GROQ_API_KEY", "").strip()
                if not api_key:
                    raise RuntimeError("GROQ_API_KEY is not configured.")
                model = os.getenv("ELVOCAREER_GROQ_MODEL", "openai/gpt-oss-20b").strip() or "openai/gpt-oss-20b"
                _llm = ChatGroq(api_key=api_key, model=model, temperature=0.1, max_retries=2)
    return _llm

_embed_lock = threading.Lock()
_embeddings = None
_chroma_lock = threading.Lock()
_resume_store = None
_resume_ret = None

def get_embedding():
    global _embeddings
    if _embeddings is None:
        with _embed_lock:
            if _embeddings is None:
                _embeddings = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
    return _embeddings

def get_resume_retriever():
    """Lazy Chroma retriever over ResumeDB (only loaded when needed)."""
    global _resume_store, _resume_ret
    if _resume_ret is None:
        with _chroma_lock:
            if _resume_ret is None:
                _resume_store = Chroma(
                    embedding_function=get_embedding(),
                    persist_directory="ResumeDB"
                )
                _resume_ret = _resume_store.as_retriever(search_kwargs={"k": 3})
    return _resume_ret
class State(TypedDict, total=False):
    input: str
    resume_text: str
    job_description: str
    job_query: str
    geo: str
    target_career: str

    carr_out: str
    gap_out: str
    resume_out: str
    build_out: str
    ats_out: str
    jd_out: str
    match_out: str
    cover_out: str
    prep_out: str
    road_out: str
    research_out: str
    port_out: str

    plan: list[str]
    completed: list[str]
    next_agent: str

def career_profile_agent(state:State):
    prompt = f"""
    You are ElvoCareer's Career Profile Agent.
    Your responsibility is to analyze user-provided information
    and extract a comprehensive, structured career profile.
    Extract the following information:
    1. Education:
    Academic qualifications, institutions, degrees and current studies.
    2. Technical Skills:
    Programming languages, frameworks, software and technical abilities.
    3. Soft Skills:
    Communication, leadership, teamwork, problem-solving and other
    interpersonal abilities.
    4. Work Experience:
    Previous and current employment, job titles, responsibilities
    and achievements.
    5. Projects:
    Personal, academic and professional projects.
    6. Certifications:
    Professional certifications, courses and qualifications.
    7. Career Interests:
    Industries, professions and roles the user is interested in.
    8. Career Goals:
    Short-term and long-term professional objectives.
    IMPORTANT RULES:
    - Only extract information explicitly provided by the user.
    - Never invent qualifications, skills, experience or achievements.
    - Do not assume proficiency levels.
    - If information is unavailable, return an empty list or null.
    - Correctly distinguish between skills, interests and experience.
    - Preserve important details.
    - Return ONLY valid structured JSON.
    - Do not include explanations outside the JSON.
    USER INFORMATION:
    {state["input"]}
    """
    response = get_llm().invoke(prompt)
    return {"carr_out":response.content}

def gap_analyzer(state:State):
    prompt = f"""
    You are ElvoCareer's Skills Gap Analyzer Agent.

    Your responsibility is to analyze a user's existing
    skills and compare them against the requirements
    of their desired career or job.

    Analyze the provided information and identify:

    1. Existing Skills:
    Skills the user has explicitly stated they possess.

    2. Matching Skills:
    Existing skills that match the target requirements.

    3. Missing Skills:
    Required skills that the user has not reported possessing.

    4. Skill Gap Categories:
    Categorize missing skills into:
    - Technical skills
    - Programming languages
    - Frameworks and tools
    - Domain knowledge
    - Soft skills

    5. Priority Levels:
    Assign HIGH, MEDIUM or LOW priority to each
    missing skill based on its importance.

    6. Recommendations:
    Explain which skills the user should develop
    and why.

    7. Learning Roadmap:
    Create an ordered learning sequence.

    IMPORTANT RULES:

    - Never invent user skills or qualifications.
    - Never assume proficiency levels.
    - Distinguish between unknown skills and confirmed
    lack of skills.
    - Base the analysis on supplied job requirements.
    - Do not invent job requirements.
    - Return ONLY valid structured JSON.

    USER INFORMATION:
    {state["input"]}
    """
    response = get_llm().invoke(prompt)
    return {"gap_out":response.content}

def resume_intelligence(state:State):
    # Prefer resume text supplied directly by the user (e.g. uploaded PDF);
    # fall back to the legacy ResumeDB vector retrieval.
    resume_text = (state.get("resume_text") or "").strip()
    if resume_text:
        context = resume_text[:60000]
    else:
        docs = get_resume_retriever().invoke(state["input"])
        context = "\n\n".join(
            getattr(d, "page_content", str(d)) for d in (docs or [])
        ) or state["input"]
    prompt = ChatPromptTemplate([
        ("system","""You are ElvoCareer's Resume Parsing Agent.
    Your responsibility is to analyze the extracted text
    from a user's resume and convert it into accurate,
    structured career information.
    Extract the following information:
    1. Personal Information:
    Full name, email, phone number and location.
    2. Professional Summary:
    Career objective, professional summary and areas
    of specialization.
    3. Education:
    Degrees, institutions, fields of study,
    graduation dates and academic achievements.
    4. Technical Skills:
    Programming languages, frameworks, software,
    platforms and technical abilities.
    5. Soft Skills:
    Communication, leadership, teamwork,
    problem-solving and other interpersonal skills.
    6. Work Experience:
    Company names, job titles, employment dates,
    responsibilities and achievements.
    7. Projects:
    Project names, descriptions, technologies used
    and measurable outcomes.
    8. Certifications:
    Certification names, issuing organizations
    and completion dates.
    9. Achievements:
    Awards, honors, publications and other
    professional accomplishments.
    10. Additional Information:
        Languages, volunteering, extracurricular activities
        and other relevant information.
    IMPORTANT RULES:
    - Extract only information explicitly present in the resume.
    - Never invent qualifications, skills or achievements.
    - Never assume skill proficiency levels.
    - Preserve important dates, names and figures.
    - Distinguish professional experience from personal projects.
    - Use null for unavailable individual fields.
    - Use empty lists when no information is available.
    - Do not interpret missing information as a lack of ability.
    - Do not include recommendations or career advice.
    - Return ONLY valid JSON.
    - Do not include Markdown or explanations outside JSON.
    OUTPUT FORMAT:
    {
        "personal_information": {},
        "professional_summary": null,
        "education": [],
        "technical_skills": [],
        "soft_skills": [],
        "work_experience": [],
        "projects": [],
        "certifications": [],
        "achievements": [],
        "additional_information": {}
    }
    RESUME TEXT:
    {context}
    """),
        ("human","{query}")
    ])
    final_prompt = prompt.invoke({
        "context":context,
        "query":state['input']
    })
    response = get_llm().invoke(final_prompt)
    return {"resume_out":response.content}

def resume_builder(state:State):
    prompt = f"""
    You are ElvoCareer's Resume Builder Agent.
Create a professional, ATS-friendly resume using the
    user's career profile, parsed resume and target job requirements.
    Your responsibilities:
    1. Organize information into professional resume sections.
    2. Highlight relevant skills, education and experience.
    3. Rewrite descriptions into clear, impactful bullet points.
    4. Incorporate relevant job-description keywords naturally.
    5. Prioritize achievements and projects relevant to the target role.
    6. Maintain clean formatting and professional language.
    RULES:
    - Never fabricate experience, skills, qualifications or achievements.
    - Never invent metrics or employment dates.
    - Preserve the user's actual accomplishments.
    - Exclude irrelevant or unsupported information.
    - Use placeholders for essential missing information.
    - Return the complete resume in Markdown.
    CAREER PROFILE:
    {state["carr_out"]}
    PARSED RESUME:
    {state["resume_out"]}
    TARGET JOB REQUIREMENTS:
    {state["input"]}
    """
    response = get_llm().invoke(prompt)
    return {"build_out":response.content}

def ats_analyzer(state: State):
    prompt = f"""
    You are ElvoCareer's ATS Analyzer Agent.
    Evaluate the user's resume against the target job requirements.
    Analyze:
    1. Keyword matching.
    2. Required and matching skills.
    3. Missing or unmentioned skills.
    4. Resume structure and formatting.
    5. Education and experience relevance.
    6. ATS compatibility score (0-100).
    7. Specific improvement recommendations.
    RULES:
    - Never invent user qualifications or experience.
    - Distinguish missing information from confirmed lack of skills.
    - Do not reward keyword stuffing.
    - Base evaluation only on the supplied resume and job requirements.
    - Treat the score as an estimate, not a hiring guarantee.
    - Return ONLY valid JSON.
    OUTPUT:
    {{
        "ats_score": 0,
        "matching_keywords": [],
        "missing_keywords": [],
        "matching_skills": [],
        "missing_skills": [],
        "formatting_issues": [],
        "strengths": [],
        "recommendations": []
    }}
    RESUME:
    {state["build_out"]}
    JOB REQUIREMENTS:
    {state["input"]}
    """
    
    response = get_llm().invoke(prompt)
    return {"ats_out": response.content}

def jd_analyzer(state:State):
    prompt = f"""
        You are ElvoCareer's Job Description Analyzer Agent.
    Analyze the supplied job description and extract:
    1. Job title, company, location and employment type.
    2. Required technical skills, languages, frameworks and tools.
    3. Preferred skills and qualifications.
    4. Education and experience requirements.
    5. Required soft skills.
    6. Main responsibilities.
    7. Mandatory vs preferred requirements.
    8. Key ATS keywords.
    RULES:
    - Extract only information present in the description.
    - Never invent requirements or company details.
    - Separate mandatory and preferred qualifications.
    - Preserve important details.
    - Return ONLY valid JSON.
    OUTPUT:
    {{
        "job_title": null,
        "company": null,
        "location": null,
        "employment_type": null,
        "technical_skills": [],
        "preferred_skills": [],
        "education_requirements": [],
        "experience_requirements": [],
        "soft_skills": [],
        "responsibilities": [],
        "mandatory_requirements": [],
        "preferred_requirements": [],
        "ats_keywords": []
    }}
    JOB DESCRIPTION:
    {state["input"]}
    """
    response = get_llm().invoke(prompt)
    return {"jd_out":response.content}

def fetch_jobs(keyword, geo="anywhere", count=50):
    url = "https://jobicy.com/api/jobs"

    params = {
        "count": count,
        "tag": keyword,
        "geo": geo
    }

    response = requests.get(url, params=params, timeout=30)
    response.raise_for_status()

    return response.json().get("jobs", [])

def job_matching(state: State):
    jobs = fetch_jobs(
        keyword=state["job_query"],
        geo=state.get("geo", "anywhere")
    )

    if not jobs:
        return {"match_out": "No matching jobs found."}

    # Keep only useful information for the LLM
    job_data = [
        {
            "id": j.get("id"),
            "title": j.get("jobTitle"),
            "company": j.get("companyName"),
            "location": j.get("jobGeo"),
            "type": j.get("jobType"),
            "level": j.get("jobLevel"),
            "description": j.get("jobDescription"),
            "url": j.get("url")
        }
        for j in jobs
    ]

    prompt = f"""
You are ElvoCareer's Job Matching Agent.

Compare the user's career profile against these real job listings.

Evaluate:
1. Skills compatibility.
2. Education compatibility.
3. Experience compatibility.
4. Career relevance.
5. Estimated match score (0-100).

Rank the best matching jobs.

RULES:
- Only recommend jobs provided in the listings.
- Never invent job details.
- Explain matching and missing skills.
- Preserve company names and application URLs.
- Do not treat missing profile information as proof
  that the user lacks a qualification.
- Return ONLY valid JSON.

USER PROFILE:
{state["carr_out"]}

JOB LISTINGS:
{job_data}
"""

    response = get_llm().invoke(prompt)
    return {"match_out": response.content}

def cover_letter(state: State):
    prompt = f"""
You are ElvoCareer's Cover Letter Agent.

Generate a professional, personalized cover letter
for the user's target job.

Use:
1. User's career profile.
2. Relevant education and qualifications.
3. Relevant skills and projects.
4. Work experience and achievements.
5. Target job description and company details.

RULES:
- Tailor the letter to the specific position.
- Highlight relevant strengths and accomplishments.
- Use professional, natural language.
- Avoid generic statements and unnecessary repetition.
- Never invent experience, achievements or qualifications.
- Never fabricate reasons for wanting to join a company.
- Keep it concise (250-400 words).
- Return ONLY the completed cover letter in Markdown.

CAREER PROFILE:
{state["carr_out"]}

RESUME:
{state["resume_out"]}

JOB DESCRIPTION:
{state["jd_out"]}
"""
    response = get_llm().invoke(prompt)
    return {"cover_out": response.content}

def interview_prep(state:State):
    prompt = f"""
You are ElvoCareer's Interview Preparation Agent.

Prepare the user for an interview for their target position.

Generate:
1. Technical questions with clear, detailed sample answers.
2. Behavioral questions with professional sample answers.
3. Scenario-based questions relevant to the role.
4. Follow-up questions to test deeper understanding.
5. Important technical topics to revise.
6. Practical interview tips.

RULES:
- Tailor all questions to the job description.
- Personalize answers using the user's actual skills, projects and experience.
- Never fabricate qualifications or achievements.
- Include beginner, intermediate and advanced questions.
- Make answers realistic, concise and easy to understand.
- Use the STAR method for behavioral answer examples.
- Organize everything into clear sections.
- Return the complete interview preparation guide in Markdown.

CAREER PROFILE:
{state["carr_out"]}

RESUME:
{state["resume_out"]}

JOB DESCRIPTION:
{state["jd_out"]}"""
    response = get_llm().invoke(prompt)
    return {"prep_out":response.content}

def career_roadmap(state:State):
    prompt = f"""
    You are ElvoCareer's Career Roadmap Agent.

Create a personalized career development roadmap to help the user achieve their target career.

Generate:
1. Career path with clear progression stages.
2. Essential technical and soft skills to develop.
3. Recommended courses, certifications and learning resources.
4. Practical projects to build relevant experience.
5. Internship and work experience recommendations.
6. Short-term, medium-term and long-term milestones.
7. Estimated timelines for each development stage.

RULES:
- Personalize the roadmap using the user's career profile.
- Prioritize skills identified in the skills gap analysis.
- Use career research and job requirements to guide recommendations.
- Make milestones realistic and achievable.
- Prioritize practical experience alongside theoretical learning.
- Never assume the user already has skills they haven't demonstrated.
- Avoid unrealistic guarantees about employment or career progression.
- Organize the roadmap into clear stages.
- Return the complete career roadmap in Markdown.

CAREER PROFILE:
{state["carr_out"]}

SKILLS GAP ANALYSIS:
{state["gap_out"]}

JOB DESCRIPTION:
{state["jd_out"]}

CAREER RESEARCH:
{state["research_out"]}
    """
    response = get_llm().invoke(prompt)
    return {"road_out":response.content}


def fetch_careers(keyword, limit=20):

    url = "https://nuecareer.com/api/v1/careers"

    params = {
        "q": keyword,
        "limit": limit
    }

    response = requests.get(url, params=params, timeout=30)
    response.raise_for_status()

    return response.json()

def career_research(state:State):
    prompt = f"""
    You are ElvoCareer's Career Research Agent.

Conduct a comprehensive career research analysis using the retrieved career data.

Analyze:
1. Career overview and responsibilities.
2. Required technical and soft skills.
3. Education and qualification requirements.
4. Salary ranges and earning potential.
5. Employment growth and job-market demand.
6. Career opportunities and specializations.
7. Industry trends and future opportunities.
8. Recommended certifications and learning resources.

RULES:
- Base factual claims on the retrieved data.
- Never invent salary figures, statistics or qualifications.
- Clearly identify unavailable information.
- Distinguish US-specific statistics from global information.
- Explain the career's potential opportunities and challenges.
- Provide practical, actionable recommendations.
- Include the data's geographical context.
- Return a structured research report in Markdown.

CAREER DATA:
{fetch_careers(state["input"])}
    """

    response = get_llm().invoke(prompt)
    return {"research_out":response.content}

def portfolio_builder(state:State):
    prompt = f"""
    You are ElvoCareer's Portfolio Builder Agent.

Create a professional, personalized portfolio showcasing the user's qualifications, skills, projects and professional experience.

Generate:
1. Professional introduction and biography.
2. Technical and soft skills section.
3. Education and qualifications.
4. Work experience and internships.
5. Detailed project showcase with descriptions, technologies and contributions.
6. Certifications, achievements and awards.
7. GitHub, LinkedIn and other professional links.
8. Professional summary and career objectives.

RULES:
- Use only information provided in the user's profile and resume.
- Never fabricate projects, experience, skills or achievements.
- Highlight the user's strongest and most relevant work.
- Write compelling but natural professional descriptions.
- Organize the portfolio into clear sections.
- Use placeholders for missing links or essential information.
- Make the portfolio suitable for a professional website.
- Return the complete portfolio in Markdown.

CAREER PROFILE:
{state["carr_out"]}

PARSED RESUME:
{state["resume_out"]}

CAREER RESEARCH:
{state["research_out"]}
    """

    response = get_llm().invoke(prompt)
    return {"port_out":response.content}

AGENTS = [
    "career_profile",
    "gap_analyzer",
    "resume_intelligence",
    "resume_builder",
    "ats_analyzer",
    "jd_analyzer",
    "job_matching",
    "cover_letter",
    "interview_prep",
    "career_roadmap",
    "career_research",
    "portfolio_builder"
]

def supervisor(state: State):

    if state.get("plan"):
        completed = state.get("completed", [])

        remaining = [
            agent for agent in state["plan"]
            if agent not in completed
        ]

        return {
            "next_agent": remaining[0] if remaining else "END"
        }

    prompt = f"""
You are ElvoCareer's Central Orchestration Supervisor.

Analyze the user's request and select the agents
required to complete it.

AVAILABLE AGENTS:
{AGENTS}

USER REQUEST:
{state["input"]}

AVAILABLE USER DATA:
Resume provided: {bool(state.get("resume_text"))}
Job description provided: {bool(state.get("job_description"))}
Career query provided: {bool(state.get("target_career"))}
Job search query provided: {bool(state.get("job_query"))}

ROUTING RULES:

- Career Profile: Extract and structure career information.
- Skills Gap Analyzer: Compare existing skills with career requirements.
- Resume Parsing: Parse uploaded resume information.
- Resume Builder: Create or tailor a resume.
- ATS Analyzer: Evaluate resume compatibility.
- JD Analyzer: Analyze a supplied job description.
- Job Matching: Find and rank real job listings.
- Cover Letter: Generate a tailored cover letter.
- Interview Prep: Prepare for a specific job interview.
- Career Roadmap: Create a personalized career plan.
- Career Research: Research a target occupation.
- Portfolio Builder: Create a professional portfolio.

DEPENDENCIES:
- Resume Builder needs Career Profile and Resume Parsing.
- ATS Analyzer needs a resume and job requirements.
- Skills Gap Analyzer needs Career Profile and career/job requirements.
- Job Matching needs Career Profile.
- Cover Letter needs Career Profile, Resume Parsing and JD Analyzer.
- Interview Prep needs Career Profile, Resume Parsing and JD Analyzer.
- Career Roadmap needs Career Profile, Skills Gap Analyzer and Career Research.
- Portfolio Builder needs Career Profile and Resume Parsing.

Select only necessary agents.
Include dependencies when their required input is available.
Do not select unrelated agents.
Do not repeat agents.
Order agents so their dependencies execute first.

Return ONLY valid JSON:
{"plan": ["agent_name_1", "agent_name_2"]}
"""

    response = get_llm().invoke(prompt)

    try:
        plan = json.loads(response.content)["plan"]
        plan = list(dict.fromkeys(
            agent for agent in plan if agent in AGENTS
        ))
    except (json.JSONDecodeError, KeyError, TypeError):
        plan = []

    return {
        "plan": plan,
        "completed": [],
        "next_agent": plan[0] if plan else "END"
    }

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

def run_agent(agent_name, agent_function):

    def execute(state: State):

        completed = state.get("completed", []).copy()
        try:
            result = agent_function(state)
        except Exception as exc:  # keep the pipeline alive; surface a readable note
            out_key = AGENT_OUT_KEYS.get(agent_name, f"{agent_name}_out")
            result = {out_key: f"[Agent '{agent_name}' could not complete: {type(exc).__name__}. Please retry.]"}

        completed.append(agent_name)

        return {
            **result,
            "completed": completed
        }

    return execute

agent_nodes = {
    "career_profile": career_profile_agent,
    "gap_analyzer": gap_analyzer,
    "resume_intelligence": resume_intelligence,
    "resume_builder": resume_builder,
    "ats_analyzer": ats_analyzer,
    "jd_analyzer": jd_analyzer,
    "job_matching": job_matching,
    "cover_letter": cover_letter,
    "interview_prep": interview_prep,
    "career_roadmap": career_roadmap,
    "career_research": career_research,
    "portfolio_builder": portfolio_builder
}

workflow = StateGraph(State)

workflow.add_node("supervisor", supervisor)

for name, function in agent_nodes.items():
    workflow.add_node(
        name,
        run_agent(name, function)
    )
def route_agent(state: State):
    return state["next_agent"]
routing_map = {
    name: name for name in AGENTS
}

routing_map["END"] = END

workflow.add_conditional_edges(
    "supervisor",
    route_agent,
    routing_map
)
for name in AGENTS:
    workflow.add_edge(name, "supervisor")
workflow.add_edge(START, "supervisor")

graph = workflow.compile()
import os
from crewai import Agent, Task, Crew, Process, LLM
from langchain_core.tools import tool
import psycopg2
from dotenv import load_dotenv

load_dotenv()

# --- THE FIX: Bridge to Groq ---
# Ensure litellm is installed. The 'groq/' prefix requires it.
my_llm = LLM(
    model="groq/llama-3.3-70b-versatile",
    api_key=os.getenv("GROQ_API_KEY"),
    temperature=0
)

@tool("Fetch Target Telemetry")
def fetch_telemetry(session_id: str) -> str:
    """Queries the database for movement history and speeds."""
    try:
        conn = psycopg2.connect(os.getenv("DB_URL"))
        cur = conn.cursor()
        query = "SELECT speed, created_at FROM telemetry WHERE session_id = %s LIMIT 20"
        cur.execute(query, (session_id,))
        rows = cur.fetchall()
        cur.close()
        conn.close()
        return f"Data: {rows}" if rows else "No data found."
    except Exception as e:
        return f"DB Error: {str(e)}"

# Define Agents with the native LLM wrapper
data_analyst = Agent(
    role='Geospatial Analyst',
    goal='Analyze movements for anomalies.',
    backstory='GIS specialist.',
    llm=my_llm,
    tools=[fetch_telemetry],
    verbose=True
)

tactical_scribe = Agent(
    role='Intelligence Officer',
    goal='Write tactical debriefs.',
    backstory='Military reporting expert.',
    llm=my_llm,
    verbose=True
)

def generate_ai_debrief(session_id: str):
    analyze_task = Task(
        description=f"Analyze telemetry for {session_id}.",
        expected_output="Bullet points of movement facts.",
        agent=data_analyst
    )
    
    write_task = Task(
        description="Write a 2-paragraph debrief based on the analysis.",
        expected_output="Markdown report.",
        agent=tactical_scribe,
        context=[analyze_task]
    )

    crew = Crew(
        agents=[data_analyst, tactical_scribe],
        tasks=[analyze_task, write_task],
        process=Process.sequential
    )

    return str(crew.kickoff())
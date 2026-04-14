import os
import psycopg2
from dotenv import load_dotenv
from crewai import Agent, Task, Crew, Process, LLM
from crewai.tools import BaseTool
from pydantic import Field

load_dotenv()

# --- 1. LLM CONFIGURATION ---
# Using the native LLM wrapper to satisfy internal requirements
my_llm = LLM(
    model="groq/llama-3.3-70b-versatile",
    api_key=os.getenv("GROQ_API_KEY"),
    temperature=0
)

# --- 2. NATIVE CREWAI TOOL ---
class TelemetryTool(BaseTool):
    name: str = "Fetch_Target_Telemetry"
    description: str = "Useful for fetching movement history and speeds of a target session ID."

    def _run(self, session_id: str) -> str:
        """This is the method CrewAI calls. It must be named _run"""
        try:
            conn = psycopg2.connect(os.getenv("DB_URL"))
            cur = conn.cursor()
            query = "SELECT speed, created_at FROM telemetry WHERE session_id = %s LIMIT 20"
            cur.execute(query, (session_id,))
            rows = cur.fetchall()
            cur.close()
            conn.close()
            
            if not rows:
                return f"No data found for session {session_id}."
            return f"Telemetry Data: {rows}"
        except Exception as e:
            return f"Database Error: {str(e)}"

# Instantiate the tool object
telemetry_tool = TelemetryTool()

# --- 3. AGENT DEFINITION ---
data_analyst = Agent(
    role='Geospatial Analyst',
    goal='Analyze telemetry for movement anomalies and tactical patterns.',
    backstory='Expert GIS specialist trained in identifying suspicious transit behavior.',
    llm=my_llm,
    tools=[telemetry_tool],
    verbose=True,
    allow_delegation=False
)

tactical_scribe = Agent(
    role='Intelligence Officer',
    goal='Draft professional tactical debriefs in Markdown format.',
    backstory='Specialist in military-grade executive summaries and mission reports.',
    llm=my_llm,
    verbose=True
)

# --- 4. EXECUTION LOGIC ---
def generate_ai_debrief(session_id: str):
    analyze_task = Task(
        description=f"Analyze the telemetry for session {session_id}. Identify top speeds and loitering.",
        expected_output="A list of tactical facts and movement anomalies.",
        agent=data_analyst
    )
    
    write_task = Task(
        description="Write a 2-paragraph mission debrief based on the analysis.",
        expected_output="A Markdown formatted tactical report.",
        agent=tactical_scribe,
        context=[analyze_task]
    )

    crew = Crew(
        agents=[data_analyst, tactical_scribe],
        tasks=[analyze_task, write_task],
        process=Process.sequential
    )

    result = crew.kickoff()
    return str(result)
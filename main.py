import os
import time
from uuid import uuid4
from typing import Dict, List
import asyncio
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader
import psycopg2 
from datetime import datetime
import math
from agents import generate_ai_debrief  # Import the CrewAI function
from dotenv import load_dotenv
from fastapi.concurrency import run_in_threadpool
import contextlib
from agent_streamer import WebSocketWriter

# Load the variables from .env into the system environment
load_dotenv()

# Access them using os.getenv
DB_URL = os.getenv("DB_URL")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

# Check if they loaded correctly (optional safety check)
if not DB_URL or not GROQ_API_KEY:
    raise ValueError("CRITICAL: Environment variables not found. Check your .env file.")

app = FastAPI()

DB_URL = os.getenv("DB_URL")

# --- THE MANUAL JINJA FIX ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_DIR = os.path.join(BASE_DIR, "templates")

# We build the engine manually to bypass the 'unhashable' cache bug
jinja_env = Environment(loader=FileSystemLoader(TEMPLATE_DIR))

def render_template(template_name: str, context: dict):
    template = jinja_env.get_template(template_name)
    return template.render(context)

# --- CONNECTION MANAGER (Same as before) ---
class ConnectionManager:
    def __init__(self):
        self.active_sessions: Dict[str, List[WebSocket]] = {}
        self.session_info: Dict[str, dict] = {}

    async def connect(self, websocket: WebSocket, session_id: str):
        await websocket.accept()
        if session_id not in self.active_sessions:
            self.active_sessions[session_id] = []
            self.session_info[session_id] = {"start_time": time.time(), "pings": 0}
        self.active_sessions[session_id].append(websocket)

    def disconnect(self, websocket: WebSocket, session_id: str):
        if session_id in self.active_sessions:
            if websocket in self.active_sessions[session_id]:
                self.active_sessions[session_id].remove(websocket)
            if not self.active_sessions[session_id]:
                del self.active_sessions[session_id]
                del self.session_info[session_id]

    async def broadcast(self, session_id: str, message: dict):
        if session_id in self.active_sessions:
            self.session_info[session_id]["pings"] += 1
            for connection in self.active_sessions[session_id]:
                try:
                    await connection.send_json(message)
                except:
                    pass

manager = ConnectionManager()

# --- UPDATED ROUTES ---
# --- WEBSOCKET ENGINE (Move this above your @app.get routes) ---
def save_to_db(session_id, data):
    # 1. Basic Existence Check
    if 'lat' not in data or 'lng' not in data:
        print("Skipping DB save: Missing coordinates")
        return

    # 2. Speed Spike Filter (MOVE THIS TO THE TOP)
    # Don't even bother connecting to the DB if the data is a glitch
    speed_ms = data.get('speed', 0) or 0
    if speed_ms > 45: 
        print(f"⚠️ GLITCH DETECTED: Speed spike ({speed_ms} m/s). Skipping save.")
        return

    # 3. Geofence Logic
    is_breach = check_geofence(data['lat'], data['lng'])
    if is_breach:
        print(f"⚠️ GEOFENCE BREACH: Session {session_id} entered Restricted Zone!")
        data['alert'] = 'breach' # This passes the alert back to the WebSocket loop

    conn = None
    try:
        # 4. Database Operation
        conn = psycopg2.connect(DB_URL)
        cur = conn.cursor()
        
        query = """
        INSERT INTO telemetry (session_id, speed, heading, location)
        VALUES (%s, %s, %s, ST_SetSRID(ST_Point(%s, %s), 4326))
        """
        cur.execute(query, (
            session_id, 
            speed_ms, 
            data.get('heading', 0),
            data['lng'], 
            data['lat']
        ))
        
        conn.commit()
        cur.close()
    except Exception as e:
        print(f"CRITICAL Database Error: {e}")
    finally:
        if conn:
            conn.close()

@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await manager.connect(websocket, session_id)
    # Get the current event loop
    loop = asyncio.get_running_loop()
    
    try:
        while True:
            data = await websocket.receive_json()
            
            if data.get("action") == "generate_report":
                # Pass the loop to the writer
                stream = WebSocketWriter(session_id, manager, loop)
                
                with contextlib.redirect_stdout(stream):
                    # run_in_threadpool handles the thread switching for you
                    report = await run_in_threadpool(generate_ai_debrief, session_id)
                
                await manager.broadcast(session_id, {
                    "type": "final_report",
                    "content": report
                })
                continue
            # --- EXISTING: Telemetry Logic ---
            if check_geofence(data['lat'], data['lng']):
                data['alert'] = "breach"
            else:
                data['alert'] = "safe"
            
            asyncio.create_task(asyncio.to_thread(save_to_db, session_id, data))
            await manager.broadcast(session_id, data)

    except Exception as e:
        print(f"WebSocket Error: {e}")
        manager.disconnect(websocket, session_id)

@app.get("/", response_class=HTMLResponse)
async def get_dashboard(request: Request):
    # Manually render the HTML string
    content = render_template("dashboard.html", {"request": request})
    return HTMLResponse(content=content)

@app.get("/track/{session_id}", response_class=HTMLResponse)
async def get_tracker(request: Request, session_id: str):
    # Manually render and inject the session_id
    content = render_template("tracker.html", {
        "request": request, 
        "session_id": session_id
    })
    return HTMLResponse(content=content)

@app.get("/generate-link")
async def generate_link():
    session_id = str(uuid4())
    return {"session_id": session_id, "tracker_url": f"/track/{session_id}"}

@app.get("/history/{session_id}")
async def get_history(session_id: str):
    """
    Fetches all previous coordinates for a specific session 
    from Supabase and sends them to the Dashboard.
    """
    conn = None
    try:
        # Use the same connection logic as your save_to_db function
        conn = psycopg2.connect(DB_URL)
        cur = conn.cursor()
        
        # We extract Lat/Lng from the PostGIS geography 'location' column
        query = """
        SELECT 
            ST_Y(location::geometry) as lat, 
            ST_X(location::geometry) as lng, 
            speed, 
            created_at
        FROM telemetry 
        WHERE session_id = %s 
        ORDER BY created_at ASC
        """
        
        cur.execute(query, (session_id,))
        rows = cur.fetchall()
        
        # Format the data into a list of dictionaries for JavaScript
        history_data = [
            {
                "lat": r[0], 
                "lng": r[1], 
                "speed": r[2], 
                "time": r[3].isoformat()
            } for r in rows
        ]
        
        cur.close()
        return history_data

    except Exception as e:
        print(f"History Fetch Error: {e}")
        return {"error": "Could not retrieve history", "details": str(e)}
    finally:
        if conn:
            conn.close()


def check_geofence(lat1, lon1):
    # --- CONFIGURATION ---
    TARGET_LAT = 24.85631  # Change this to your target
    TARGET_LNG = 67.04774  # Change this to your target
    RADIUS_METERS = 100   # Alert distance
    
    # --- HAVERSINE MATH (Pure Python) ---
    R = 6371000  # Radius of the Earth in meters
    phi1 = math.radians(lat1)
    phi2 = math.radians(TARGET_LAT)
    
    delta_phi = math.radians(TARGET_LAT - lat1)
    delta_lambda = math.radians(TARGET_LNG - lon1)
    
    a = math.sin(delta_phi / 2)**2 + \
        math.cos(phi1) * math.cos(phi2) * \
        math.sin(delta_lambda / 2)**2
    
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    distance = R * c
    
    return distance < RADIUS_METERS

@app.get("/mission-report/{session_id}")
async def generate_mission_report(session_id: str):
    # This triggers the CrewAI workflow
    # It might take 10-15 seconds for the LLMs to talk to each other
    ai_report = generate_ai_debrief(session_id)
    
    return {"status": "SUCCESS", "report": ai_report}
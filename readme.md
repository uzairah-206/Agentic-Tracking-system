🛰️ Agentic Command Center
An AI-powered geospatial tracking system that transforms raw telemetry into tactical intelligence.

Key Engineering Highlights:

Multi-Agent Orchestration: Utilizes CrewAI to manage a Geospatial Analyst and an Intelligence Officer for automated data interpretation.

High-Concurrency Backend: Built with FastAPI and WebSockets, using Thread-Safe streaming to pipe AI thought processes from synchronous threads to asynchronous client frontends.

Low-Latency Inference: Powered by Groq (Llama 3.3 70B) for near-instant tactical debrief generation.

Real-Time Visualization: Custom Leaflet.js dashboard with HUD telemetry and Geofence breach alerting.
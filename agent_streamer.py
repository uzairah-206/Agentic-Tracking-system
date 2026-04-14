import asyncio
import io

class WebSocketWriter(io.StringIO):
    def __init__(self, session_id, manager, loop):
        super().__init__()
        self.session_id = session_id
        self.manager = manager
        self.loop = loop  # Store the main event loop

    def write(self, data):
        if data.strip():
            # This is the secret sauce: 
            # Schedule the broadcast on the main event loop from this thread
            asyncio.run_coroutine_threadsafe(
                self.manager.broadcast(self.session_id, {
                    "type": "agent_log",
                    "message": data.strip()
                }), 
                self.loop
            )
        return super().write(data)
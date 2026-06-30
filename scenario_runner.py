"""
Scenario Runner
Orchestrates a single end-to-end test call:
1. Starts the webhook server (if not already running)
2. Registers the session
3. Places the outbound call via Twilio
4. Waits for completion
5. Downloads recordings
6. Returns results for bug analysis
"""

import asyncio
import logging
import os
import threading
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger("pgai.scenario_runner")


class ScenarioRunner:
    def __init__(self, call_manager):
        self.call_manager = call_manager
        self._server_thread: Optional[threading.Thread] = None
        self._server_started = False

    def _ensure_server_running(self):
        """Start the webhook server in a background thread if not already running."""
        if self._server_started:
            return

        from webhook_server import app, active_sessions
        import uvicorn

        port = int(os.getenv("WEBHOOK_PORT", "8080"))

        def run_server():
            uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning")

        self._server_thread = threading.Thread(target=run_server, daemon=True)
        self._server_thread.start()
        self._server_started = True

        # Give the server a moment to start
        time.sleep(2)
        logger.info(f"Webhook server started on port {port}")

    async def run(self, scenario_name: str, scenario: dict) -> dict:
        """
        Run a single scenario end-to-end.
        Returns a dict with call_sid, transcript, recordings, and analysis.
        """
        logger.info(f"Starting scenario: {scenario_name}")
        logger.info(f"  Goal: {scenario.get('goal', 'N/A')}")
        logger.info(f"  Focus: {scenario.get('test_focus', 'N/A')}")

        # Ensure webhook server is running
        self._ensure_server_running()

        # Import session registry from webhook server
        from webhook_server import active_sessions

        # Place the call
        call_sid = self.call_manager.place_call(scenario_name, active_sessions)
        logger.info(f"Call placed: {call_sid}")

        # Wait for it to start ringing/connecting
        await asyncio.sleep(5)

        # Wait for call completion (blocking but in executor to not block event loop)
        loop = asyncio.get_event_loop()
        session = await loop.run_in_executor(
            None,
            self.call_manager.wait_for_call_completion,
            call_sid,
            active_sessions,
            int(scenario.get("expected_duration", 120)) + 60,
        )

        # Give Twilio a moment to finalize recordings
        logger.info("Waiting for recordings to be available...")
        await asyncio.sleep(15)

        # Download recordings
        recording_paths = []
        recording_urls = self.call_manager.get_recording_urls(call_sid)
        for i, url in enumerate(recording_urls):
            suffix = "_dual" if i == 0 else f"_{i}"
            path = Path("recordings") / f"{call_sid}{suffix}.mp3"
            downloaded = self.call_manager.download_recording(url, call_sid)
            if downloaded:
                recording_paths.append(str(downloaded))

        # Load transcript
        transcript_path = Path("transcripts") / f"{call_sid}.json"
        transcript = {}
        if transcript_path.exists():
            import json
            with open(transcript_path) as f:
                transcript = json.load(f)

        result = {
            "call_sid": call_sid,
            "scenario_name": scenario_name,
            "scenario": scenario,
            "session": session,
            "transcript": transcript,
            "recording_paths": recording_paths,
            "recording_urls": recording_urls,
            "status": session.get("call_status", "unknown"),
        }

        logger.info(f"Scenario complete: {scenario_name} | Status: {result['status']}")
        if transcript.get("events"):
            logger.info(f"  Turns: {len(transcript['events'])}")

        return result

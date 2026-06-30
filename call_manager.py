"""
Call Manager
Handles placing outbound calls via Twilio and tracking call state.
Coordinates between the Twilio REST API and our webhook server.
"""

import asyncio
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from twilio.rest import Client as TwilioClient
from twilio.base.exceptions import TwilioRestException

logger = logging.getLogger("pgai.call_manager")

TARGET_NUMBER = "+18054398008"
CALL_TIMEOUT_SECONDS = 180  # 3 minutes max per call


class CallManager:
    def __init__(self):
        self.account_sid = os.getenv("TWILIO_ACCOUNT_SID")
        self.auth_token = os.getenv("TWILIO_AUTH_TOKEN")
        self.from_number = os.getenv("TWILIO_PHONE_NUMBER")
        self.webhook_base = os.getenv("PUBLIC_WEBHOOK_URL", "").rstrip("/")

        self.client = TwilioClient(self.account_sid, self.auth_token)
        self.active_calls: dict[str, dict] = {}

    def place_call(self, scenario_name: str, session_registry: dict) -> str:
        """
        Place an outbound call to the PGAI test line.
        Returns the call SID.
        """
        webhook_url = f"{self.webhook_base}/twiml/outbound"
        status_callback = f"{self.webhook_base}/twiml/status"

        logger.info(f"Placing call for scenario: {scenario_name}")
        logger.info(f"  From: {self.from_number}")
        logger.info(f"  To:   {TARGET_NUMBER}")
        logger.info(f"  Webhook: {webhook_url}")

        try:
            call = self.client.calls.create(
                to=TARGET_NUMBER,
                from_=self.from_number,
                url=webhook_url,
                status_callback=status_callback,
                status_callback_event=["initiated", "ringing", "answered", "completed"],
                record=True,  # Record both legs
                recording_channels="dual",  # Separate agent and bot audio
                recording_status_callback=f"{self.webhook_base}/twiml/recording",
                timeout=30,  # Ring timeout in seconds
            )

            call_sid = call.sid
            logger.info(f"Call placed successfully. SID: {call_sid}")

            self.active_calls[call_sid] = {
                "call_sid": call_sid,
                "scenario_name": scenario_name,
                "status": call.status,
                "started_at": time.time(),
            }

            # Register in webhook server's session registry
            session_registry[call_sid] = {
                "call_sid": call_sid,
                "scenario_name": scenario_name,
                "started_at": time.time(),
                "ended": False,
            }

            return call_sid

        except TwilioRestException as e:
            logger.error(f"Twilio error placing call: {e}")
            raise

    def get_call_status(self, call_sid: str) -> str:
        """Fetch current call status from Twilio."""
        try:
            call = self.client.calls(call_sid).fetch()
            return call.status
        except TwilioRestException as e:
            logger.error(f"Error fetching call status for {call_sid}: {e}")
            return "unknown"

    def end_call(self, call_sid: str):
        """Force-end a call via Twilio API."""
        try:
            self.client.calls(call_sid).update(status="completed")
            logger.info(f"Call {call_sid} ended via REST API")
        except TwilioRestException as e:
            logger.error(f"Error ending call {call_sid}: {e}")

    def wait_for_call_completion(
        self,
        call_sid: str,
        session_registry: dict,
        timeout: int = CALL_TIMEOUT_SECONDS,
    ) -> dict:
        """
        Poll until the call completes or times out.
        Returns final session data.
        """
        start = time.time()
        terminal_statuses = {"completed", "busy", "failed", "no-answer", "canceled"}

        logger.info(f"Waiting for call {call_sid} to complete (max {timeout}s)...")

        while time.time() - start < timeout:
            # Check our local session first (set by webhook)
            session = session_registry.get(call_sid, {})
            if session.get("ended"):
                logger.info(f"Call {call_sid} ended (detected via webhook)")
                break

            # Also poll Twilio for status
            status = self.get_call_status(call_sid)
            if status in terminal_statuses:
                logger.info(f"Call {call_sid} completed with status: {status}")
                if call_sid in self.active_calls:
                    self.active_calls[call_sid]["status"] = status
                if call_sid in session_registry:
                    session_registry[call_sid]["ended"] = True
                    session_registry[call_sid]["call_status"] = status
                break

            elapsed = int(time.time() - start)
            if elapsed % 15 == 0:
                logger.info(f"Still waiting... {elapsed}s elapsed | Call status: {status}")

            time.sleep(3)
        else:
            logger.warning(f"Call {call_sid} timed out after {timeout}s, forcing completion")
            self.end_call(call_sid)

        return session_registry.get(call_sid, {})

    def get_recording_urls(self, call_sid: str) -> list[str]:
        """Get recording URLs for a completed call."""
        try:
            recordings = self.client.recordings.list(call_sid=call_sid)
            urls = []
            for rec in recordings:
                url = f"https://api.twilio.com{rec.uri.replace('.json', '.mp3')}"
                urls.append(url)
                logger.info(f"Recording found: {url}")
            return urls
        except TwilioRestException as e:
            logger.error(f"Error fetching recordings for {call_sid}: {e}")
            return []

    def download_recording(self, url: str, call_sid: str) -> Optional[Path]:
        """Download a recording from Twilio to local storage."""
        import requests

        output_path = Path("recordings") / f"{call_sid}.mp3"
        logger.info(f"Downloading recording for {call_sid}...")

        try:
            response = requests.get(
                url,
                auth=(self.account_sid, self.auth_token),
                stream=True,
                timeout=60,
            )
            response.raise_for_status()

            with open(output_path, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)

            logger.info(f"Recording saved: {output_path} ({output_path.stat().st_size} bytes)")
            return output_path

        except Exception as e:
            logger.error(f"Error downloading recording: {e}")
            return None

"""
Webhook Server
FastAPI server that:
1. Handles Twilio voice webhooks (TwiML responses)
2. Manages WebSocket streams for real-time audio bidirectional streaming
3. Routes audio between Twilio <-> OpenAI Realtime API
4. Captures recordings and transcripts

Twilio calls this server when the outbound call connects.
The server opens a WebSocket Media Stream to receive/send audio,
then connects that to OpenAI's Realtime API.
"""

import asyncio
import base64
import json
import logging
import os
import time
import threading
import wave
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Optional

import httpx
import websockets
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, HTTPException
from fastapi.responses import PlainTextResponse
import uvicorn

logger = logging.getLogger("pgai.webhook")

app = FastAPI(title="PGAI Voice Bot Webhook Server")

# Global registry: call_sid -> active session info
active_sessions: dict[str, dict] = {}

TARGET_NUMBER = "+18054398008"
OPENAI_REALTIME_URL = "wss://api.openai.com/v1/realtime"
OPENAI_MODEL = "gpt-realtime"


@app.get("/health")
async def health():
    return {"status": "ok", "active_sessions": len(active_sessions)}


@app.post("/twiml/outbound")
async def twiml_outbound(request: Request):
    """
    Twilio calls this when our outbound call is answered.
    We respond with TwiML that opens a Media Stream WebSocket.
    """
    form = await request.form()
    call_sid = form.get("CallSid", "unknown")
    call_status = form.get("CallStatus", "unknown")

    logger.info(f"Outbound call answered | SID={call_sid} | Status={call_status}")

    # Get the scenario for this call from our session registry
    session = active_sessions.get(call_sid, {})
    scenario_name = session.get("scenario_name", "general")

    webhook_base = os.getenv("PUBLIC_WEBHOOK_URL", "").rstrip("/")
    stream_url = f"{webhook_base}/ws/media/{call_sid}"
    # Twilio Media Streams require wss://
    stream_url_ws = stream_url.replace("https://", "wss://").replace("http://", "ws://")

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="{stream_url_ws}">
            <Parameter name="scenario" value="{scenario_name}" />
        </Stream>
    </Connect>
    <Pause length="60"/>
</Response>"""

    logger.debug(f"Responding with TwiML for {call_sid}: stream={stream_url_ws}")
    return PlainTextResponse(content=twiml, media_type="text/xml")


@app.post("/twiml/status")
async def twiml_status(request: Request):
    """Twilio status callback - fires on every call status change
    (initiated, ringing, in-progress, completed, etc), not just at the end."""
    form = await request.form()
    call_sid = form.get("CallSid", "unknown")
    call_status = form.get("CallStatus", "unknown")
    call_duration = form.get("CallDuration", "0")
    recording_url = form.get("RecordingUrl", "")

    logger.info(f"Call status update | SID={call_sid} | Status={call_status} | Duration={call_duration}s")

    # Only these statuses mean the call has actually finished.
    # "in-progress" just means the call connected -- marking "ended" here
    # caused the bot to think every call was already over the instant it
    # connected, before any conversation could happen.
    TERMINAL_STATUSES = {"completed", "busy", "failed", "no-answer", "canceled"}

    if call_sid in active_sessions:
        active_sessions[call_sid]["call_status"] = call_status
        active_sessions[call_sid]["call_duration"] = call_duration
        if recording_url:
            active_sessions[call_sid]["recording_url"] = recording_url
        if call_status in TERMINAL_STATUSES:
            active_sessions[call_sid]["ended"] = True

    return PlainTextResponse("OK")


@app.websocket("/ws/media/{call_sid}")
async def media_stream(websocket: WebSocket, call_sid: str):
    """
    Bidirectional WebSocket Media Stream handler.
    
    Audio flow:
    Twilio -> this WS -> OpenAI Realtime API
    OpenAI Realtime API -> this WS -> Twilio
    
    We intercept all audio for recording and use Claude's responses
    to drive the conversation forward.
    """
    await websocket.accept()
    logger.info(f"Media stream connected for call {call_sid}")

    session = active_sessions.get(call_sid, {})
    scenario_name = session.get("scenario_name", "general")
    patient_brain = session.get("patient_brain")  # Claude-based conversation driver

    # Audio buffers for recording both sides
    inbound_audio_chunks = []   # From Twilio (agent's voice)
    outbound_audio_chunks = []  # To Twilio (bot's voice)
    transcript_events = []
    stream_sid = None

    try:
        # Connect to OpenAI Realtime API (GA interface - no beta header needed)
        openai_ws_url = f"{OPENAI_REALTIME_URL}?model={OPENAI_MODEL}"
        openai_headers = {
            "Authorization": f"Bearer {os.getenv('OPENAI_API_KEY')}",
        }

        async with websockets.connect(openai_ws_url, additional_headers=openai_headers) as openai_ws:
            logger.info(f"Connected to OpenAI Realtime API for call {call_sid}")

            # Configure the OpenAI session
            session_config = build_openai_session_config(scenario_name, patient_brain)
            logger.info(f"[OPENAI SEND] session.update payload: {json.dumps(session_config)}")
            await openai_ws.send(json.dumps(session_config))

            async def receive_from_twilio():
                """Receive audio from Twilio, forward to OpenAI."""
                nonlocal stream_sid
                try:
                    async for message in websocket.iter_text():
                        data = json.loads(message)
                        event = data.get("event")

                        if event == "start":
                            stream_sid = data["start"]["streamSid"]
                            logger.info(f"Stream started: {stream_sid}")

                        elif event == "media":
                            # μ-law audio from Twilio -> forward to OpenAI
                            audio_payload = data["media"]["payload"]
                            inbound_audio_chunks.append(audio_payload)

                            # Send to OpenAI
                            audio_event = {
                                "type": "input_audio_buffer.append",
                                "audio": audio_payload,
                            }
                            await openai_ws.send(json.dumps(audio_event))

                        elif event == "stop":
                            logger.info(f"Stream stopped for {call_sid}")
                            # Commit the audio buffer to OpenAI
                            try:
                                await openai_ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
                            except Exception:
                                pass  # OpenAI WS may already be closing

                            # Save transcript NOW while we're still running cleanly.
                            # We do this here rather than in the finally block because
                            # Starlette/uvicorn tears down the async context during
                            # WebSocket disconnect, which silently kills the finally
                            # block before our synchronous file I/O can complete.
                            logger.info(f"[SAVE] Stream stop received — saving call data for {call_sid}")
                            save_call_data(
                                call_sid,
                                transcript_events,
                                inbound_audio_chunks,
                                outbound_audio_chunks,
                                scenario_name,
                            )
                            break

                except WebSocketDisconnect:
                    logger.info(f"Twilio WebSocket disconnected for {call_sid}")
                    # Also save on unexpected disconnect so we don't lose data
                    if transcript_events:
                        logger.info(f"[SAVE] WebSocket disconnect — saving {len(transcript_events)} events for {call_sid}")
                        save_call_data(call_sid, transcript_events, inbound_audio_chunks, outbound_audio_chunks, scenario_name)
                except Exception as e:
                    logger.error(f"Error receiving from Twilio: {e}")

            async def receive_from_openai():
                """Receive responses from OpenAI, forward audio back to Twilio."""
                # Accumulate transcript text per item_id since deltas arrive in pieces
                current_assistant_transcript = {"item_id": None, "text": ""}
                current_user_transcript = {"item_id": None, "text": ""}

                try:
                    async for message in openai_ws:
                        response = json.loads(message)
                        event_type = response.get("type", "")

                        # TEMPORARY DIAGNOSTIC: log every single event type and a
                        # snippet of its payload so we can see exactly what the GA
                        # API is sending back. Remove once transcripts work.
                        logger.info(f"[OPENAI RAW EVENT] {event_type} | {json.dumps(response)[:300]}")

                        # Patient bot's own speech transcript (what WE are saying)
                        if event_type == "response.output_audio_transcript.delta":
                            item_id = response.get("item_id")
                            if current_assistant_transcript["item_id"] != item_id:
                                current_assistant_transcript = {"item_id": item_id, "text": ""}
                            current_assistant_transcript["text"] += response.get("delta", "")

                        elif event_type == "response.output_audio_transcript.done":
                            if current_assistant_transcript["text"]:
                                transcript_events.append({
                                    "timestamp": time.time(),
                                    "role": "assistant",
                                    "text": current_assistant_transcript["text"],
                                })
                                logger.debug(f"[assistant]: {current_assistant_transcript['text'][:100]}")
                            current_assistant_transcript = {"item_id": None, "text": ""}

                        # PGAI agent's speech transcript (what the AGENT is saying, transcribed from input audio)
                        elif event_type == "conversation.item.input_audio_transcription.delta":
                            item_id = response.get("item_id")
                            if current_user_transcript["item_id"] != item_id:
                                current_user_transcript = {"item_id": item_id, "text": ""}
                            current_user_transcript["text"] += response.get("delta", "")

                        elif event_type == "conversation.item.input_audio_transcription.completed":
                            text = response.get("transcript", "") or current_user_transcript["text"]
                            if text:
                                transcript_events.append({
                                    "timestamp": time.time(),
                                    "role": "user",
                                    "text": text,
                                })
                                logger.debug(f"[user/agent]: {text[:100]}")
                            current_user_transcript = {"item_id": None, "text": ""}

                        elif event_type == "response.output_audio.delta":
                            # Send audio chunk back to Twilio
                            audio_delta = response.get("delta", "")
                            if audio_delta and stream_sid:
                                media_event = {
                                    "event": "media",
                                    "streamSid": stream_sid,
                                    "media": {"payload": audio_delta},
                                }
                                outbound_audio_chunks.append(audio_delta)
                                await websocket.send_text(json.dumps(media_event))

                        elif event_type == "response.done":
                            logger.debug(f"OpenAI response complete for {call_sid}")

                            # Check if the patient brain wants to end the call
                            if should_end_call(transcript_events, scenario_name):
                                logger.info(f"Patient brain decided to end call for scenario: {scenario_name}")
                                # Send hangup via Twilio REST API (not the WebSocket)
                                await end_call_via_api(call_sid)

                        elif event_type == "error":
                            error_msg = response.get("error", {})
                            logger.error(f"OpenAI Realtime error: {error_msg}")

                except Exception as e:
                    logger.error(f"Error receiving from OpenAI: {e}")

            # Run both directions concurrently
            await asyncio.gather(
                receive_from_twilio(),
                receive_from_openai(),
                return_exceptions=True,
            )

    except Exception as e:
        logger.error(f"Media stream error for {call_sid}: {e}")
    finally:
        # save_call_data() already runs at stream stop time (inside receive_from_twilio).
        # This finally block is kept as a last-resort fallback only.
        session = active_sessions.get(call_sid, {})
        if not session.get("transcript_path"):
            # Transcript was never saved — try one more time
            if transcript_events:
                logger.info(f"[SAVE] Finally-block fallback: saving {len(transcript_events)} events for {call_sid}")
                save_call_data(call_sid, transcript_events, inbound_audio_chunks, outbound_audio_chunks, scenario_name)
            else:
                logger.warning(f"[SAVE] Finally-block: no transcript events to save for {call_sid}")


def build_openai_session_config(scenario_name: str, patient_brain=None) -> dict:
    """
    Build the OpenAI Realtime session configuration (GA interface shape).
    The system prompt tells OpenAI how to behave as the patient voice.
    The actual patient intelligence (what to say) comes from Claude.

    GA differences from the old beta shape:
    - session.type is required ("realtime")
    - audio config is nested under session.audio.input / session.audio.output
    - audio format is an object {"type": "audio/pcmu"} for Twilio mu-law,
      not the old flat string "g711_ulaw"
    - "modalities" is replaced by top-level "output_modalities"
    - "temperature" is no longer a supported parameter
    """
    from scenarios import ALL_SCENARIOS, get_scenario_system_prompt

    scenario = ALL_SCENARIOS.get(scenario_name, {})
    system_prompt = get_scenario_system_prompt(scenario_name, scenario)

    return {
        "type": "session.update",
        "session": {
            "type": "realtime",
            "model": OPENAI_MODEL,
            "instructions": system_prompt,
            "output_modalities": ["audio"],
            "audio": {
                "input": {
                    "format": {"type": "audio/pcmu"},
                    "transcription": {"model": "whisper-1"},
                    "turn_detection": {
                        "type": "server_vad",
                        "threshold": 0.5,
                        "prefix_padding_ms": 300,
                        "silence_duration_ms": 700,
                    },
                },
                "output": {
                    "format": {"type": "audio/pcmu"},
                    "voice": "alloy",
                },
            },
        },
    }


def should_end_call(transcript_events: list, scenario_name: str) -> bool:
    """
    Determine if the call should end based on transcript content.
    A call ends when the scenario goal has clearly been achieved or enough turns have passed.

    IMPORTANT: phrases like "thank you" and "is there anything else" appear
    constantly in normal mid-call dialogue (e.g. "thank you for calling",
    "is there anything else you need before we begin?"). Matching on these
    alone causes calls to hang up after 1-2 exchanges. We require a real
    minimum conversation length AND a combination of closing signals before
    ending early.
    """
    turns = len(transcript_events)

    # Require a substantial conversation before even considering an early end.
    # A real scheduling/refill call needs at least ~8 turns (4 exchanges) to
    # collect name, DOB, reason, and confirm something.
    MIN_TURNS_BEFORE_EARLY_END = 10
    if turns < MIN_TURNS_BEFORE_EARLY_END:
        return False

    # Look only at the very last 2 turns (the actual end of the call),
    # not the last 3, to avoid catching mid-conversation pleasantries.
    recent = transcript_events[-2:]

    # Strong closing signals - phrases that are almost never used mid-call
    strong_closing_phrases = [
        "goodbye", "bye now", "have a great day", "have a good day",
        "take care", "you have a nice day",
    ]

    for event in recent:
        text = event.get("text", "").lower()
        if any(phrase in text for phrase in strong_closing_phrases):
            return True

    # Weaker signal: "you're welcome" immediately following a "thank you" in
    # the prior turn strongly suggests the call is wrapping up.
    if len(transcript_events) >= 2:
        last_text = transcript_events[-1].get("text", "").lower()
        prev_text = transcript_events[-2].get("text", "").lower()
        if "you're welcome" in last_text and "thank you" in prev_text:
            return True

    # Safety cap: end after 24 turns to avoid runaway calls regardless of content
    if turns >= 24:
        return True

    return False


async def end_call_via_api(call_sid: str):
    """End a Twilio call via REST API."""
    try:
        account_sid = os.getenv("TWILIO_ACCOUNT_SID")
        auth_token = os.getenv("TWILIO_AUTH_TOKEN")
        url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Calls/{call_sid}.json"

        async with httpx.AsyncClient() as client:
            response = await client.post(
                url,
                data={"Status": "completed"},
                auth=(account_sid, auth_token),
            )
            if response.status_code == 200:
                logger.info(f"Call {call_sid} ended via API")
            else:
                logger.error(f"Failed to end call {call_sid}: {response.text}")
    except Exception as e:
        logger.error(f"Error ending call {call_sid}: {e}")


def save_call_data(
    call_sid: str,
    transcript_events: list,
    inbound_chunks: list,
    outbound_chunks: list,
    scenario_name: str,
):
    """Save transcript as JSON and audio files as .ogg.

    Wrapped defensively: this runs inside a WebSocket handler's `finally`
    block, where exceptions can otherwise be silently swallowed by
    Starlette/uvicorn during connection teardown, leaving us with a log
    line that claims success even though nothing was written.
    """
    import traceback

    try:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        session = active_sessions.get(call_sid, {})

        # Ensure output directories actually exist before writing into them
        Path("transcripts").mkdir(parents=True, exist_ok=True)
        Path("recordings").mkdir(parents=True, exist_ok=True)

        logger.info(
            f"[SAVE] Starting save_call_data for {call_sid} | "
            f"cwd={os.getcwd()} | events={len(transcript_events)}"
        )

        # Build transcript
        transcript = {
            "call_sid": call_sid,
            "scenario": scenario_name,
            "timestamp": timestamp,
            "duration_seconds": session.get("call_duration", 0),
            "events": transcript_events,
            "turn_count": len(transcript_events),
        }

        # Save transcript JSON
        transcript_path = (Path("transcripts") / f"{call_sid}.json").resolve()
        with open(transcript_path, "w") as f:
            json.dump(transcript, f, indent=2)
            f.flush()
            os.fsync(f.fileno())

        if transcript_path.exists():
            logger.info(f"[SAVE] Verified transcript JSON on disk: {transcript_path} ({transcript_path.stat().st_size} bytes)")
        else:
            logger.error(f"[SAVE] FAILED: transcript JSON does not exist after write: {transcript_path}")

        # Save readable transcript text
        text_path = (Path("transcripts") / f"{call_sid}.txt").resolve()
        with open(text_path, "w") as f:
            f.write(f"Call: {call_sid}\n")
            f.write(f"Scenario: {scenario_name}\n")
            f.write(f"Date: {timestamp}\n")
            f.write("=" * 60 + "\n\n")
            for event in transcript_events:
                role_label = "AGENT" if event["role"] == "user" else "PATIENT BOT"
                f.write(f"[{role_label}]: {event['text']}\n\n")
            f.flush()
            os.fsync(f.fileno())

        if text_path.exists():
            logger.info(f"[SAVE] Verified transcript TXT on disk: {text_path} ({text_path.stat().st_size} bytes)")
        else:
            logger.error(f"[SAVE] FAILED: transcript TXT does not exist after write: {text_path}")

        # Save audio (combined inbound+outbound as separate raw μ-law files)
        if inbound_chunks:
            audio_path = (Path("recordings") / f"{call_sid}_agent.raw").resolve()
            with open(audio_path, "wb") as f:
                for chunk in inbound_chunks:
                    f.write(base64.b64decode(chunk))
            logger.info(f"[SAVE] Agent audio saved: {audio_path}")

        if outbound_chunks:
            audio_path = (Path("recordings") / f"{call_sid}_bot.raw").resolve()
            with open(audio_path, "wb") as f:
                for chunk in outbound_chunks:
                    f.write(base64.b64decode(chunk))
            logger.info(f"[SAVE] Bot audio saved: {audio_path}")

        # Update session with saved paths
        if call_sid in active_sessions:
            active_sessions[call_sid]["transcript_path"] = str(transcript_path)
            active_sessions[call_sid]["transcript"] = transcript

    except Exception as e:
        logger.error(f"[SAVE] EXCEPTION while saving call data for {call_sid}: {e}")
        logger.error(f"[SAVE] Traceback:\n{traceback.format_exc()}")


def register_session(call_sid: str, scenario_name: str, patient_brain=None):
    """Register a new call session before the call connects."""
    active_sessions[call_sid] = {
        "call_sid": call_sid,
        "scenario_name": scenario_name,
        "patient_brain": patient_brain,
        "started_at": time.time(),
        "ended": False,
    }
    logger.info(f"Session registered: {call_sid} / {scenario_name}")


def get_session(call_sid: str) -> Optional[dict]:
    return active_sessions.get(call_sid)


def start_server(host: str = "0.0.0.0", port: int = 8080):
    """Start the webhook server."""
    logger.info(f"Starting webhook server on {host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    start_server()
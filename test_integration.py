"""
Integration tests — validate the system is correctly configured
without making real calls or spending money.

Run: python test_integration.py
"""

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

print("Running PGAI Voice Bot integration tests...\n")
errors = []
passed = []


def test(name, fn):
    try:
        fn()
        passed.append(name)
        print(f"  ✅ {name}")
    except Exception as e:
        errors.append((name, str(e)))
        print(f"  ❌ {name}: {e}")


# ── Scenario tests ──────────────────────────────────────────────────────────
print("Scenarios:")

def test_scenarios_load():
    from scenarios import ALL_SCENARIOS
    assert len(ALL_SCENARIOS) >= 12, f"Expected >= 12 scenarios, got {len(ALL_SCENARIOS)}"
test("scenarios load correctly", test_scenarios_load)

def test_scenario_has_required_fields():
    from scenarios import ALL_SCENARIOS
    required = ["description", "category", "goal", "persona", "success_criteria"]
    for name, s in ALL_SCENARIOS.items():
        for field in required:
            assert field in s, f"Scenario '{name}' missing field '{field}'"
test("all scenarios have required fields", test_scenario_has_required_fields)

def test_scenario_prompts_generate():
    from scenarios import ALL_SCENARIOS, get_scenario_system_prompt
    for name, s in ALL_SCENARIOS.items():
        prompt = get_scenario_system_prompt(name, s)
        assert len(prompt) > 200, f"Prompt for '{name}' too short: {len(prompt)}"
        assert "You are" in prompt, f"Prompt for '{name}' missing persona intro"
        assert "GOAL" in prompt, f"Prompt for '{name}' missing goal"
test("scenario prompts generate correctly", test_scenario_prompts_generate)

def test_bug_watch_scenarios_exist():
    from scenarios import ALL_SCENARIOS
    bug_watch = [n for n, s in ALL_SCENARIOS.items() if s.get("bug_watch")]
    assert len(bug_watch) >= 3, f"Expected >= 3 bug_watch scenarios, got {len(bug_watch)}"
test("bug_watch scenarios configured", test_bug_watch_scenarios_exist)


# ── Webhook server tests ─────────────────────────────────────────────────────
print("\nWebhook server:")

def test_webhook_server_imports():
    import webhook_server
    assert hasattr(webhook_server, "app"), "No FastAPI app found"
    assert hasattr(webhook_server, "active_sessions"), "No active_sessions dict"
    assert hasattr(webhook_server, "register_session"), "No register_session function"
test("webhook server imports", test_webhook_server_imports)

def test_twiml_outbound_builds_correctly():
    import asyncio
    from fastapi.testclient import TestClient
    from webhook_server import app, active_sessions

    # Register a fake session
    active_sessions["CAtest123"] = {
        "call_sid": "CAtest123",
        "scenario_name": "appointment_simple",
        "ended": False,
    }

    os.environ["PUBLIC_WEBHOOK_URL"] = "https://test.ngrok.io"

    client = TestClient(app)
    response = client.post("/twiml/outbound", data={
        "CallSid": "CAtest123",
        "CallStatus": "in-progress",
    })

    assert response.status_code == 200
    assert "Stream" in response.text, "TwiML should contain Stream element"
    assert "appointment_simple" in response.text, "TwiML should contain scenario name"
    assert "wss://" in response.text, "Stream URL should use wss://"
test("TwiML outbound endpoint returns correct XML", test_twiml_outbound_builds_correctly)

def test_health_endpoint():
    from fastapi.testclient import TestClient
    from webhook_server import app

    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
test("health endpoint returns ok", test_health_endpoint)

def test_openai_session_config_builds():
    from webhook_server import build_openai_session_config
    config = build_openai_session_config("appointment_simple", None)
    assert config["type"] == "session.update"
    session = config["session"]
    assert session["type"] == "realtime"
    assert session["audio"]["input"]["format"]["type"] == "audio/pcmu"
    assert session["audio"]["output"]["format"]["type"] == "audio/pcmu"
    assert len(session["instructions"]) > 200
test("OpenAI session config builds correctly", test_openai_session_config_builds)


# ── Reporter tests ───────────────────────────────────────────────────────────
print("\nReporter:")

def test_reporter_imports():
    from reporter import BugReporter
    r = BugReporter()
    assert hasattr(r, "analyze_transcript")
    assert hasattr(r, "generate_report")
test("reporter imports and instantiates", test_reporter_imports)

def test_reporter_handles_empty_transcript():
    from reporter import BugReporter
    r = BugReporter()
    # Should not crash on empty transcript
    result = r.analyze_transcript("CAtest", {}, {})
    assert "bugs" in result or result == {}
test("reporter handles empty transcript gracefully", test_reporter_handles_empty_transcript)


# ── Audio converter tests ────────────────────────────────────────────────────
print("\nAudio converter:")

def test_audio_converter_imports():
    from audio_converter import mulaw_decode, raw_mulaw_to_wav
    sample = mulaw_decode(0xFF)
    assert isinstance(sample, int)
test("audio converter imports and mulaw decode works", test_audio_converter_imports)

def test_raw_mulaw_to_wav():
    from audio_converter import raw_mulaw_to_wav
    with tempfile.TemporaryDirectory() as tmpdir:
        raw_path = Path(tmpdir) / "test.raw"
        wav_path = Path(tmpdir) / "test.wav"
        # Write 100ms of silence (800 bytes at 8kHz mulaw)
        raw_path.write_bytes(bytes([0x7F] * 800))
        result = raw_mulaw_to_wav(raw_path, wav_path)
        assert result is True
        assert wav_path.exists()
        assert wav_path.stat().st_size > 0
test("μ-law to WAV conversion", test_raw_mulaw_to_wav)


# ── End-to-end structure test ─────────────────────────────────────────────────
print("\nProject structure:")

def test_required_files_exist():
    required = [
        "bot.py", "webhook_server.py", "call_manager.py",
        "scenario_runner.py", "scenarios.py", "reporter.py",
        "audio_converter.py", "analyze_transcripts.py",
        "requirements.txt", ".env.example", "README.md",
        "ARCHITECTURE.md", "Makefile",
    ]
    for f in required:
        assert Path(f).exists(), f"Missing required file: {f}"
test("all required files exist", test_required_files_exist)

def test_required_directories_exist():
    for d in ["recordings", "transcripts", "logs"]:
        assert Path(d).is_dir(), f"Missing directory: {d}/"
test("output directories exist", test_required_directories_exist)

def test_env_example_has_all_keys():
    content = Path(".env.example").read_text()
    required_keys = [
        "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER",
        "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "PUBLIC_WEBHOOK_URL",
    ]
    for key in required_keys:
        assert key in content, f".env.example missing key: {key}"
test(".env.example has all required keys", test_env_example_has_all_keys)


# ── Summary ───────────────────────────────────────────────────────────────────
print(f"\n{'='*50}")
print(f"Results: {len(passed)} passed, {len(errors)} failed")

if errors:
    print("\nFailed tests:")
    for name, err in errors:
        print(f"  ❌ {name}")
        print(f"     {err}")
    sys.exit(1)
else:
    print("\n✅ All tests passed — system is ready to make calls!")
    print("\nNext steps:")
    print("  1. Fill in .env with your real API keys")
    print("  2. Start ngrok: ngrok http 8080")
    print("  3. Update PUBLIC_WEBHOOK_URL in .env")
    print("  4. Run: make run-all")
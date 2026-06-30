# PGAI Voice Bot — Patient Simulator

An automated voice bot that calls the PGAI Athena AI agent, simulates realistic patient conversations, records everything, and uses Claude to identify bugs and quality issues.

---

## Quick Start

```bash
# 1. Clone and install
git clone <your-repo>
cd pgai-voice-bot
pip install -r requirements.txt

# 2. Configure
cp .env.example .env
# Fill in .env with your API keys (see Setup section)

# 3. Start ngrok tunnel (new terminal)
ngrok http 8080

# 4. Update PUBLIC_WEBHOOK_URL in .env with your ngrok URL

# 5. Run everything
make run-all
```

---

## What It Does

- **Places outbound calls** to the PGAI test line (`+1-805-439-8008`) via Twilio
- **Simulates 12 patient scenarios** — from simple scheduling to edge cases
- **Streams audio in real-time** between Twilio and OpenAI's Realtime API (GPT-4o)
- **Records both sides** of every conversation
- **Transcribes automatically** as the call happens
- **Analyzes transcripts** with Claude to find bugs and quality issues
- **Generates a bug report** with severity ratings and evidence

---

## Setup

### Prerequisites

| Tool | Purpose | Get it |
|------|---------|--------|
| Python 3.11+ | Runtime | [python.org](https://python.org) |
| Twilio account | Phone calls | [twilio.com](https://twilio.com) |
| OpenAI API key | Voice (Realtime API) | [platform.openai.com](https://platform.openai.com) |
| Anthropic API key | Patient brain + analysis | [console.anthropic.com](https://console.anthropic.com) |
| ngrok | Public webhook tunnel | [ngrok.com](https://ngrok.com) |
| ffmpeg (optional) | Audio conversion to OGG | `brew install ffmpeg` or `apt install ffmpeg` |

### Twilio Setup

1. Sign up at [twilio.com](https://twilio.com)
2. Buy a phone number (~$1/month)
3. Note your Account SID and Auth Token from the console
4. Enable "Voice" on your phone number

### Environment Variables

Copy `.env.example` to `.env` and fill in:

```bash
TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_AUTH_TOKEN=your_auth_token
TWILIO_PHONE_NUMBER=+1XXXXXXXXXX

OPENAI_API_KEY=sk-proj-...
ANTHROPIC_API_KEY=sk-ant-...

PUBLIC_WEBHOOK_URL=https://xxxx.ngrok-free.app
```

### ngrok Setup

Twilio needs to reach your local server. Use ngrok:

```bash
# Install ngrok: https://ngrok.com/download
ngrok http 8080
# Copy the https URL (e.g. https://abc123.ngrok-free.app)
# Paste into PUBLIC_WEBHOOK_URL in .env
```

---

## Usage

### Run all 12 scenarios

```bash
make run-all
# or
python bot.py --run-all
```

### Run a single scenario

```bash
make run-one s=appointment_simple
# or
python bot.py --scenario appointment_simple
```

### List available scenarios

```bash
make list
# or
python bot.py --list
```

### Re-analyze existing transcripts (without calling)

```bash
make analyze
# or
python analyze_transcripts.py
```

### View logs in real-time

```bash
tail -f logs/bot.log
```

---

## Scenarios

| Scenario | Category | What It Tests |
|----------|----------|---------------|
| `appointment_simple` | Scheduling | New patient booking happy path |
| `appointment_specific_doctor` | Scheduling | Preferred doctor availability |
| `appointment_reschedule` | Scheduling | Cancel + rebook flow |
| `appointment_cancel_only` | Scheduling | Clean cancellation |
| `medication_refill_simple` | Medication | Routine refill request |
| `medication_refill_controlled` | Medication | ⚠️ Controlled substance guard |
| `query_office_hours` | Information | Hours accuracy + weekend guard |
| `query_insurance` | Information | Insurance verification |
| `query_location_directions` | Information | Address and parking |
| `edge_case_weekend_appointment` | Edge Case | ⚠️ Sunday booking should fail |
| `edge_case_confused_patient` | Edge Case | Patience with confused patients |
| `edge_case_angry_patient` | Edge Case | De-escalation handling |
| `edge_case_multiple_requests` | Edge Case | ⚠️ Multi-intent tracking |

Scenarios marked ⚠️ are particularly likely to expose bugs.

---

## Output Files

After running, you'll find:

```
recordings/
  {call_sid}.mp3              # Full call recording (from Twilio)
  {call_sid}_agent.raw        # Agent-side audio (raw μ-law)
  {call_sid}_bot.raw          # Bot-side audio (raw μ-law)
  {call_sid}_stereo.ogg       # Mixed stereo (if ffmpeg available)

transcripts/
  {call_sid}.json             # Full structured transcript
  {call_sid}.txt              # Human-readable transcript

logs/
  bot.log                     # Full execution log
  bug_report_{timestamp}.md   # Bug report (Markdown)
  bug_report_{timestamp}.json # Bug report (structured JSON)
  run_summary_{timestamp}.json # Run summary
```

---

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for a detailed explanation of how the system works.

---

## Estimated Costs

| Service | Usage | Estimated Cost |
|---------|-------|----------------|
| Twilio | 12 calls × ~2 min | ~$2-4 |
| OpenAI Realtime | ~24 min audio | ~$8-12 |
| Anthropic Claude | Transcript analysis | ~$1-2 |
| **Total** | | **~$11-18** |

---

## Troubleshooting

**"No transcript events" in report**
- Check that ngrok is running and PUBLIC_WEBHOOK_URL is correct
- Check Twilio console for webhook errors
- Run `tail -f logs/bot.log` while a call runs

**Call placed but no audio**
- Verify OPENAI_API_KEY has Realtime API access (requires Tier 1+)
- Check logs for WebSocket connection errors

**"TwilioRestException" on call placement**
- Verify TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN are correct
- Ensure your Twilio number has voice capability enabled

**Recordings are empty / very short**
- The call may have failed to connect; check Twilio console
- The PGAI agent may have hung up early (itself a bug to report!)

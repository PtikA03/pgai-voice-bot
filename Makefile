# PGAI Voice Bot — Makefile
# Usage: make <target>

.PHONY: help setup run-all run-one analyze clean serve check-env

# Default target
help:
	@echo ""
	@echo "PGAI Voice Bot"
	@echo "══════════════════════════════════════"
	@echo "  make setup          Install dependencies"
	@echo "  make check-env      Validate .env config"
	@echo "  make run-all        Run all 12 test scenarios"
	@echo "  make run-one s=NAME Run one scenario by name"
	@echo "  make list           List all scenarios"
	@echo "  make analyze        Re-analyze existing transcripts"
	@echo "  make serve          Start webhook server only"
	@echo "  make clean          Remove logs/transcripts/recordings"
	@echo "  make report         Generate bug report from existing data"
	@echo ""
	@echo "Example:"
	@echo "  make run-one s=appointment_simple"
	@echo ""

setup:
	@echo "Installing Python dependencies..."
	pip install -r requirements.txt
	@echo ""
	@echo "Setup complete. Next steps:"
	@echo "  1. Copy .env.example to .env"
	@echo "  2. Fill in your API keys and Twilio credentials"
	@echo "  3. Start ngrok: ngrok http 8080"
	@echo "  4. Update PUBLIC_WEBHOOK_URL in .env"
	@echo "  5. Run: make run-all"

check-env:
	python -c "
from dotenv import load_dotenv
import os
load_dotenv()
required = ['TWILIO_ACCOUNT_SID','TWILIO_AUTH_TOKEN','TWILIO_PHONE_NUMBER','OPENAI_API_KEY','ANTHROPIC_API_KEY','PUBLIC_WEBHOOK_URL']
missing = [k for k in required if not os.getenv(k)]
if missing:
    print('❌ Missing variables:', ', '.join(missing))
    exit(1)
else:
    print('✅ All environment variables set')
    print('  Twilio number:', os.getenv('TWILIO_PHONE_NUMBER'))
    print('  Webhook URL:', os.getenv('PUBLIC_WEBHOOK_URL'))
"

run-all: check-env
	@echo "Running all scenarios..."
	python bot.py --run-all --delay 30

run-one: check-env
	@test -n "$(s)" || (echo "Usage: make run-one s=scenario_name" && exit 1)
	python bot.py --scenario $(s)

list:
	python bot.py --list

analyze:
	python analyze_transcripts.py

serve: check-env
	python bot.py --serve

report:
	python analyze_transcripts.py

clean:
	@echo "Cleaning generated files..."
	rm -f recordings/*.raw recordings/*.wav recordings/*.ogg recordings/*.mp3
	rm -f transcripts/*.json transcripts/*.txt
	rm -f logs/*.log logs/*.json logs/*.md
	@echo "Clean complete (your .env is safe)"

# Dry run — show what would happen without calling
dry-run:
	python bot.py --scenario appointment_simple --dry-run

# Show recent transcripts
transcripts:
	@ls -lt transcripts/*.txt 2>/dev/null | head -20 || echo "No transcripts yet"

# Show recent logs
logs:
	@tail -100 logs/bot.log 2>/dev/null || echo "No logs yet"

"""
PGAI Voice Bot - Main Entry Point
Orchestrates outbound calls via Twilio, routes audio through OpenAI Realtime API,
and uses Claude as the "patient brain" to drive realistic conversations.

Usage:
    python bot.py --scenario appointment_simple
    python bot.py --run-all
    python bot.py --scenario medication_refill --dry-run
"""

import asyncio
import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from twilio.rest import Client as TwilioClient

from scenario_runner import ScenarioRunner
from call_manager import CallManager
from reporter import BugReporter

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/bot.log"),
    ],
)
logger = logging.getLogger("pgai.bot")


def validate_env():
    """Validate all required environment variables are present."""
    required = [
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_PHONE_NUMBER",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "PUBLIC_WEBHOOK_URL",
    ]
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        logger.error(f"Missing required environment variables: {', '.join(missing)}")
        logger.error("Copy .env.example to .env and fill in your values.")
        sys.exit(1)


def list_scenarios():
    """Print all available test scenarios."""
    from scenarios import ALL_SCENARIOS
    print("\nAvailable scenarios:")
    for name, scenario in ALL_SCENARIOS.items():
        print(f"  {name:<35} {scenario['description']}")
    print()


async def run_single_scenario(scenario_name: str, dry_run: bool = False):
    """Run a single named scenario."""
    from scenarios import ALL_SCENARIOS

    if scenario_name not in ALL_SCENARIOS:
        logger.error(f"Unknown scenario: {scenario_name}")
        list_scenarios()
        sys.exit(1)

    scenario = ALL_SCENARIOS[scenario_name]
    logger.info(f"Running scenario: {scenario_name} — {scenario['description']}")

    if dry_run:
        logger.info("[DRY RUN] Would call +1-805-439-8008 with scenario config:")
        logger.info(json.dumps(scenario, indent=2))
        return

    manager = CallManager()
    runner = ScenarioRunner(manager)
    result = await runner.run(scenario_name, scenario)

    if result:
        logger.info(f"Scenario complete. Call SID: {result.get('call_sid')}")
        logger.info(f"Transcript: transcripts/{result.get('call_sid')}.json")
    return result


async def run_all_scenarios(delay_between: int = 30):
    """Run all scenarios sequentially with a delay between calls."""
    from scenarios import ALL_SCENARIOS

    manager = CallManager()
    runner = ScenarioRunner(manager)
    results = []

    scenario_names = list(ALL_SCENARIOS.keys())
    total = len(scenario_names)

    logger.info(f"Running all {total} scenarios. Estimated time: {total * (90 + delay_between) // 60} minutes.")

    for i, name in enumerate(scenario_names, 1):
        scenario = ALL_SCENARIOS[name]
        logger.info(f"\n{'='*60}")
        logger.info(f"[{i}/{total}] Starting: {name}")
        logger.info(f"{'='*60}")

        try:
            result = await runner.run(name, scenario)
            results.append({"scenario": name, "result": result, "status": "success"})
        except Exception as e:
            logger.error(f"Scenario {name} failed: {e}")
            results.append({"scenario": name, "error": str(e), "status": "failed"})

        if i < total:
            logger.info(f"Waiting {delay_between}s before next call...")
            await asyncio.sleep(delay_between)

    # Save run summary
    summary_path = f"logs/run_summary_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(summary_path, "w") as f:
        json.dump(results, f, indent=2)

    logger.info(f"\nAll scenarios complete. Summary: {summary_path}")

    # Generate bug report
    reporter = BugReporter()
    report_path = reporter.generate_report(results)
    logger.info(f"Bug report: {report_path}")

    return results


def main():
    parser = argparse.ArgumentParser(
        description="PGAI Voice Bot - Patient simulator for AI agent testing"
    )
    parser.add_argument("--scenario", type=str, help="Run a specific scenario by name")
    parser.add_argument("--run-all", action="store_true", help="Run all scenarios sequentially")
    parser.add_argument("--list", action="store_true", help="List all available scenarios")
    parser.add_argument("--dry-run", action="store_true", help="Show what would happen without calling")
    parser.add_argument("--delay", type=int, default=30, help="Seconds between calls when running all (default: 30)")
    parser.add_argument("--serve", action="store_true", help="Start the webhook server only (for manual testing)")

    args = parser.parse_args()

    if args.list:
        list_scenarios()
        return

    validate_env()

    if args.serve:
        from webhook_server import start_server
        logger.info("Starting webhook server...")
        start_server()
        return

    if args.scenario:
        asyncio.run(run_single_scenario(args.scenario, dry_run=args.dry_run))
    elif args.run_all:
        asyncio.run(run_all_scenarios(delay_between=args.delay))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()

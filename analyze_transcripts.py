"""
Transcript Analyzer
Standalone tool to re-analyze existing transcripts without making new calls.
Useful for iterating on bug detection after calls are complete.

Usage:
    python analyze_transcripts.py                    # Analyze all transcripts
    python analyze_transcripts.py --sid CA1234...    # Analyze specific call
    python analyze_transcripts.py --report           # Re-generate report only
"""

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("pgai.analyze")


def load_transcript(transcript_path: Path) -> dict:
    with open(transcript_path) as f:
        return json.load(f)


def analyze_all():
    """Analyze all transcripts in the transcripts/ directory."""
    from reporter import BugReporter
    from scenarios import ALL_SCENARIOS

    transcripts_dir = Path("transcripts")
    json_files = list(transcripts_dir.glob("*.json"))

    if not json_files:
        logger.error("No transcripts found in transcripts/ directory")
        sys.exit(1)

    logger.info(f"Found {len(json_files)} transcripts to analyze")

    reporter = BugReporter()
    run_results = []

    for transcript_path in sorted(json_files):
        transcript = load_transcript(transcript_path)
        call_sid = transcript.get("call_sid", transcript_path.stem)
        scenario_name = transcript.get("scenario", "unknown")
        scenario = ALL_SCENARIOS.get(scenario_name, {})

        logger.info(f"Analyzing: {call_sid} ({scenario_name})")
        analysis = reporter.analyze_transcript(call_sid, transcript, scenario)

        run_results.append({
            "scenario": scenario_name,
            "status": "success",
            "result": {
                "call_sid": call_sid,
                "transcript": transcript,
                "scenario": scenario,
                "recording_paths": [f"recordings/{call_sid}.mp3"],
            },
        })

        # Print immediate findings
        bugs = analysis.get("bugs", [])
        if bugs:
            logger.info(f"  ⚠️  {len(bugs)} bugs found:")
            for bug in bugs:
                logger.info(f"    [{bug['severity']}] {bug['title']}")
        else:
            logger.info(f"  ✅ No bugs found")

        scores = analysis.get("quality_scores", {})
        if scores:
            logger.info(f"  Overall score: {scores.get('overall', 'N/A')}/5")

    # Generate full report
    report_path = reporter.generate_report(run_results)
    logger.info(f"\nBug report generated: {report_path}")
    logger.info(f"Total bugs: {len(reporter.all_bugs)}")

    # Print summary
    print("\n" + "=" * 60)
    print("BUG SUMMARY")
    print("=" * 60)
    severities = ["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    for sev in severities:
        count = sum(1 for b in reporter.all_bugs if b.get("severity") == sev)
        emoji = {"CRITICAL": "🔴", "HIGH": "🟠", "MEDIUM": "🟡", "LOW": "🟢"}[sev]
        if count > 0:
            print(f"{emoji} {sev}: {count}")
            for bug in [b for b in reporter.all_bugs if b.get("severity") == sev]:
                print(f"   • {bug['title']} (call: {bug.get('call_sid', 'unknown')[:12]}...)")

    return report_path


def analyze_single(call_sid: str):
    """Analyze a single transcript by call SID."""
    from reporter import BugReporter
    from scenarios import ALL_SCENARIOS

    transcript_path = Path("transcripts") / f"{call_sid}.json"
    if not transcript_path.exists():
        # Try partial match
        matches = list(Path("transcripts").glob(f"{call_sid}*.json"))
        if not matches:
            logger.error(f"No transcript found for SID: {call_sid}")
            sys.exit(1)
        transcript_path = matches[0]
        logger.info(f"Using: {transcript_path}")

    transcript = load_transcript(transcript_path)
    scenario_name = transcript.get("scenario", "unknown")
    scenario = ALL_SCENARIOS.get(scenario_name, {})

    reporter = BugReporter()
    analysis = reporter.analyze_transcript(call_sid, transcript, scenario)

    print(json.dumps(analysis, indent=2))
    return analysis


def print_transcript(call_sid: str):
    """Pretty-print a transcript."""
    transcript_path = Path("transcripts") / f"{call_sid}.json"
    if not transcript_path.exists():
        matches = list(Path("transcripts").glob(f"{call_sid}*.json"))
        if not matches:
            logger.error(f"No transcript found for: {call_sid}")
            sys.exit(1)
        transcript_path = matches[0]

    transcript = load_transcript(transcript_path)
    events = transcript.get("events", [])

    print(f"\n{'='*60}")
    print(f"Call: {transcript.get('call_sid', 'unknown')}")
    print(f"Scenario: {transcript.get('scenario', 'unknown')}")
    print(f"Date: {transcript.get('timestamp', 'unknown')}")
    print(f"{'='*60}\n")

    for event in events:
        role = event.get("role", "unknown")
        text = event.get("text", "")
        label = "🤖 AGENT" if role == "user" else "👤 PATIENT"
        print(f"{label}: {text}\n")


def main():
    parser = argparse.ArgumentParser(description="Analyze PGAI call transcripts")
    parser.add_argument("--sid", type=str, help="Analyze specific call SID")
    parser.add_argument("--print", type=str, dest="print_sid", help="Print transcript for call SID")
    parser.add_argument("--all", action="store_true", default=True, help="Analyze all transcripts (default)")

    args = parser.parse_args()

    if not os.getenv("ANTHROPIC_API_KEY"):
        logger.error("ANTHROPIC_API_KEY not set")
        sys.exit(1)

    if args.print_sid:
        print_transcript(args.print_sid)
    elif args.sid:
        analyze_single(args.sid)
    else:
        analyze_all()


if __name__ == "__main__":
    main()

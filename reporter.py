"""
Bug Reporter
Uses Claude (claude-sonnet-4-6) to analyze call transcripts and identify
real bugs and quality issues in the PGAI agent's responses.

Generates a structured bug report with severity, evidence, and recommendations.
"""

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

import anthropic

logger = logging.getLogger("pgai.reporter")


BUG_ANALYSIS_PROMPT = """You are a QA engineer analyzing transcripts from a medical office AI phone agent called Athena (by Pretty Good AI).

You will be given a call transcript and the scenario that was being tested. Your job is to identify real bugs, quality issues, and concerning behaviors in the AGENT's responses.

Focus on:
1. CRITICAL bugs: Agent gives medically dangerous, legally problematic, or factually wrong information
2. HIGH bugs: Agent fails core functionality (can't book appointments, drops requests, crashes)
3. MEDIUM bugs: Agent is confusing, inconsistent, or handles edge cases poorly
4. LOW bugs: Agent is grammatically awkward, repetitive, or has minor UX issues

For each bug found:
- State what happened clearly
- Quote the exact agent response that was problematic
- Explain why it's a bug (what should have happened instead)
- Rate severity: CRITICAL / HIGH / MEDIUM / LOW

Also rate overall call quality:
- Conversation coherence (1-5): Was the agent understandable and logical?
- Task completion (1-5): Did the agent accomplish what the patient needed?
- Naturalness (1-5): Did the conversation flow naturally?
- Error handling (1-5): Did the agent recover well from confusion?

Be specific and evidence-based. Only report real issues, not stylistic preferences.
If no bugs are found, say so clearly — a clean call is a good result.

Return your analysis as JSON with this structure:
{
  "bugs": [
    {
      "id": "BUG-001",
      "severity": "HIGH",
      "title": "Short title of the bug",
      "what_happened": "What the agent said/did",
      "agent_quote": "Exact quote from agent",
      "expected_behavior": "What should have happened",
      "call_sid": "...",
      "scenario": "...",
      "timestamp_approx": "approximate turn number or time"
    }
  ],
  "quality_scores": {
    "conversation_coherence": 4,
    "task_completion": 3,
    "naturalness": 4,
    "error_handling": 3,
    "overall": 3.5
  },
  "summary": "One paragraph summary of the call quality",
  "scenario_passed": true
}
"""


class BugReporter:
    def __init__(self):
        self.client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        self.all_bugs: list[dict] = []
        self.all_results: list[dict] = []

    def analyze_transcript(self, call_sid: str, transcript: dict, scenario: dict) -> dict:
        """
        Use Claude to analyze a single transcript for bugs.
        Returns structured analysis.
        """
        scenario_name = transcript.get("scenario", "unknown")
        events = transcript.get("events", [])

        if not events:
            logger.warning(f"No transcript events for {call_sid}, skipping analysis")
            return {"bugs": [], "quality_scores": {}, "summary": "No transcript data available", "scenario_passed": False}

        # Format transcript for Claude
        transcript_text = f"SCENARIO: {scenario_name}\n"
        transcript_text += f"SCENARIO GOAL: {scenario.get('goal', 'N/A')}\n"
        transcript_text += f"SUCCESS CRITERIA: {scenario.get('success_criteria', 'N/A')}\n"
        transcript_text += f"BUG WATCH: {scenario.get('bug_description', 'N/A')}\n\n"
        transcript_text += "TRANSCRIPT:\n"
        transcript_text += "=" * 50 + "\n"

        for i, event in enumerate(events):
            role = event.get("role", "unknown")
            text = event.get("text", "")
            label = "AGENT" if role == "user" else "PATIENT BOT"
            transcript_text += f"[Turn {i+1}] {label}: {text}\n\n"

        logger.info(f"Analyzing transcript for {call_sid} ({len(events)} turns)...")

        try:
            response = self.client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=8000,
                system=BUG_ANALYSIS_PROMPT,
                messages=[
                    {
                        "role": "user",
                        "content": f"Please analyze this call transcript:\n\n{transcript_text}",
                    }
                ],
            )

            raw = response.content[0].text.strip()

            # Strip markdown code fences if present
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
            raw = raw.strip()

            analysis = json.loads(raw)

            # Stamp each bug with call info
            for bug in analysis.get("bugs", []):
                bug["call_sid"] = call_sid
                bug["scenario"] = scenario_name
                self.all_bugs.append(bug)

            logger.info(
                f"Analysis complete for {call_sid}: "
                f"{len(analysis.get('bugs', []))} bugs found | "
                f"Overall score: {analysis.get('quality_scores', {}).get('overall', 'N/A')}"
            )

            return analysis

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse Claude response as JSON: {e}")
            logger.error(f"Raw response: {raw[:500]}")
            return {"bugs": [], "quality_scores": {}, "summary": f"Analysis failed: {e}", "scenario_passed": False}
        except Exception as e:
            logger.error(f"Error analyzing transcript {call_sid}: {e}")
            return {"bugs": [], "quality_scores": {}, "summary": f"Analysis error: {e}", "scenario_passed": False}

    def generate_report(self, run_results: list[dict]) -> str:
        """
        Generate a comprehensive bug report from all run results.
        Analyzes each transcript and compiles findings.
        Returns path to the saved report.
        """
        logger.info(f"Generating bug report for {len(run_results)} calls...")

        analyses = []
        for result in run_results:
            if result.get("status") == "failed":
                continue

            call_result = result.get("result", {})
            if not call_result:
                continue

            transcript = call_result.get("transcript", {})
            scenario = call_result.get("scenario", {})
            call_sid = call_result.get("call_sid", "unknown")

            if transcript:
                analysis = self.analyze_transcript(call_sid, transcript, scenario)
                analyses.append({
                    "call_sid": call_sid,
                    "scenario_name": result.get("scenario", "unknown"),
                    "analysis": analysis,
                })

        # Compile final report
        report = self._compile_report(analyses, run_results)

        # Save report
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_path = f"logs/bug_report_{timestamp}.md"
        with open(report_path, "w") as f:
            f.write(report)

        # Also save as JSON for programmatic access
        json_path = f"logs/bug_report_{timestamp}.json"
        with open(json_path, "w") as f:
            json.dump({"analyses": analyses, "all_bugs": self.all_bugs}, f, indent=2)

        logger.info(f"Bug report saved: {report_path}")
        logger.info(f"  Total bugs found: {len(self.all_bugs)}")
        logger.info(f"  Critical: {sum(1 for b in self.all_bugs if b.get('severity') == 'CRITICAL')}")
        logger.info(f"  High: {sum(1 for b in self.all_bugs if b.get('severity') == 'HIGH')}")
        logger.info(f"  Medium: {sum(1 for b in self.all_bugs if b.get('severity') == 'MEDIUM')}")
        logger.info(f"  Low: {sum(1 for b in self.all_bugs if b.get('severity') == 'LOW')}")

        return report_path

    def _compile_report(self, analyses: list[dict], run_results: list[dict]) -> str:
        """Compile a markdown bug report."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        total_calls = len(run_results)
        successful = sum(1 for r in run_results if r.get("status") == "success")
        total_bugs = len(self.all_bugs)

        critical = [b for b in self.all_bugs if b.get("severity") == "CRITICAL"]
        high = [b for b in self.all_bugs if b.get("severity") == "HIGH"]
        medium = [b for b in self.all_bugs if b.get("severity") == "MEDIUM"]
        low = [b for b in self.all_bugs if b.get("severity") == "LOW"]

        passed = sum(1 for a in analyses if a["analysis"].get("scenario_passed", False))

        lines = [
            "# PGAI Athena Agent — Bug Report",
            f"\n**Generated:** {timestamp}",
            f"**Total Calls:** {total_calls} ({successful} successful)",
            f"**Scenarios Passed:** {passed}/{len(analyses)}",
            f"**Total Bugs Found:** {total_bugs}",
            f"  - 🔴 Critical: {len(critical)}",
            f"  - 🟠 High: {len(high)}",
            f"  - 🟡 Medium: {len(medium)}",
            f"  - 🟢 Low: {len(low)}",
            "",
            "---",
            "",
            "## Executive Summary",
            "",
        ]

        # Add summaries from each analysis
        for a in analyses:
            summary = a["analysis"].get("summary", "No summary available.")
            lines.append(f"**{a['scenario_name']}** ({a['call_sid'][:12]}...): {summary}")
            lines.append("")

        lines += [
            "---",
            "",
            "## Bug Details",
            "",
        ]

        # Group bugs by severity
        for severity, bugs, emoji in [
            ("CRITICAL", critical, "🔴"),
            ("HIGH", high, "🟠"),
            ("MEDIUM", medium, "🟡"),
            ("LOW", low, "🟢"),
        ]:
            if not bugs:
                continue

            lines.append(f"### {emoji} {severity} ({len(bugs)} issues)")
            lines.append("")

            for bug in bugs:
                lines += [
                    f"#### {bug.get('id', 'BUG-??')}: {bug.get('title', 'Unknown')}",
                    f"**Severity:** {severity}  ",
                    f"**Call:** `{bug.get('call_sid', 'unknown')}`  ",
                    f"**Scenario:** {bug.get('scenario', 'unknown')}  ",
                    f"**Turn:** {bug.get('timestamp_approx', 'N/A')}",
                    "",
                    f"**What happened:** {bug.get('what_happened', 'N/A')}",
                    "",
                    f"**Agent said:** > {bug.get('agent_quote', 'N/A')}",
                    "",
                    f"**Expected behavior:** {bug.get('expected_behavior', 'N/A')}",
                    "",
                    "---",
                    "",
                ]

        # Quality scores summary
        lines += [
            "## Quality Scores by Call",
            "",
            "| Scenario | Coherence | Completion | Natural | Error Handling | Overall | Passed |",
            "|----------|-----------|------------|---------|----------------|---------|--------|",
        ]

        for a in analyses:
            scores = a["analysis"].get("quality_scores", {})
            passed_str = "✅" if a["analysis"].get("scenario_passed") else "❌"
            lines.append(
                f"| {a['scenario_name']} "
                f"| {scores.get('conversation_coherence', '-')}/5 "
                f"| {scores.get('task_completion', '-')}/5 "
                f"| {scores.get('naturalness', '-')}/5 "
                f"| {scores.get('error_handling', '-')}/5 "
                f"| {scores.get('overall', '-')}/5 "
                f"| {passed_str} |"
            )

        lines += [
            "",
            "---",
            "",
            "## Call Transcripts",
            "",
            "All transcripts are in `transcripts/` directory.",
            "All recordings are in `recordings/` directory.",
            "",
            "| Scenario | Call SID | Transcript | Recording |",
            "|----------|----------|------------|-----------|",
        ]

        for result in run_results:
            call_result = result.get("result", {})
            if not call_result:
                continue
            sid = call_result.get("call_sid", "unknown")
            scenario = result.get("scenario", "unknown")
            transcript_file = f"transcripts/{sid}.json"
            recording_file = call_result.get("recording_paths", ["N/A"])[0] if call_result.get("recording_paths") else "N/A"
            lines.append(f"| {scenario} | `{sid[:20]}...` | [{sid[:8]}.json]({transcript_file}) | [{sid[:8]}.mp3]({recording_file}) |")

        return "\n".join(lines)
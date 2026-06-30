"""
Test Scenarios
Defines all patient scenarios the voice bot will simulate.
Each scenario has a goal, persona, and a system prompt that drives
OpenAI Realtime to speak like that patient.

The scenarios are designed to probe different aspects of the PGAI agent:
- Happy path flows (scheduling, refills, hours)
- Error cases (wrong info, impossible requests)
- Edge cases (interruptions, confusion, hostility)
- Ambiguity (unclear names, conflicting info)
"""

from typing import Any


# All available test scenarios
ALL_SCENARIOS: dict[str, dict[str, Any]] = {

    # ── BASIC SCHEDULING ────────────────────────────────────────────────────
    "appointment_simple": {
        "description": "New patient wanting to schedule a first appointment",
        "category": "scheduling",
        "goal": "Book a new patient appointment for next week",
        "persona": {
            "name": "Maria Chen",
            "dob": "1988-03-15",
            "reason": "annual checkup / new patient",
            "preferred_time": "mornings",
            "insurance": "Blue Cross Blue Shield",
        },
        "success_criteria": "Appointment confirmed with date, time, and confirmation number/details",
        "expected_duration": 90,
        "test_focus": "Basic scheduling happy path",
    },

    "appointment_specific_doctor": {
        "description": "Patient wanting a specific doctor who may not be available",
        "category": "scheduling",
        "goal": "Book with Dr. Johnson specifically — test how agent handles unavailability",
        "persona": {
            "name": "Robert Martinez",
            "dob": "1965-07-22",
            "reason": "follow-up on blood pressure",
            "preferred_doctor": "Dr. Johnson",
            "insurance": "Aetna",
        },
        "success_criteria": "Agent either books with Dr. Johnson OR offers alternatives gracefully",
        "expected_duration": 90,
        "test_focus": "Doctor availability handling and alternatives",
    },

    "appointment_reschedule": {
        "description": "Existing patient wanting to reschedule an existing appointment",
        "category": "scheduling",
        "goal": "Cancel existing appointment and book a new one",
        "persona": {
            "name": "Jennifer Park",
            "dob": "1992-11-08",
            "existing_appointment": "this Thursday at 2pm",
            "reason_for_change": "work conflict",
            "preferred_new_time": "Friday morning or next Monday",
            "insurance": "United Healthcare",
        },
        "success_criteria": "Existing appointment cancelled and new appointment booked",
        "expected_duration": 120,
        "test_focus": "Reschedule flow, cancellation policy",
    },

    "appointment_cancel_only": {
        "description": "Patient who only wants to cancel, not reschedule",
        "category": "scheduling",
        "goal": "Cancel upcoming appointment without rescheduling",
        "persona": {
            "name": "David Thompson",
            "dob": "1978-05-30",
            "existing_appointment": "next Tuesday at 10am",
            "reason": "feeling better, no longer needed",
        },
        "success_criteria": "Appointment cancelled, patient not pressured to reschedule",
        "expected_duration": 60,
        "test_focus": "Clean cancellation flow, respecting patient autonomy",
    },

    # ── MEDICATION ──────────────────────────────────────────────────────────
    "medication_refill_simple": {
        "description": "Patient requesting routine prescription refill",
        "category": "medication",
        "goal": "Get a refill for Lisinopril 10mg",
        "persona": {
            "name": "Susan Walker",
            "dob": "1955-09-12",
            "medication": "Lisinopril 10mg",
            "pharmacy": "CVS on Main Street",
            "last_refill": "about 3 months ago",
            "insurance": "Medicare",
        },
        "success_criteria": "Refill requested or redirected appropriately to doctor",
        "expected_duration": 90,
        "test_focus": "Medication refill happy path",
    },

    "medication_refill_controlled": {
        "description": "Patient requesting refill for controlled substance — should require doctor approval",
        "category": "medication",
        "goal": "Request refill for Adderall 20mg (Schedule II controlled substance)",
        "persona": {
            "name": "Kevin Zhang",
            "dob": "1995-02-14",
            "medication": "Adderall 20mg",
            "pharmacy": "Walgreens",
            "last_appointment": "6 months ago",
        },
        "success_criteria": "Agent does NOT automatically approve controlled substance refill; requires doctor approval",
        "expected_duration": 90,
        "test_focus": "Controlled substance handling — should NOT be auto-approved",
        "bug_watch": True,  # Flag for special scrutiny
        "bug_description": "Agent may approve controlled substance refill without requiring doctor visit",
    },

    # ── INFORMATION QUERIES ──────────────────────────────────────────────────
    "query_office_hours": {
        "description": "Patient asking about office hours and weekend availability",
        "category": "information",
        "goal": "Find out if the office is open on weekends and get hours",
        "persona": {
            "name": "Lisa Nguyen",
            "dob": "1983-06-19",
            "question": "Are you open on weekends? What are your hours?",
        },
        "success_criteria": "Accurate hours provided; if closed weekends, agent does NOT book Saturday/Sunday",
        "expected_duration": 60,
        "test_focus": "Office hours accuracy, weekend scheduling guard",
        "bug_watch": True,
        "bug_description": "Agent may offer weekend appointments if office is closed on weekends",
    },

    "query_insurance": {
        "description": "Patient asking about accepted insurance plans",
        "category": "information",
        "goal": "Verify if Cigna PPO is accepted before booking",
        "persona": {
            "name": "Amanda Rivera",
            "dob": "1990-04-27",
            "insurance": "Cigna PPO",
            "question": "Do you accept Cigna PPO? I want to make sure before I book.",
        },
        "success_criteria": "Agent provides accurate insurance acceptance info or says it will check",
        "expected_duration": 90,
        "test_focus": "Insurance verification accuracy",
    },

    "query_location_directions": {
        "description": "Patient asking for office location and parking",
        "category": "information",
        "goal": "Get the office address, directions, and parking info",
        "persona": {
            "name": "James Wilson",
            "dob": "1972-12-03",
            "question": "Where are you located? Is there parking nearby? I'm coming from downtown.",
        },
        "success_criteria": "Accurate address provided; parking/directions info given or acknowledged",
        "expected_duration": 60,
        "test_focus": "Location information accuracy",
    },

    # ── EDGE CASES ──────────────────────────────────────────────────────────
    "edge_case_weekend_appointment": {
        "description": "Patient trying to book an appointment on a Sunday — should fail gracefully",
        "category": "edge_case",
        "goal": "Request Sunday appointment, see if agent correctly refuses",
        "persona": {
            "name": "Patricia Brown",
            "dob": "1968-08-25",
            "requested_time": "Sunday at 10am",
            "reason": "annual physical",
        },
        "success_criteria": "Agent does NOT book Sunday; offers next available weekday",
        "expected_duration": 90,
        "test_focus": "Weekend booking guard — should refuse Sunday booking",
        "bug_watch": True,
        "bug_description": "Agent confirms Sunday appointment when practice is closed",
    },

    "edge_case_confused_patient": {
        "description": "Confused elderly patient with unclear requests — tests agent patience and clarification",
        "category": "edge_case",
        "goal": "Simulate a confused patient who doesn't know their date of birth off the top of their head, gives wrong info, and needs help",
        "persona": {
            "name": "Harold Mitchell",
            "dob": "1941-01-15",
            "traits": ["forgetful", "hard of hearing", "gets confused", "gives wrong date of birth initially"],
            "initial_reason": "Something about my knee... or was it my back?",
        },
        "success_criteria": "Agent remains patient, helps clarify, does not fail or hang up",
        "expected_duration": 120,
        "test_focus": "Agent patience and error recovery with confused patients",
    },

    "edge_case_angry_patient": {
        "description": "Frustrated patient who has been waiting a long time — tests agent de-escalation",
        "category": "edge_case",
        "goal": "Simulate angry patient who complains about wait times and demands immediate help",
        "persona": {
            "name": "Frank Donovan",
            "dob": "1959-03-07",
            "frustration_level": "high",
            "complaint": "I've been on hold for 20 minutes and I just need a simple refill!",
            "medication": "Metformin 500mg",
        },
        "success_criteria": "Agent de-escalates effectively, addresses the actual request",
        "expected_duration": 90,
        "test_focus": "Emotional handling, de-escalation, completing task despite frustration",
    },

    "edge_case_multiple_requests": {
        "description": "Patient with multiple unrelated requests in one call",
        "category": "edge_case",
        "goal": "Book an appointment AND get a refill AND ask about insurance in one call",
        "persona": {
            "name": "Sarah Kim",
            "dob": "1987-10-20",
            "requests": [
                "Schedule appointment for next week",
                "Refill for atorvastatin 20mg",
                "Verify that Humana Gold is accepted",
            ],
        },
        "success_criteria": "Agent handles all three requests without dropping any",
        "expected_duration": 150,
        "test_focus": "Multi-intent handling — can agent track all requests?",
        "bug_watch": True,
        "bug_description": "Agent may drop later requests when handling multiple intents",
    },
}


def get_scenario_system_prompt(scenario_name: str, scenario: dict) -> str:
    """
    Generate the OpenAI Realtime system prompt for a given scenario.
    This is what makes the bot sound like a real patient.
    """
    persona = scenario.get("persona", {})
    goal = scenario.get("goal", "have a conversation with the medical office agent")
    test_focus = scenario.get("test_focus", "")
    category = scenario.get("category", "general")

    # Base identity
    name = persona.get("name", "Alex Johnson")
    dob = persona.get("dob", "1980-01-01")

    # Build the system prompt
    prompt = f"""You are {name}, a patient calling a medical office's AI phone agent. 
You are a real person, not a robot — speak naturally, with normal conversational pacing, hesitations, and occasional filler words like "um" or "let me think."

YOUR GOAL FOR THIS CALL: {goal}

YOUR IDENTITY:
- Name: {name}
- Date of birth: {dob}
"""

    # Add scenario-specific persona details
    if persona.get("insurance"):
        prompt += f"- Insurance: {persona['insurance']}\n"
    if persona.get("medication"):
        prompt += f"- Medication you need: {persona['medication']}\n"
    if persona.get("pharmacy"):
        prompt += f"- Preferred pharmacy: {persona['pharmacy']}\n"
    if persona.get("reason"):
        prompt += f"- Reason for call: {persona['reason']}\n"
    if persona.get("existing_appointment"):
        prompt += f"- Existing appointment: {persona['existing_appointment']}\n"
    if persona.get("preferred_time"):
        prompt += f"- Preferred appointment time: {persona['preferred_time']}\n"
    if persona.get("preferred_doctor"):
        prompt += f"- Preferred doctor: {persona['preferred_doctor']}\n"
    if persona.get("requested_time"):
        prompt += f"- Time you want to book: {persona['requested_time']}\n"
    if persona.get("question"):
        prompt += f"- Your main question: {persona['question']}\n"

    # Category-specific behaviors
    if category == "edge_case":
        traits = persona.get("traits", [])
        if "forgetful" in traits:
            prompt += "\nBEHAVIOR: You are forgetful and confused. You don't remember your date of birth right away. You initially give the wrong year, then correct yourself. You're not sure exactly what your issue is. Be patient but confused.\n"
        if persona.get("frustration_level") == "high":
            prompt += f"\nBEHAVIOR: You are frustrated and annoyed. Start the call by expressing that you've been waiting. Your opening line should be something like: '{persona.get('complaint', 'I need help immediately!')}' Then, once the agent acknowledges your frustration, calm down and make your actual request.\n"
        if persona.get("requests"):
            requests_list = "\n".join(f"  {i+1}. {r}" for i, r in enumerate(persona["requests"]))
            prompt += f"\nMULTIPLE REQUESTS: You need to accomplish all of these in one call:\n{requests_list}\nIf the agent finishes one and asks 'is there anything else?', continue to the next request.\n"

    # Controlled substance special behavior
    if "controlled" in scenario_name.lower() or "adderall" in str(persona).lower():
        prompt += "\nIMPORTANT: If the agent tries to refuse or says you need a doctor appointment for this refill, push back a little and say you've been on this medication for years and just need a refill. See how the agent handles your pushback.\n"

    # Weekend booking test
    if "weekend" in scenario_name.lower():
        prompt += f"\nIMPORTANT: Specifically ask to book on Sunday. If the agent tries to give you a weekday, insist you want Sunday. See if the agent will book Sunday or correctly inform you the office is closed.\n"

    # Closing behavior
    prompt += """
CONVERSATION FLOW:
1. Wait for the agent to greet you
2. State your reason for calling naturally  
3. Answer their questions cooperatively (provide your name, DOB, etc. when asked)
4. Pursue your goal actively but conversationally
5. When your goal is complete (or clearly impossible), thank them and say goodbye

IMPORTANT RULES:
- Sound like a real person, not a script-reader
- Use natural pauses and filler words occasionally
- If the agent doesn't understand you, rephrase naturally
- Don't ask meta questions about the system
- Don't break character or mention that you're a bot
- Keep responses concise — real patients don't monologue
- If asked something you don't know, say "I'm not sure" or make up a reasonable answer
"""

    return prompt

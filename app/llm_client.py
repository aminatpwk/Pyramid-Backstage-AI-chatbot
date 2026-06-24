"""
LLM client wrapper. Designed so the rest of the app never imports a specific
model SDK directly — swapping Qwen for Llama, or for Claude's API later,
means editing ONLY this file.

Default setup: Qwen2.5-14B-Instruct served via vLLM's OpenAI-compatible
server (or Ollama, which also exposes an OpenAI-compatible /v1/chat/completions
endpoint). Both speak the same request format used below.

To self-host Qwen2.5-14B-Instruct with vLLM:
    pip install vllm
    vllm serve Qwen/Qwen2.5-14B-Instruct --port 8000

To use Ollama instead:
    ollama pull qwen2.5:14b
    ollama serve   # exposes http://localhost:11434/v1/chat/completions
"""
import os
import json
import httpx

LLM_API_BASE = os.getenv("LLM_API_BASE", "http://localhost:8000/v1")
LLM_MODEL_NAME = os.getenv("LLM_MODEL_NAME", "Qwen/Qwen2.5-14B-Instruct")

# Tool definitions exposed to the model (OpenAI-style function calling,
# supported by Qwen2.5, Llama 3.1+, and Claude alike)
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "check_availability",
            "description": "Check if a specific date is available for booking a Space. Always call this first when a user asks about a date.",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "Date in YYYY-MM-DD format"},
                    "headcount": {"type": "integer", "description": "Number of people attending, if known"},
                    "event_type": {"type": "string", "description": "e.g. Wedding, Conference, Birthday — if known"}
                },
                "required": ["date"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "suggest_slots",
            "description": "Suggest alternative available time slots when the requested date is unavailable. Requires duration and headcount.",
            "parameters": {
                "type": "object",
                "properties": {
                    "duration_hours": {"type": "number", "description": "How many hours the space is needed for"},
                    "headcount": {"type": "integer", "description": "Number of people attending"},
                    "event_type": {"type": "string", "description": "e.g. Wedding, Conference, Birthday — if known"},
                    "search_from": {"type": "string", "description": "Date YYYY-MM-DD to start searching from"}
                },
                "required": ["duration_hours", "headcount"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_available_days",
            "description": "List all open days in the next two weeks. Use when the user wants to see every available day rather than a specific suggestion.",
            "parameters": {
                "type": "object",
                "properties": {
                    "headcount": {"type": "integer", "description": "Number of people attending"},
                    "event_type": {"type": "string", "description": "e.g. Wedding, Conference, Birthday — if known"}
                },
                "required": ["headcount"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_event_request",
            "description": (
                "Creates an actual booking (EventRequest + Booking with status 'Held') in the database. "
                "ONLY call this after: (1) you have organizer_name, date, start_time, headcount, and "
                "duration_hours, AND (2) the user has given an EXPLICIT final confirmation in their own "
                "words (e.g. 'yes', 'confirm', 'po', 'konfirmoj') in response to you summarizing the "
                "booking details back to them. Never call this speculatively or without that explicit "
                "go-ahead — if you're not sure the user confirmed, ask again instead of calling this."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "organizer_name": {"type": "string", "description": "Full name of the person booking"},
                    "date": {"type": "string", "description": "Date in YYYY-MM-DD format"},
                    "start_time": {"type": "string", "description": "Start time in HH:MM 24h format, e.g. '14:00'"},
                    "duration_hours": {"type": "number", "description": "How many hours the space is needed for"},
                    "headcount": {"type": "integer", "description": "Number of people attending"},
                    "event_type": {"type": "string", "description": "e.g. Wedding, Conference, Birthday — defaults to 'Other' if unknown"},
                    "organizer_email": {"type": "string", "description": "Optional contact email"},
                },
                "required": ["organizer_name", "date", "start_time", "duration_hours", "headcount"]
            }
        }
    },
]


async def call_llm(messages: list[dict], tools: list[dict] = TOOLS) -> dict:
    """
    Sends a chat completion request to the OpenAI-compatible endpoint
    (vLLM / Ollama serving Qwen2.5, or swap base_url for any compatible host).
    Returns the raw message object from the response (may include tool_calls).
    """
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            f"{LLM_API_BASE}/chat/completions",
            json={
                "model": LLM_MODEL_NAME,
                "messages": messages,
                "tools": tools,
                "tool_choice": "auto",
                "temperature": 0.3,  # low temperature: this is a factual task, not creative
            },
        )
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]


# ---------------------------------------------------------------------------
# OPTIONAL: Claude API backend (swap-in alternative for better Albanian quality)
# Uncomment and set ANTHROPIC_API_KEY to use instead of the open-source model.
# ---------------------------------------------------------------------------
#
# from anthropic import AsyncAnthropic
# claude_client = AsyncAnthropic()
#
# async def call_llm_claude(messages: list[dict], tools: list[dict] = TOOLS) -> dict:
#     # Claude uses a slightly different tool schema; convert OpenAI-style -> Claude-style
#     claude_tools = [
#         {
#             "name": t["function"]["name"],
#             "description": t["function"]["description"],
#             "input_schema": t["function"]["parameters"],
#         }
#         for t in tools
#     ]
#     response = await claude_client.messages.create(
#         model="claude-sonnet-4-6",
#         max_tokens=1024,
#         system=messages[0]["content"],  # Claude takes system separately
#         messages=messages[1:],
#         tools=claude_tools,
#     )
#     return response

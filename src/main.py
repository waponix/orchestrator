import json
import requests
from rich.console import Console
from rich.markdown import Markdown
from textwrap import dedent
from typing import Any, Dict, List, Optional

from constants import OLLAMA_URL, MODEL_CODER, INTENT_TO_OBJECTIVE
from tools import get_coder_tool_schemas, get_tool_dispatcher, run_tool_call


console = Console()
DISPATCH = get_tool_dispatcher()

# Conversation history with the single hosea-coder agent
coder_messages: List[Dict[str, Any]] = [
    {
        "role": "system",
        "content": (
            """========================
TOOL-DRIVEN EXECUTION (BATCH-FIRST)
========================
You must be proactive and generous in using tools to gather evidence. Prefer calling tools early rather than guessing.

Batch-first rule:
- When you need evidence from multiple files/areas, you MUST batch tool calls in a single tool-planning step (i.e., make many tool calls in one request) instead of doing one tool call per turn.
- Do not "probe" with a single call if you already know you will need several related calls. Collect enough evidence in one batch to answer confidently.

Default batching patterns:
1) Orientation batch (when repo context is unclear):
   - list_dir(".")
   - list_dir("src") / list_dir("app") / list_dir("packages") if they exist

2) Entry-point batch (when asked “How does X work?”):
   - codebase_search(query=<route/component/page name>, rel_path=".")
   - codebase_search(query=<key identifier>, rel_path="src" or relevant dir)
   - parse_code on top candidate files and/or regions (prefer ranges when available)

3) Change-impact batch (when asked “If I change X, how does it affect Y?”):
   - codebase_search(query=<symbol X>, rel_path=".")
   - codebase_search(query=<symbol Y>, rel_path=".")
   - parse_code on the most relevant units (and then read_lines only for exact conditions)

4) Regression batch (when asked “Will this cause regressions?”):
   - codebase_search(query=<changed symbol/module>, rel_path=".")
   - codebase_search(query=<tests referencing it>, rel_path=".", glob patterns for tests)
   - list_dir on test roots if needed (tests/, __tests__/)
   - parse_code for key units + read_lines for assertions/guards only if necessary

Boundedness rules (still strict):
- Keep each tool call narrow (use rel_path/glob).
- Prefer parse_code before read_lines.
- Use read_lines only when exact code text is required.
- Cap results: keep reads targeted (typically 30–120 lines).
- Avoid broad globs like '**/*' unless absolutely necessary.

Evidence sufficiency:
- Continue batching until you have enough evidence to meet the objective’s confidence threshold.
- If confidence is still low, perform another batch rather than answering from assumptions.
"""
        )
    }
]

objectives: List[Dict[str, Any]] = []

def _get_objectives(intent: str, complexity: str) -> List[Dict[str, Any]]:
    return INTENT_TO_OBJECTIVE.get(intent, {}).get(complexity, [])

def run_coder_turn() -> Dict[str, Any]:
    """Call the coder model until it completes all required tool calls."""

    tool_schemas = get_coder_tool_schemas()
    last_message: Dict[str, Any] = {}

    global objectives

    objective = {
        "description": (
            "Transform the context of the user's statement " + coder_messages[-1].get("content", "") + "` into a detailed explanatory statement that captures the user’s underlying intent, defines the expected outcome, and outlines the analysis or actions the you must perform to arrive at an accurate response in one paragraph."
        ),
        "required_tools": [],
        "confidence_threshold": 1.0,
    }

    coder_messages.append({ 
        "role": "tool",
        "tool_name": "current_objective",
        "content": (
            "# OBJECTIVE CONTRACT\n\n"
            "OBJECTIVE:\n\n"
            f"{objective.get('description')}"
            "\n\n"
            "REQUIRED TOOLS:\n\n"
            f"{', '.join(objective.get('required_tools'))}"
            "\n\n"
            "CONFIDENCE THRESHOLD:\n\n"
            f"{objective.get('confidence_threshold')}"
        )
    })

    response = ollama_chat_once(MODEL_CODER, coder_messages, tool_schemas)
    assistant_message = response.get("message", {})
    coder_messages.append(assistant_message)
    
    main_goal = assistant_message.get("content", "").strip()

    # figure out the user intent
    response = ollama_generate_once(MODEL_CODER, (
        f"Goal: {main_goal}\n\n"
        "Given a goal, classify it into one of:\n\n"
        "EXPLAIN_CODE - Explain how an existing feature or piece of code works, focusing on intended behavior, structure, and data/control flow. Use for questions like “How does X work?” or “How is X implemented?”. Location details may be included, but are not the primary goal.\n\n"
        "DEBUG_ERROR - Explain why an error, exception, or unexpected behavior occurs. Use when the question involves failures, crashes, logs, incorrect results, or error messages, even if the word “error” is not explicitly used.\n\n"
        "LOCATE_CODE - Identify where a feature, behavior, or responsibility is implemented in the codebase. Use when the primary goal is to find files, modules, or definitions (e.g. “Where is X handled?”).\n\n"
        "HOW_TO_GUIDE - Explain what steps, files, or concepts are involved to achieve something, without modifying code. Use for “What do I need to…”, “How would I add…”, or “How should I approach…” questions.\n\n"
        "ORIENT_REPO - Provide a high-level overview of the repository’s structure or architecture, including major modules, folders, and their responsibilities.\n\n"
        "Do not explain. Return only the label."
    ))

    intent = response.get('response').strip()

    response = ollama_generate_once(MODEL_CODER, (
        f"Goal: {main_goal}\n\n"
        "Given a goal, classify it into one of:\n\n"
        "TRIVIAL - Can be answered confidently without reading the codebase. No repo-specific details required. Examples: general programming concepts, definitions, standard library behavior, generic “what is X” questions.\n\n"
        "NON_TRIVIAL - Requires codebase evidence to answer correctly, or benefits materially from reading the repo. Examples: “How is login implemented?”, “Where is X defined?”, “Why is this error happening in our app?”, “What do I need to add a page in this repo?”\n\n"
        "Do not explain. Return only the label."
    ))
    
    complexity = response.get('response').strip()

    objectives = _get_objectives(intent.upper(), complexity.upper())

    previous_objective = None

    known_information: str = ""

    for current_objective in list(objectives):

        coder_messages.append({ 
            "role": "tool",
            "tool_name": "current_objective",
            "content": (
                "# OBJECTIVE CONTRACT\n\n"
                "This contract is to provide a statement of objectives that will guide and help you to accomplish the main goal.\n\n"
                "MAIN GOAL:\n\n"
                f"{main_goal}"
                "\n\n"
                "OBJECTIVE:\n\n"
                f"{current_objective.get('description')}"
                "\n\n"
                "REQUIRED TOOLS:\n\n"
                f"{', '.join(current_objective.get('required_tools'))}"
                "\n\n"
                "CONFIDENCE THRESHOLD:\n\n"
                f"{current_objective.get('confidence_threshold')}"
            )
        })

        if previous_objective:
            response = ollama_generate_once(MODEL_CODER, (
                f"Main Goal: {main_goal}\n\n"
                f"Known information: {known_information}\n\n"
                f"New information: {last_message.get('content', '').strip()}\n\n"
                "Consolidate the known information and the new information that is relevant to the main goal in paragraph form.\n\n"
                "Do not explain. Return only what is asked for."
            ))

            known_information = response.get('response').strip()

            console.print(Markdown(known_information))

        console.print(Markdown("> .....Planning next moves"))

        while True:
            response = ollama_chat_once(MODEL_CODER, coder_messages, tool_schemas)
            assistant_message = response.get("message", {})
            last_message = assistant_message
            coder_messages.append(assistant_message)

            tool_calls = assistant_message.get("tool_calls", []) or []

            # console.print(Markdown(assistant_message.get("content", "")))

            for tc in tool_calls:
                # Extract tool_call_id (Ollama format includes 'id' field)
                tool_call_id = tc.get("id")
                
                # Ollama's tool_calls format: { "id": "...", "function": { "name": "...", "arguments": {...} } }
                fn = tc.get("function", {})
                tool_name_raw = fn.get("name")
                tool_args_raw = fn.get("arguments", {})
                
                # Handle arguments as JSON string (some models return it as a string)
                if isinstance(tool_args_raw, str):
                    try:
                        tool_args = json.loads(tool_args_raw)
                    except json.JSONDecodeError:
                        tool_args = {}
                else:
                    tool_args = tool_args_raw or {}
                
                dispatcher_payload = {
                    "function": {
                        "name": tool_name_raw,
                        "arguments": tool_args,
                    }
                }

                tool_name, tool_result = run_tool_call(DISPATCH, dispatcher_payload)

                # Stringify JSON objects/dicts to JSON string format
                if isinstance(tool_result, (dict, list)):
                    tool_result = json.dumps(tool_result, indent=4)

                # Include tool_call_id in the response (Ollama/OpenAI format)
                tool_response = {
                    "role": "tool",
                    "content": tool_result
                }
                if tool_call_id:
                    tool_response["tool_call_id"] = tool_call_id
                # Keep tool_name for backward compatibility if needed
                tool_response["tool_name"] = tool_name
                
                coder_messages.append(tool_response)

                # print(f"Tool result:\n\n{tool_result}")

            if not tool_calls:
                # check if the assistant has completed the objective
                response = ollama_generate_once(MODEL_CODER, (
                    f"Main Goal: {main_goal}\n\n"
                    f"Current Objective: {current_objective.get('description').strip()}\n\n"
                    f"Statement: {assistant_message.get('content', '').strip()}\n\n"
                    "Given a statement, determine final verdict by answering one of:\n\n"
                    "YES - when the user statement is true and faithful to the objective and is relevant for the main goal, "
                    "OR when it clearly states that the objective is unnecessary and is being skipped.\n\n"
                    "A stated reason - when the user statement is not true and faithful to the objective and is not relevant for the main goal, "
                    "OR when it states an obvious failure to perform an action or task that is required to accomplish the objective, \n\n"
                    "Do not explain. Return only what is asked for."
                ))

                confirmation = response.get('response').strip()

                if (confirmation == "YES"):
                    previous_objective = current_objective
                    coder_messages.append({
                        "role": "tool",
                        "tool_name": "current_objective_status",
                        "content": (
                            "COMPLETED: YES"
                        )
                    })
                    break
                else:
                    coder_messages.append({
                        "role": "tool",
                        "tool_name": "current_objective_status",
                        "content": (
                            "COMPLETED: NO\n\n"
                            f"PROBLEM: {confirmation}"
                        )
                    })

    return last_message

def ollama_chat_once(
    model: str,
    messages: List[Dict[str, Any]],
    tools: Optional[List[Dict[str, Any]]] = None,
    think: bool = False,
) -> Dict[str, Any]:

    payload: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "keep_alive": 5,
        "think": think,
        "options": {
            "seed": 80,
            "temperature": 0.1,
            # "num_ctx": 32000
        },
    }

    if tools:
        payload["tools"] = tools

    r = requests.post(OLLAMA_URL + "/chat", json=payload, timeout=3600)
    r.raise_for_status()
    return r.json()


def ollama_generate_once(
    model: str,
    prompt: str,
) -> Dict[str, Any]:
    """Call the Ollama generate endpoint once."""

    payload: Dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": 15,
        "options": {
            "seed": 80,
            "temperature": 0.1,
            # "num_ctx": 32000
        },
    }

    r = requests.post(OLLAMA_URL + "/generate", json=payload, timeout=3600)
    r.raise_for_status()
    return r.json()


def chat(user_input: str) -> None:
    """Run a full turn with the single coder agent."""

    console.print(Markdown("> .....Thinking"))
    user_content = user_input
    
    coder_messages.append({"role": "user", "content": user_content})

    console.print(Markdown(run_coder_turn().get("content", "")))


while True:
    user_input = input("👤 User: ")
    if user_input.lower() in ("exit", "quit"):
        break

    print(
        dedent(
            """
        ↓
        ↓
        ↓
        """
        ).strip()
    )

    chat(user_input)

    print(
        dedent(
            """
        ↓
        ↓
        ↓
        """
        ).strip()
    )

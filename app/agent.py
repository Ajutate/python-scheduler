"""
LangChain Agent that uses ChatOpenAI via LiteLLM proxy.
Tools are loaded dynamically from the MCP server (stdio) at runtime
so the agent auto-discovers available tools.
"""

import asyncio
import logging
import threading
import time
import uuid
from typing import Optional

from langchain.agents import create_agent
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver

from app.config import get_settings
from app.intent_config import AGENT_SYSTEM_PROMPT, VALID_INTENTS
from app.mcp_client import get_mcp_tools

logger = logging.getLogger(__name__)
settings = get_settings()


def _build_llm() -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.openai_model,
        temperature=settings.openai_temperature,
        openai_api_key=settings.openai_api_key,
        openai_api_base=settings.openai_api_base,
    )


# ── Persistent event loop running in a background daemon thread ──
# Avoids the Windows "Event loop is closed" error caused by repeated asyncio.run().
_loop = asyncio.new_event_loop()
_loop_thread = threading.Thread(target=_loop.run_forever, daemon=True)
_loop_thread.start()


def _run_async(coro):
    """Submit a coroutine to the persistent loop and wait for the result."""
    return asyncio.run_coroutine_threadsafe(coro, _loop).result()


# ── Agent factory — each call gets its own MCP session to avoid stdio bottleneck ──

def _create_agent():
    """
    Create a fresh agent with its own MCP tool connection.
    Each invocation spawns a new MCP stdio subprocess so that concurrent
    threads do not serialize on a single pipe.
    """
    tools = _run_async(get_mcp_tools())
    llm = _build_llm()
    checkpointer = InMemorySaver()
    agent = create_agent(llm, tools, checkpointer=checkpointer)
    logger.info(
        f"Agent created — model={settings.openai_model}, "
        f"tools={[t.name for t in tools]}"
    )
    return agent


def process_hl_query(
    account_number: str,
    email_body: str,
    mobile_number: Optional[str] = None,
) -> dict:
    """Process a single HL query through the LangChain agent. Fully synchronous."""
    logger.info(f"process_hl_query start — account={account_number}, email_len={len(email_body or '')}")

    agent = _create_agent()

    user_message = (
        f"Process the following HL query.\n\n"
        f"Account Number: {account_number}\n"
        f"Mobile Number: {mobile_number or 'Not provided'}\n\n"
        f"--- EMAIL (may contain quoted history — use ONLY the latest customer message) ---\n"
        f"{email_body}\n"
        f"--- END EMAIL ---\n\n"
        f"Identify ALL customer intents from the latest message only.\n"
        f"If no customer message exists in the thread, return NO_CUSTOMER_MESSAGE."
    )

    logger.info(f"Invoking agent — account={account_number}")
    thread_id = f"{uuid.uuid4().hex}-{int(time.time() * 1000000)}"
    logger.info(f"Agent thread_id={thread_id} — account={account_number}")
    config = {"thread_id": thread_id}
    result = _run_async(agent.ainvoke({
        "messages": [
            SystemMessage(content=AGENT_SYSTEM_PROMPT),
            HumanMessage(content=user_message),
        ]
    }, config=config))
    logger.info(f"Agent response :{result}")
    # Extract the final AI message
    messages = result.get("messages", [])
    final_message = messages[-1].content if messages else ""
    logger.info(f"Agent response received — account={account_number}, message_count={len(messages)}")

    # Collect tool call info and tool results
    tool_calls = []
    tool_results = []
    intent_valid: bool | None = None

    for msg in messages:
        if hasattr(msg, "tool_calls") and msg.tool_calls:
            for tc in msg.tool_calls:
                tool_calls.append({
                    "tool": tc.get("name", ""),
                    "args": tc.get("args", {}),
                })
                logger.info(
                    f"Tool called — account={account_number}, "
                    f"tool={tc.get('name', '')}, args={tc.get('args', {})}"
                )
        if hasattr(msg, "type") and msg.type == "tool":
            tool_content = msg.content
            # Extract text from list-of-dicts format if needed
            if isinstance(tool_content, list):
                tool_content = " ".join(
                    item.get("text", "") for item in tool_content if isinstance(item, dict)
                )
            tool_results.append({
                "tool": getattr(msg, "name", ""),
                "tool_call_id": getattr(msg, "tool_call_id", ""),
                "result": tool_content,
            })
            logger.info(
                f"Tool result — account={account_number}, "
                f"tool_call_id={getattr(msg, 'tool_call_id', 'unknown')}, "
                f"content={str(tool_content)[:500]}"
            )

    # Parse detected_intents from the agent's final JSON response
    detected_intent_map: dict = {"valid_intent": [], "invalid_intent": []}
    if final_message:
        try:
            import json as _json
            parsed = _json.loads(final_message)
            raw_intents = parsed.get("detected_intents")
            if isinstance(raw_intents, dict):
                detected_intent_map["valid_intent"] = raw_intents.get("valid_intent") or []
                detected_intent_map["invalid_intent"] = raw_intents.get("invalid_intent") or []
            elif parsed.get("detected_intent"):
                single = parsed["detected_intent"]
                if single in VALID_INTENTS:
                    detected_intent_map["valid_intent"] = [single]
                else:
                    detected_intent_map["invalid_intent"] = [single]
            intent_valid = parsed.get("intent_valid")
        except Exception:
            logger.error(f"Failed to parse agent JSON response for account={account_number}")

    if intent_valid is None:
        intent_valid = bool(detected_intent_map["valid_intent"])

    logger.info(
        f"process_hl_query done — account={account_number}, "
        f"intent_valid={intent_valid}, "
        f"valid_intents={detected_intent_map['valid_intent']}, "
        f"invalid_intents={detected_intent_map['invalid_intent']}, "
        f"tool_calls={[tc['tool'] for tc in tool_calls]}"
    )

    return {
        "result": final_message,
        "tool_calls": tool_calls,
        "tool_results": tool_results,
        "detected_intent": detected_intent_map,
        "intent_valid": intent_valid,
    }

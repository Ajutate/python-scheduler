"""
Simple LLM call — intent classification only, no tool calls.

Used when no_of_interactions is NULL or 0 (first-time query).
The LLM identifies valid/invalid intents, and a configurable
response template is returned instead of a tool-generated response.
"""

import json
import logging
from typing import Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.config import get_settings
from app.intent_config import (
    INVALID_INTENT_RESPONSE_TEMPLATE,
    SIMPLE_LLM_DEFAULT_RESPONSE_TEMPLATE,
    SIMPLE_LLM_SYSTEM_PROMPT,
    VALID_INTENTS,
)

logger = logging.getLogger(__name__)
settings = get_settings()


# Reuse a single ChatOpenAI instance (no tools bound)
_llm: Optional[ChatOpenAI] = None


def _get_llm() -> ChatOpenAI:
    global _llm
    if _llm is None:
        _llm = ChatOpenAI(
            model=settings.openai_model,
            temperature=settings.openai_temperature,
            openai_api_key=settings.openai_api_key,
            openai_api_base=settings.openai_api_base,
        )
    return _llm


def process_simple_llm_query(
    account_number: str,
    email_body: str,
    mobile_number: Optional[str] = None,
) -> dict:
    """
    Simple LLM call — classify intents only, return templated response.
    No tool calls are made.
    """
    logger.info(
        f"process_simple_llm_query start — account={account_number}, "
        f"email_len={len(email_body or '')}"
    )

    llm = _get_llm()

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

    logger.info(f"Invoking simple LLM — account={account_number}")
    ai_message = llm.invoke([
        SystemMessage(content=SIMPLE_LLM_SYSTEM_PROMPT),
        HumanMessage(content=user_message),
    ])
    raw_content = ai_message.content or ""
    logger.info(f"Simple LLM response — account={account_number}, content={raw_content[:500]}")

    # Parse intent classification
    detected_intent_map: dict = {"valid_intent": [], "invalid_intent": []}
    intent_valid = False
    try:
        parsed = json.loads(raw_content)
        raw_intents = parsed.get("detected_intents")
        if isinstance(raw_intents, dict):
            detected_intent_map["valid_intent"] = raw_intents.get("valid_intent") or []
            detected_intent_map["invalid_intent"] = raw_intents.get("invalid_intent") or []
        intent_valid = parsed.get("intent_valid", False)
    except Exception:
        logger.error(f"Failed to parse simple LLM JSON for account={account_number}")

    if intent_valid is None:
        intent_valid = bool(detected_intent_map["valid_intent"])

    # Build templated response
    if intent_valid:
        response = SIMPLE_LLM_DEFAULT_RESPONSE_TEMPLATE.format(
            account_number=account_number,
        )
    else:
        response = INVALID_INTENT_RESPONSE_TEMPLATE.format(
            account_number=account_number,
        )

    result_json = json.dumps({
        "detected_intents": detected_intent_map,
        "intent_valid": intent_valid,
        "entities": {},
        "response": response,
    })

    logger.info(
        f"process_simple_llm_query done — account={account_number}, "
        f"intent_valid={intent_valid}, "
        f"valid_intents={detected_intent_map['valid_intent']}, "
        f"invalid_intents={detected_intent_map['invalid_intent']}"
    )

    return {
        "result": result_json,
        "tool_calls": [],
        "tool_results": [],
        "detected_intent": detected_intent_map,
        "intent_valid": intent_valid,
    }

"""
LangChain Agent that uses ChatOpenAI via LiteLLM proxy.
Tools are loaded dynamically from the MCP server (stdio) at runtime
so the agent auto-discovers available tools.
"""

import logging
from typing import Optional

from langchain.agents import create_agent
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.config import get_settings
from app.mcp_client import get_mcp_tools

logger = logging.getLogger(__name__)
settings = get_settings()

SYSTEM_PROMPT = """You are an intelligent HL Query Processing Agent. Your job is to process customer HL queries efficiently.

For each query you receive, you MUST follow these steps:
1. First, validate the account number using the validate_account tool.
2. Classify the email body using the classify_email tool.
3. Extract key entities from the email using the extract_key_entities tool.
4. Summarize the email using the summarize_email tool.
5. Generate a professional response draft using the generate_response_draft tool with the classification result.

Always use the tools available to you. Return a final JSON response with:
- "classification": the email classification
- "summary": the email summary
- "entities": extracted entities
- "draft_response": the generated response draft
- "account_valid": whether the account number is valid
"""


def _build_llm() -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.openai_model,
        temperature=settings.openai_temperature,
        openai_api_key=settings.openai_api_key,
        openai_api_base=settings.openai_api_base,
    )


async def process_hl_query(
    account_number: str,
    email_body: str,
    mobile_number: Optional[str] = None,
) -> dict:
    """
    Process a single HL query through the LangChain agent.
    Tools are loaded dynamically from the MCP server via stdio —
    the agent autonomously decides which tools to call.
    """
    llm = _build_llm()

    # Tools are discovered from the MCP server automatically
    tools = await get_mcp_tools()

    agent = create_agent(llm, tools)

    user_message = (
        f"Process the following HL query:\n\n"
        f"Account Number: {account_number}\n"
        f"Mobile Number: {mobile_number or 'Not provided'}\n"
        f"Email Body:\n{email_body}\n\n"
        f"Analyze this query using your available tools and produce a complete response."
    )

    result = await agent.ainvoke({
        "messages": [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=user_message),
        ]
    })

    # Extract the final AI message
    messages = result.get("messages", [])
    final_message = messages[-1].content if messages else ""

    # Collect tool call info for audit
    tool_calls = []
    detected_intent = ""
    for msg in messages:
        if hasattr(msg, "tool_calls") and msg.tool_calls:
            for tc in msg.tool_calls:
                tool_calls.append({
                    "tool": tc.get("name", ""),
                    "args": tc.get("args", {}),
                })
                # Capture classification from classify_email tool as detected intent
                if tc.get("name") == "classify_email":
                    detected_intent = tc.get("args", {}).get("email_body", "")
        # If a tool message comes back from classify_email, use its content
        if hasattr(msg, "name") and msg.name == "classify_email" and hasattr(msg, "content"):
            detected_intent = msg.content

    return {
        "result": final_message,
        "tool_calls": tool_calls,
        "detected_intent": detected_intent,
    }

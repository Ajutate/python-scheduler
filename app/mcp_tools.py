"""
MCP Server tools for processing HL queries.
These tools are exposed via the MCP protocol and can be invoked
by the LangChain agent to decide which action to take.
"""

import json
import logging
from mcp.server.fastmcp import FastMCP

logger = logging.getLogger(__name__)

mcp = FastMCP("hl-query-processor")


@mcp.tool()
def classify_email(email_body: str) -> str:
    """Classify the intent of an HL query email body.

    Analyzes the email content and returns a classification such as:
    - ACCOUNT_INQUIRY
    - COMPLAINT
    - SERVICE_REQUEST
    - BILLING_ISSUE
    - GENERAL_QUERY

    Args:
        email_body: The raw email body text to classify.
    """
    body_lower = email_body.lower()
    if any(w in body_lower for w in ["bill", "charge", "invoice", "payment", "amount due"]):
        return json.dumps({"classification": "BILLING_ISSUE", "confidence": 0.85})
    if any(w in body_lower for w in ["complaint", "unhappy", "dissatisfied", "terrible", "worst"]):
        return json.dumps({"classification": "COMPLAINT", "confidence": 0.80})
    if any(w in body_lower for w in ["service", "request", "setup", "activate", "cancel"]):
        return json.dumps({"classification": "SERVICE_REQUEST", "confidence": 0.80})
    if any(w in body_lower for w in ["account", "balance", "status", "details"]):
        return json.dumps({"classification": "ACCOUNT_INQUIRY", "confidence": 0.75})
    return json.dumps({"classification": "GENERAL_QUERY", "confidence": 0.50})


@mcp.tool()
def extract_key_entities(email_body: str) -> str:
    """Extract key entities and data points from an HL query email body.

    Returns structured data with entities found such as dates, amounts,
    reference numbers, and action items mentioned in the email.

    Args:
        email_body: The raw email body text to analyze.
    """
    import re

    entities: dict = {
        "dates": re.findall(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", email_body),
        "amounts": re.findall(r"\$[\d,]+\.?\d*", email_body),
        "reference_numbers": re.findall(r"\b[A-Z]{2,4}-?\d{4,}\b", email_body),
        "emails_mentioned": re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", email_body),
        "phone_numbers": re.findall(r"\b\d{3}[-.]?\d{3}[-.]?\d{4}\b", email_body),
    }
    return json.dumps(entities)


@mcp.tool()
def generate_response_draft(
    account_number: str,
    classification: str,
    email_body: str,
    mobile_number: str = "",
) -> str:
    """Generate a draft response for an HL query based on classification and account context.

    Produces a professional response draft that addresses the customer's query.

    Args:
        account_number: The customer's account number.
        classification: The classified query type (e.g. BILLING_ISSUE).
        email_body: The original email body for context.
        mobile_number: Optional mobile number for the customer.
    """
    response_templates = {
        "BILLING_ISSUE": (
            f"Dear Customer (Account: {account_number}),\n\n"
            "Thank you for reaching out regarding your billing concern. "
            "We have reviewed your account and will address the billing matter promptly. "
            "Our billing team will investigate and respond within 2 business days.\n\n"
            "Best regards,\nHL Support Team"
        ),
        "COMPLAINT": (
            f"Dear Customer (Account: {account_number}),\n\n"
            "We sincerely apologize for the inconvenience. Your complaint has been escalated "
            "to our resolution team. A dedicated case manager will contact you within 24 hours"
            f"{' on ' + mobile_number if mobile_number else ' via email'}.\n\n"
            "Best regards,\nHL Support Team"
        ),
        "SERVICE_REQUEST": (
            f"Dear Customer (Account: {account_number}),\n\n"
            "Thank you for your service request. We have logged your request and our "
            "service team will process it within 3-5 business days.\n\n"
            "Best regards,\nHL Support Team"
        ),
        "ACCOUNT_INQUIRY": (
            f"Dear Customer (Account: {account_number}),\n\n"
            "Thank you for your account inquiry. We have reviewed your account details "
            "and will provide the requested information shortly.\n\n"
            "Best regards,\nHL Support Team"
        ),
    }
    draft = response_templates.get(
        classification,
        f"Dear Customer (Account: {account_number}),\n\n"
        "Thank you for contacting us. Your query has been received and is being processed. "
        "We will respond within 3-5 business days.\n\n"
        "Best regards,\nHL Support Team",
    )
    return json.dumps({"draft_response": draft, "classification": classification})


@mcp.tool()
def validate_account(account_number: str) -> str:
    """Validate the format and basic structure of an account number.

    Args:
        account_number: The account number to validate.
    """
    import re

    is_valid = bool(re.match(r"^[A-Za-z0-9]{6,20}$", account_number))
    return json.dumps({
        "account_number": account_number,
        "is_valid": is_valid,
        "message": "Account number format is valid." if is_valid else "Invalid account number format.",
    })


@mcp.tool()
def summarize_email(email_body: str) -> str:
    """Produce a concise summary of the HL query email body.

    Args:
        email_body: The raw email body text to summarize.
    """
    sentences = [s.strip() for s in email_body.replace("\n", " ").split(".") if s.strip()]
    summary = ". ".join(sentences[:3]) + "." if sentences else "Empty email body."
    return json.dumps({"summary": summary, "original_length": len(email_body)})


def main():
    """Entry point for running the MCP server via stdio transport."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

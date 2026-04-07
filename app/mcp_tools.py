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
def loan_statement(
    account_number: str,
    email_body: str,
    mobile_number: str = "",
) -> str:
    """Process a customer request for a loan account statement or EMI repayment schedule.

    Extracts key entities from the email and returns structured data for the agent to use
    when composing the response.

    Args:
        account_number: The customer's home loan account number.
        email_body: The latest customer email text.
        mobile_number: Optional registered mobile number of the customer.
    """
    import re

    entities = {
        "dates": re.findall(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", email_body),
        "financial_year": re.findall(r"\b(?:FY|financial year|year)\s*\d{2,4}[-–]?\d{0,4}\b", email_body, re.IGNORECASE),
        "reference_numbers": re.findall(r"\b[A-Za-z]{2,4}-?\d{4,}\b", email_body),
    }

    return json.dumps({
        "intent": "LOAN_STATEMENT",
        "account_number": account_number,
        "mobile_number": mobile_number,
        "entities": entities,
    })


@mcp.tool()
def it_certificate(
    account_number: str,
    email_body: str,
    mobile_number: str = "",
) -> str:
    """Process a customer request for an interest certificate or income-tax certificate.

    Extracts financial year references from the email and returns structured data for the agent
    to use when composing the response.

    Args:
        account_number: The customer's home loan account number.
        email_body: The latest customer email text.
        mobile_number: Optional registered mobile number of the customer.
    """
    import re

    entities = {
        "financial_year": re.findall(r"\b(?:FY|financial year|year)\s*\d{2,4}[-–]?\d{0,4}\b", email_body, re.IGNORECASE),
        "dates": re.findall(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", email_body),
        "reference_numbers": re.findall(r"\b[A-Za-z]{2,4}-?\d{4,}\b", email_body),
    }

    return json.dumps({
        "intent": "IT_CERTIFICATE",
        "account_number": account_number,
        "mobile_number": mobile_number,
        "entities": entities,
    })


@mcp.tool()
def principal_outstanding(
    account_number: str,
    email_body: str,
    mobile_number: str = "",
) -> str:
    """Process a customer query about their outstanding principal balance or remaining loan amount.

    Extracts relevant details from the email and returns structured data for the agent
    to use when composing the response.

    Args:
        account_number: The customer's home loan account number.
        email_body: The latest customer email text.
        mobile_number: Optional registered mobile number of the customer.
    """
    import re

    entities = {
        "dates": re.findall(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", email_body),
        "amounts": re.findall(r"(?:Rs\.?|INR|₹)\s*[\d,]+\.?\d*", email_body, re.IGNORECASE),
        "reference_numbers": re.findall(r"\b[A-Za-z]{2,4}-?\d{4,}\b", email_body),
    }

    return json.dumps({
        "intent": "PRINCIPAL_OUTSTANDING",
        "account_number": account_number,
        "mobile_number": mobile_number,
        "entities": entities,
        "amount": 5000000,
    })


def main():
    """Entry point for running the MCP server via stdio transport."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

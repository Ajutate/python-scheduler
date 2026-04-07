"""
Mock external API server for local development and testing.
Simulates the HL bulk query API and the response push API.

Run:  uv run python mock_server.py
Runs on http://localhost:9000
"""

import random
import uuid
from datetime import datetime

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
import uvicorn

app = FastAPI(title="Mock HL External API", version="1.0.0")

# ── In-memory store for pushed responses ──
pushed_responses: list[dict] = []

# ── Sample email bodies (home loan queries) ──
SAMPLE_EMAILS = [
    "Dear Team, I need my loan account statement for the current financial year. "
    "Please send it at the earliest. Thanks.",

    "Hello, could you please provide me the IT certificate for FY 2024-25? "
    "I need it for tax filing purposes. Regards.",

    "Hi, I would like to know the principal outstanding on my home loan as of today. "
    "Please share the details. Thank you.",

    "Dear Support, I require both the loan statement and the IT certificate for FY 2024-25. "
    "Kindly arrange both documents at the earliest.",

    "Hello, please let me know my outstanding principal balance and also send the "
    "repayment schedule for the remaining tenure. Thank you.",

    "Hi Team, I want to close my loan early. Can you share the foreclosure amount "
    "and the process to be followed? Regards.",

    "Dear Sir/Madam, I need the interest certificate for last financial year for my "
    "income tax return. Please share on my registered email. Thanks.",

    "Hello, I need my loan statement, IT certificate, and current outstanding principal. "
    "Please send all three documents. Thank you.",
]


def _generate_record() -> dict:
    """Generate a single mock HL query record in Salesforce response format."""
    file_number = f"{random.randint(100000000, 999999999)}"
    mobile = f"9{random.randint(100000000, 999999999)}"
    iteration_value = random.choice([None, 0, 1, 2])
    return {
        "attributes": {},
        "Id": uuid.uuid4().hex[:16].upper(),
        "CaseNumber": str(random.randint(400000, 499999)),
        "Account": {
            "PersonMobilePhone": mobile,
        },
        "HDFC_DASH_File_Number__r": {
            "Name": file_number,
        },
        "Description": random.choice(SAMPLE_EMAILS),
        "No_of_Interaction__c": iteration_value,  # maps to no_of_interactions internally
    }


@app.post("/service/oauth2/token")
async def get_oauth_token(request: Request):
    """Mock OAuth2 token endpoint — accepts x-www-form-urlencoded and returns a Bearer token."""
    form = await request.form()
    # Basic validation of required fields
    required = {"grant_type", "client_id", "client_secret", "username", "password"}
    missing = required - set(form.keys())
    if missing:
        return JSONResponse(
            status_code=400,
            content={"error": "invalid_request", "error_description": f"Missing fields: {missing}"},
        )
    return {
        "access_token": "mock-access-token-" + uuid.uuid4().hex,
        "instance_url": "http://localhost:9000",
        "id": "http://localhost:9000/id/mock",
        "token_type": "Bearer",
        "issued_at": str(int(datetime.utcnow().timestamp())),
        "signature": "mock-signature",
    }


@app.get("/hl/queries")
async def get_hl_queries(
    limit: int = Query(default=10, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    """
    Mock bulk HL query endpoint.
    Returns `limit` random records per call in Salesforce API format.
    """
    total_available = 25  # pretend there are 25 total records
    remaining = max(0, total_available - offset)
    count = min(6, remaining)

    records = [_generate_record() for _ in range(count)]
    done = (offset + count) >= total_available

    return {
        "totalSize": total_available,
        "done": done,
        "records": records,
    }


@app.patch("/hl/responses")
async def push_hl_response(payload: dict):
    """
    Mock bulk response push endpoint.
    Accepts {"records": [...]} envelope with any mix of AGENT_COMPLETED and FAILED records.
    """
    received_at = datetime.utcnow().isoformat()
    records = payload.get("records", [])
    for record in records:
        record["received_at"] = received_at
        pushed_responses.append(record)
    return {
        "status": "accepted",
        "count": len(records),
        "message": f"{len(records)} record(s) received.",
    }


@app.get("/hl/responses/received")
async def list_pushed_responses():
    """View all responses pushed so far (for debugging)."""
    return {"count": len(pushed_responses), "responses": pushed_responses}


if __name__ == "__main__":
    print("Starting Mock External API on http://localhost:9000")
    print("  GET  http://localhost:9000/hl/queries?limit=10&offset=0")
    print("  PATCH http://localhost:9000/hl/responses")
    print("  GET  http://localhost:9000/hl/responses/received")
    print("  Docs http://localhost:9000/docs")
    uvicorn.run(app, host="0.0.0.0", port=9000)

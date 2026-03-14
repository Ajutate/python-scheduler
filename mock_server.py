"""
Mock external API server for local development and testing.
Simulates the HL bulk query API and the response push API.

Run:  uv run python mock_server.py
Runs on http://localhost:9000
"""

import random
import uuid
from datetime import datetime

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
import uvicorn

app = FastAPI(title="Mock HL External API", version="1.0.0")

# ── In-memory store for pushed responses ──
pushed_responses: list[dict] = []

# ── Sample email bodies ──
SAMPLE_EMAILS = [
    "Dear Support, I was charged $150.00 twice on my last invoice dated 03/15/2026. "
    "My reference number is HL-78432. Please review and correct. Thanks, John.",

    "Hello, I am extremely unhappy with the service I received. The technician never "
    "showed up for the appointment on 02/28/2026. This is the worst experience. "
    "Please escalate. Ref: SVC-90123.",

    "Hi, I would like to activate the premium plan on my account. Please set this up "
    "as soon as possible. My preferred contact is 555-123-4567. Thank you.",

    "Can you please provide me with the current balance and status of my account? "
    "I noticed some discrepancies. Reference: ACC-44210.",

    "Hello team, I want to cancel my subscription effective immediately. "
    "Please confirm via email at user@example.com. Invoice amount was $29.99.",

    "Dear billing department, I need a detailed statement for the charges between "
    "01/01/2026 and 03/01/2026. The total amount due seems incorrect at $540.00. "
    "Ref: BIL-33892. Please respond to 555-987-6543.",

    "Hi, I would like to request a service upgrade. Please activate the enterprise "
    "tier and provide setup instructions. Contact: enterprise@company.com",

    "I have been trying to reach support for 3 days. This is absolutely terrible. "
    "No one responds to my calls at 555-000-1111. Fix this immediately. Ref: CMP-12345.",
]


def _generate_record() -> dict:
    """Generate a single mock HL query record."""
    return {
        "id": str(uuid.uuid4()),
        "account_number": f"ACC{random.randint(100000, 999999)}",
        "mobile_number": f"555-{random.randint(100, 999)}-{random.randint(1000, 9999)}" if random.random() > 0.3 else None,
        "case_number": f"CASE-{random.randint(10000, 99999)}",
        "email_body": random.choice(SAMPLE_EMAILS),
    }


@app.get("/hl/queries")
async def get_hl_queries(
    limit: int = Query(default=10, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    """
    Mock bulk HL query endpoint.
    Returns `limit` random records per call. Simulates pagination.
    """
    total_available = 25  # pretend there are 25 total records
    remaining = max(0, total_available - offset)
    count = min(limit, remaining)

    records = [_generate_record() for _ in range(count)]
    has_more = (offset + count) < total_available

    return {
        "records": records,
        "total": total_available,
        "has_more": has_more,
    }


@app.post("/hl/responses")
async def push_hl_response(payload: dict):
    """
    Mock response push endpoint.
    Accepts the agent-processed response and stores it in memory.
    """
    payload["received_at"] = datetime.utcnow().isoformat()
    pushed_responses.append(payload)
    return {
        "status": "accepted",
        "id": str(uuid.uuid4()),
        "message": f"Response for case {payload.get('case_number', 'unknown')} received.",
    }


@app.get("/hl/responses/received")
async def list_pushed_responses():
    """View all responses pushed so far (for debugging)."""
    return {"count": len(pushed_responses), "responses": pushed_responses}


if __name__ == "__main__":
    print("Starting Mock External API on http://localhost:9000")
    print("  GET  http://localhost:9000/hl/queries?limit=10&offset=0")
    print("  POST http://localhost:9000/hl/responses")
    print("  GET  http://localhost:9000/hl/responses/received")
    print("  Docs http://localhost:9000/docs")
    uvicorn.run(app, host="0.0.0.0", port=9000)

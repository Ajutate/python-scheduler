"""
HTTP clients for external APIs:
- Fetching HL queries in bulk
- Pushing agent responses back
"""

import logging
from typing import Optional

import httpx

from app.config import get_settings
from app.schemas import ExternalBulkResponse, ExternalHLRecord, ResponsePushPayload

logger = logging.getLogger(__name__)
settings = get_settings()


class HLQueryAPIClient:
    """Client for the external HL bulk query API."""

    def __init__(self) -> None:
        self.base_url = settings.hl_query_api_url
        self.api_key = settings.hl_query_api_key

    async def fetch_bulk_queries(self, limit: int = 100, offset: int = 0) -> ExternalBulkResponse:
        """Fetch HL queries in bulk from the external API with limit/offset pagination."""
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.get(
                self.base_url,
                params={"limit": limit, "offset": offset},
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
            )
            response.raise_for_status()
            data = response.json()

            records = [
                ExternalHLRecord(
                    id=rec["id"],
                    account_number=rec["account_number"],
                    mobile_number=rec.get("mobile_number"),
                    case_number=rec["case_number"],
                    email_body=rec["email_body"],
                    raw_data=rec,
                )
                for rec in data.get("records", [])
            ]

            return ExternalBulkResponse(
                records=records,
                total=data.get("total", len(records)),
                has_more=data.get("has_more", False),
            )


class HLResponseAPIClient:
    """Client for pushing agent responses back to the external API."""

    def __init__(self) -> None:
        self.base_url = settings.hl_response_api_url
        self.api_key = settings.hl_response_api_key

    async def push_response(self, payload: ResponsePushPayload) -> dict:
        """Push a single processed response to the external API."""
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                self.base_url,
                json=payload.model_dump(),
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
            )
            response.raise_for_status()
            return response.json()

    async def push_responses_bulk(self, payloads: list[ResponsePushPayload]) -> list[dict]:
        """Push multiple processed responses to the external API."""
        results = []
        async with httpx.AsyncClient(timeout=60.0) as client:
            for payload in payloads:
                response = await client.post(
                    self.base_url,
                    json=payload.model_dump(),
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                )
                response.raise_for_status()
                results.append(response.json())
        return results

"""
HTTP clients for external APIs:
- OAuth2 token fetch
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


def _http_client(timeout: float = 30.0) -> httpx.Client:
    """Create an httpx.Client with the configured proxies (if any) and timeout."""
    mounts = {}
    if settings.http_proxy:
        mounts["http://"] = httpx.HTTPTransport(proxy=settings.http_proxy, verify=False)
    if settings.https_proxy:
        mounts["https://"] = httpx.HTTPTransport(proxy=settings.https_proxy, verify=False)
    return httpx.Client(
        timeout=timeout,
        mounts=mounts or None,
        http2=True,
        verify=False,
    )


class AuthAPIClient:
    """
    Fetches and caches an OAuth2 Bearer token from /service/oauth2/token.
    Token is cached in-process and re-fetched only when explicitly invalidated.
    """

    def __init__(self) -> None:
        self._token: Optional[str] = None

    def get_access_token(self) -> str:
        """Return cached token, or fetch a fresh one if not yet obtained."""
        if self._token:
            return self._token
        self._token = self._fetch_token()
        return self._token

    def invalidate(self) -> None:
        """Force next call to get_access_token() to fetch a fresh token."""
        self._token = None

    def _fetch_token(self) -> str:
        with _http_client(timeout=30.0) as client:
            response = client.post(
                settings.sf_auth_token_url,
                data={
                    "grant_type": settings.sf_auth_grant_type,
                    "client_id": settings.sf_auth_client_id,
                    "client_secret": settings.sf_auth_client_secret,
                    "username": settings.sf_auth_username,
                    "password": settings.sf_auth_password,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                logger.error(
                    f"Auth token fetch failed — status={exc.response.status_code}, "
                    f"url={exc.request.url}, body={exc.response.text[:500]}"
                )
                raise
            token = response.json().get("access_token")
            if not token:
                raise ValueError("Auth API response did not contain access_token")
            logger.info("OAuth2 access token fetched successfully")
            return token


_auth_client = AuthAPIClient()


class SFPullAPIClient:
    """Client for the external HL bulk query API."""

    def __init__(self) -> None:
        self.base_url = settings.sf_pull_api_url

    def fetch_bulk_queries(self, limit: int | None = None) -> ExternalBulkResponse:
        """Fetch HL queries from the external API up to the configured batch size."""
        if limit is None:
            limit = settings.sf_hl_fetch_limit
        base_soql = (
            settings.sf_query_soql_flag1
            if settings.sf_query_flag == 1
            else settings.sf_query_soql_flag_other
        )
        q = f"{base_soql} LIMIT {limit}"
        logger.debug(f"Pull API SOQL query (flag={settings.sf_query_flag}): {q}")

        token = _auth_client.get_access_token()
        with _http_client(timeout=60.0) as client:
            response = client.get(
                self.base_url,
                params={"q": q},
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
            )
            if response.status_code == 401:
                logger.warning("Pull API returned 401 — refreshing OAuth token and retrying")
                _auth_client.invalidate()
                token = _auth_client.get_access_token()
                response = client.get(
                    self.base_url,
                    params={"q": q},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json",
                    },
                )
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                logger.error(
                    f"Pull API request failed — status={exc.response.status_code}, "
                    f"url={exc.request.url}, body={exc.response.text[:500]}"
                )
                raise
            data = response.json()

            records = [
                ExternalHLRecord(
                    id=rec["Id"],
                    account_number=((rec.get("HDFC_DASH_File_Number__r") or {}).get("Name", "")),
                    mobile_number=((rec.get("Account") or {}).get("PersonMobilePhone")),
                    case_number=rec["CaseNumber"],
                    email_body=rec.get("Description", ""),
                    no_of_interactions=rec.get("No_of_Interaction__c"),
                    raw_data=rec,
                )
                for rec in data.get("records", [])
            ]

            return ExternalBulkResponse(
                records=records,
                total=data.get("totalSize", len(records)),
                has_more=not data.get("done", True),
            )


class SFPushAPIClient:
    """Client for pushing agent responses back to the external API."""

    def __init__(self) -> None:
        self.base_url = settings.sf_push_api_url

    def push_responses_bulk(self, payloads: list[ResponsePushPayload]) -> dict:
        """Push all processed responses (success and failed) in a single bulk PATCH."""
        token = _auth_client.get_access_token()
        with _http_client(timeout=60.0) as client:
            response = client.patch(
                self.base_url,
                json={"allOrNone": False, "records": [p.model_dump() for p in payloads]},
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
            )
            if response.status_code == 401:
                logger.warning("Push API returned 401 — refreshing OAuth token and retrying")
                _auth_client.invalidate()
                token = _auth_client.get_access_token()
                response = client.patch(
                    self.base_url,
                    json={"allOrNone": False, "records": [p.model_dump() for p in payloads]},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json",
                    },
                )
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                logger.error(
                    f"Push API request failed — status={exc.response.status_code}, "
                    f"url={exc.request.url}, body={exc.response.text[:500]}"
                )
                raise
            return response.json()

import os
import time
from typing import Any
import httpx


class MoMoError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 0):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.http_status = http_status


class MoMoClient:
    """Read-only MoMo API client. Never performs debits, transfers, or refunds."""

    def __init__(self) -> None:
        self.base_url = os.getenv(
            "MOMO_BASE_URL", "https://sandbox.momodeveloper.mtn.com"
        ).rstrip("/")
        self.api_user = os.getenv("MOMO_API_USER")
        self.api_key = os.getenv("MOMO_API_KEY")
        self.collection_key = os.getenv("MOMO_COLLECTION_KEY")
        self.disbursement_key = os.getenv("MOMO_DISBURSEMENT_KEY")
        self.target_env = os.getenv("MOMO_TARGET_ENVIRONMENT", "sandbox")
        self._token: str | None = None
        self._token_exp: float = 0.0
        self._http = httpx.AsyncClient(timeout=20)

    @property
    def live_api_configured(self) -> bool:
        return all((
            self.api_user,
            self.api_key,
            self.collection_key,
            self.disbursement_key,
        ))

    async def _get_token(self) -> str:
        if self._token and time.time() < self._token_exp - 60:
            return self._token
        if not self.api_user or not self.api_key or not self.collection_key:
            raise MoMoError(
                "MOMO_NOT_CONFIGURED",
                "Live MoMo API access requires MOMO_API_USER, MOMO_API_KEY, "
                "and MOMO_COLLECTION_KEY.",
            )
        r = await self._http.post(
            f"{self.base_url}/collection/token/",
            auth=(self.api_user, self.api_key),
            headers={
                "Ocp-Apim-Subscription-Key": self.collection_key,
                "X-Target-Environment": self.target_env,
            },
        )
        if r.status_code != 200:
            raise MoMoError("TOKEN_ERROR", r.text[:300], r.status_code)
        data = r.json()
        self._token = data["access_token"]
        self._token_exp = time.time() + int(data.get("expires_in", 3600))
        return self._token

    async def _get(self, path: str, key: str | None) -> dict[str, Any]:
        if not key:
            raise MoMoError(
                "MOMO_NOT_CONFIGURED",
                "The subscription key for this MoMo API is not configured.",
            )
        token = await self._get_token()
        r = await self._http.get(
            f"{self.base_url}{path}",
            headers={
                "Authorization": f"Bearer {token}",
                "Ocp-Apim-Subscription-Key": key,
                "X-Target-Environment": self.target_env,
            },
        )
        if r.status_code == 404:
            raise MoMoError("TRANSACTION_NOT_FOUND", "Resource not found", 404)
        if r.status_code != 200:
            raise MoMoError(f"HTTP_{r.status_code}", r.text[:300], r.status_code)
        return r.json()

    async def request_to_pay_status(self, reference_id: str) -> dict:
        return await self._get(
            f"/collection/v1_0/requesttopay/{reference_id}", self.collection_key
        )

    async def transfer_status(self, reference_id: str) -> dict:
        return await self._get(
            f"/disbursement/v1_0/transfer/{reference_id}", self.disbursement_key
        )

    async def refund_status(self, reference_id: str) -> dict:
        return await self._get(
            f"/disbursement/v1_0/refund/{reference_id}", self.disbursement_key
        )

    async def account_active(self, msisdn: str) -> dict:
        return await self._get(
            f"/disbursement/v1_0/accountholder/msisdn/{msisdn}/active",
            self.disbursement_key,
        )

    async def basic_userinfo(self, msisdn: str) -> dict:
        return await self._get(
            f"/collection/v1_0/accountholder/MSISDN/{msisdn}/basicuserinfo",
            self.collection_key,
        )

    async def balance(self, wallet: str) -> dict:
        if wallet == "disbursement":
            return await self._get(
                "/disbursement/v1_0/account/balance", self.disbursement_key
            )
        return await self._get(
            "/collection/v1_0/account/balance", self.collection_key
        )

"""Coordinator for SLENERGY_API device status and token validity."""

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    OAuth2TokenRequestConnectionError,
    OAuth2TokenRequestError,
    OAuth2TokenRequestReauthError,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .config_flow import SlenergyApiImplementation, SlenergyApiTokenEndpointError
from .const import (
    API_BASE_URL,
    API_TIMEOUT,
    CONF_API_SCAN_INTERVAL,
    CONF_DEVICE_ID,
    CONF_SITE_ID,
    DEFAULT_API_SCAN_INTERVAL,
    DOMAIN,
    REFRESH_TOKEN_EXPIRY_LEEWAY,
    TOKEN_REFRESH_MAX_FAILURES,
    TOKEN_REFRESH_EXPIRY_LEEWAY,
    TOKEN_REFRESH_RETRY_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)
class SlenergyApiCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch device status and keep OAuth tokens current."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        implementation: SlenergyApiImplementation,
    ) -> None:
        """Initialize the coordinator."""
        self.entry = entry
        self.implementation = implementation
        site_id = entry.data.get(CONF_SITE_ID)
        device_id = entry.data.get(CONF_DEVICE_ID)
        if (
            isinstance(site_id, str)
            and site_id.isascii()
            and site_id.isdigit()
            and isinstance(device_id, str)
            and device_id.isascii()
            and device_id.isdigit()
        ):
            self._api_url: str | None = (
                f"{API_BASE_URL}/{site_id}/devices/status/{device_id}"
            )
        else:
            self._api_url = None
            _LOGGER.warning(
                "SLENERGY_API site/device IDs are missing or invalid; "
                "use the integration's Reconfigure option to enter them"
            )
        self._http = async_get_clientsession(hass)
        self._refresh_token_rejected = False
        self._refresh_failures = 0
        self._refresh_retry_after = 0.0
        self._reauth_started = False
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(
                minutes=entry.options.get(
                    CONF_API_SCAN_INTERVAL,
                    entry.data.get(
                        CONF_API_SCAN_INTERVAL,
                        DEFAULT_API_SCAN_INTERVAL,
                    ),
                )
            ),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Validate tokens, refresh on schedule, and fetch device status."""
        token = self.entry.data.get("token")
        if not isinstance(token, dict):
            self._start_reauth_once()
            return self._invalid_token_data("missing_token")

        now = time.time()
        access_token = token.get("access_token")
        refresh_token = token.get("refresh_token")
        refresh_expires_at = self._refresh_token_expiry(token)
        refresh_token_expired = (
            refresh_expires_at is not None and refresh_expires_at <= now
        )
        refresh_token_valid = (
            isinstance(refresh_token, str)
            and bool(refresh_token)
            and not refresh_token_expired
            and not self._refresh_token_rejected
        )
        if not refresh_token_valid:
            self._start_reauth_once()
            return self._invalid_token_data("refresh_token_missing_or_expired")
        if (
            refresh_expires_at is not None
            and refresh_expires_at <= now + REFRESH_TOKEN_EXPIRY_LEEWAY
        ):
            self._start_reauth_once()
        if (
            refresh_expires_at is not None
            and not isinstance(token.get("refresh_expires_at"), (int, float))
        ):
            token = {**token, "refresh_expires_at": refresh_expires_at}

        access_expires_at = token.get("expires_at")
        access_token_valid = (
            isinstance(access_token, str)
            and bool(access_token)
            and isinstance(access_expires_at, (int, float))
            and access_expires_at > now
        )
        should_refresh = (
            not access_token_valid
            or access_expires_at <= now + TOKEN_REFRESH_EXPIRY_LEEWAY
        )
        if should_refresh and now >= self._refresh_retry_after:
            try:
                token = await self.implementation.async_refresh_token(token)
            except OAuth2TokenRequestReauthError as err:
                self._refresh_token_rejected = True
                _LOGGER.error(
                    "SLENERGY_API rejected the refresh token; press the authorize "
                    "button to link the account again (http_status=%s)",
                    getattr(err, "status", None),
                )
                self._start_reauth_once()
                return self._invalid_token_data("refresh_token_rejected")
            except SlenergyApiTokenEndpointError as err:
                self._handle_refresh_failure(
                    now,
                    err,
                    access_token_valid=access_token_valid,
                )
                if not access_token_valid:
                    return self._invalid_token_data(
                        "token_refresh_failed",
                        refresh_token_valid=True,
                    )
            except (OAuth2TokenRequestError, OAuth2TokenRequestConnectionError) as err:
                self._handle_refresh_failure(
                    now,
                    err,
                    access_token_valid=access_token_valid,
                )
                if not access_token_valid:
                    return self._invalid_token_data(
                        "token_refresh_failed",
                        refresh_token_valid=True,
                    )
            except TimeoutError as err:
                self._handle_refresh_failure(
                    now,
                    err,
                    access_token_valid=access_token_valid,
                )
                if not access_token_valid:
                    return self._invalid_token_data(
                        "token_refresh_timeout",
                        refresh_token_valid=True,
                    )
            else:
                token["last_refresh_at"] = now
                self.hass.config_entries.async_update_entry(
                    self.entry,
                    data={**self.entry.data, "token": token},
                )
                self._refresh_token_rejected = False
                self._refresh_failures = 0
                self._refresh_retry_after = 0.0
                access_token = token.get("access_token")
                access_expires_at = token.get("expires_at")
                refreshed_refresh_expires_at = self._refresh_token_expiry(token)
                if (
                    refreshed_refresh_expires_at is not None
                    and refreshed_refresh_expires_at
                    > time.time() + REFRESH_TOKEN_EXPIRY_LEEWAY
                ):
                    self._reauth_started = False
                refresh_token_valid = (
                    isinstance(token.get("refresh_token"), str)
                    and bool(token["refresh_token"])
                    and (
                        refreshed_refresh_expires_at is None
                        or refreshed_refresh_expires_at > time.time()
                    )
                )
                access_token_valid = (
                    isinstance(access_token, str)
                    and bool(access_token)
                    and isinstance(access_expires_at, (int, float))
                    and access_expires_at > time.time()
                )

        if not refresh_token_valid or not access_token_valid:
            return self._invalid_token_data("token_missing_or_expired")

        return await self._async_fetch_status(token)

    def _handle_refresh_failure(
        self,
        now: float,
        err: Exception,
        *,
        access_token_valid: bool,
    ) -> None:
        """Retry automatic refreshes before requesting manual authorization."""
        self._refresh_failures += 1
        self._refresh_retry_after = now + TOKEN_REFRESH_RETRY_INTERVAL
        _LOGGER.error(
            "SLENERGY_API token refresh failed "
            "(attempt=%s/%s, error_type=%s, http_status=%s)",
            self._refresh_failures,
            TOKEN_REFRESH_MAX_FAILURES,
            type(err).__name__,
            getattr(err, "status", None),
        )
        if (
            not access_token_valid
            and self._refresh_failures >= TOKEN_REFRESH_MAX_FAILURES
        ):
            self._start_reauth_once()

    def _start_reauth_once(self) -> None:
        """Request manual authorization only when automatic refresh cannot recover."""
        if self._reauth_started:
            return
        self._reauth_started = True
        self.entry.async_start_reauth(self.hass)

    async def _async_fetch_status(self, token: dict[str, Any]) -> dict[str, Any]:
        """Fetch the inverter status using the current access token."""
        api_url = self._api_url
        if api_url is None:
            return self._valid_token_data(
                response=None,
                api_http_status=None,
                api_error="missing_site_or_device_id",
            )

        access_token = token["access_token"]
        try:
            async with asyncio.timeout(API_TIMEOUT):
                async with self._http.get(
                    api_url,
                    headers={
                        "Accept": "application/json",
                        "Access-Token": access_token,
                    },
                ) as response:
                    http_status = response.status
                    try:
                        payload = await response.json(content_type=None)
                    except (ClientError, ValueError) as err:
                        _LOGGER.error(
                            "SLENERGY_API status endpoint returned invalid JSON "
                            "(http_status=%s, error_type=%s)",
                            http_status,
                            type(err).__name__,
                        )
                        return self._valid_token_data(
                            response=None,
                            api_http_status=http_status,
                            api_error="invalid_json",
                        )
                    if http_status >= 400:
                        _LOGGER.error(
                            "SLENERGY_API status request failed (http_status=%s)",
                            http_status,
                        )
                    return self._valid_token_data(
                        response=payload if isinstance(payload, dict) else None,
                        api_http_status=http_status,
                        api_error=(
                            None
                            if http_status < 400 and isinstance(payload, dict)
                            else "invalid_response"
                        ),
                    )
        except (ClientError, TimeoutError) as err:
            _LOGGER.error(
                "SLENERGY_API status request failed (error_type=%s)",
                type(err).__name__,
            )
            return self._valid_token_data(
                response=None,
                api_http_status=None,
                api_error=type(err).__name__,
            )

    def _refresh_token_expiry(self, token: dict[str, Any]) -> float | None:
        """Get the refresh token expiry, deriving it for existing entries."""
        expires_at = token.get("refresh_expires_at")
        if isinstance(expires_at, (int, float)) and not isinstance(expires_at, bool):
            return float(expires_at)

        refresh_expires_in = token.get("refresh_expires_in")
        access_expires_at = token.get("expires_at")
        access_expires_in = token.get("expires_in")
        if (
            isinstance(refresh_expires_in, (int, float))
            and not isinstance(refresh_expires_in, bool)
            and isinstance(access_expires_at, (int, float))
            and not isinstance(access_expires_at, bool)
            and isinstance(access_expires_in, (int, float))
            and not isinstance(access_expires_in, bool)
        ):
            return access_expires_at - access_expires_in + refresh_expires_in
        return None

    @staticmethod
    def _invalid_token_data(
        error: str, *, refresh_token_valid: bool = False
    ) -> dict[str, Any]:
        """Return coordinator data for missing, expired, or rejected tokens."""
        return {
            "tokens_valid": False,
            "access_token_valid": False,
            "refresh_token_valid": refresh_token_valid,
            "response": None,
            "api_http_status": None,
            "api_error": error,
        }

    def _valid_token_data(
        self,
        *,
        response: dict[str, Any] | None,
        api_http_status: int | None,
        api_error: str | None,
    ) -> dict[str, Any]:
        """Return coordinator data for a valid token pair and API response."""
        return {
            "tokens_valid": True,
            "access_token_valid": True,
            "refresh_token_valid": True,
            "response": response,
            "api_http_status": api_http_status,
            "api_error": api_error,
        }

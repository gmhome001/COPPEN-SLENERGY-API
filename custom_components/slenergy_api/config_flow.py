"""OAuth2 config flow for SLENERGY_API."""

import asyncio
import logging
import time
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from aiohttp import ClientError, ClientResponseError
import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import (
    OAuth2TokenRequestConnectionError,
    OAuth2TokenRequestError,
)
from homeassistant.helpers import config_entry_oauth2_flow, selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.oauth2 import raise_mapped_token_error

from .const import (
    API_BASE_URL,
    API_TIMEOUT,
    AUTHORIZE_URL,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_API_SCAN_INTERVAL,
    CONF_DEVICE_ID,
    CONF_REDIRECT_URI,
    CONF_SITE_ID,
    DATA_OAUTH_DIAGNOSTICS,
    DEVICE_PAGE_SIZE,
    DEFAULT_API_SCAN_INTERVAL,
    DOMAIN,
    EVENT_OAUTH_DIAGNOSTICS_UPDATED,
    MAX_API_SCAN_INTERVAL,
    MIN_API_SCAN_INTERVAL,
    REFRESH_URL,
    SCOPE,
    SITE_PAGE_SIZE,
    TOKEN_URL,
)

_LOGGER = logging.getLogger(__name__)
_MAX_DIAGNOSTIC_RESPONSES = 5
_SAFE_RESPONSE_FIELDS = {
    "code",
    "msg",
    "message",
    "tokentype",
    "expiresin",
    "refreshexpiresin",
    "scope",
}
_SENSITIVE_RESPONSE_FIELDS = (
    "token",
    "secret",
    "password",
    "authorization",
    "authcode",
    "clientid",
    "email",
    "phone",
    "username",
    "nickname",
    "avatar",
)


class SlenergyApiTokenEndpointError(OAuth2TokenRequestConnectionError):
    """Raised when SLENERGY_API returns an unsuccessful token API code."""


class DeviceDiscoveryError(Exception):
    """Raised when site or device IDs cannot be discovered."""


USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CLIENT_ID): str,
        vol.Required(CONF_CLIENT_SECRET): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
        vol.Required(CONF_REDIRECT_URI): str,
        vol.Required(
            CONF_API_SCAN_INTERVAL,
            default=DEFAULT_API_SCAN_INTERVAL,
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=MIN_API_SCAN_INTERVAL,
                max=MAX_API_SCAN_INTERVAL,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
                unit_of_measurement="min",
            )
        ),
    }
)
REAUTH_REDIRECT_URI_SCHEMA = vol.Schema(
    {vol.Required(CONF_REDIRECT_URI): str}
)


class SlenergyApiImplementation(config_entry_oauth2_flow.LocalOAuth2Implementation):
    """OAuth2 implementation using Home Assistant's native callback."""

    def __init__(
        self,
        hass: HomeAssistant,
        domain: str,
        client_id: str,
        client_secret: str,
        authorize_url: str,
        token_url: str,
        redirect_uri: str,
    ) -> None:
        """Initialize OAuth with the configured callback URI."""
        super().__init__(
            hass,
            domain,
            client_id,
            client_secret,
            authorize_url,
            token_url,
        )
        self._redirect_uri = redirect_uri

    @property
    def redirect_uri(self) -> str:
        """Return the callback URI configured for this installation."""
        return self._redirect_uri

    @property
    def extra_authorize_data(self) -> dict[str, str]:
        """Add the requested OAuth scope."""
        return {"scope": SCOPE}

    async def _async_request_token(
        self,
        request_data: dict[str, Any],
        *,
        require_refresh_token: bool = True,
        endpoint: str | None = None,
    ) -> dict[str, Any]:
        """Request and validate a token using SLENERGY_API's GET endpoint."""
        session = async_get_clientsession(self.hass)
        grant_type = request_data.get("grant_type", "unknown")
        request_url = endpoint or self.token_url
        params = {
            **request_data,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }

        try:
            async with session.get(request_url, params=params) as response:
                status = response.status
                try:
                    payload = await response.json(content_type=None)
                except (ClientError, ValueError) as err:
                    self._record_diagnostic(
                        grant_type=grant_type,
                        http_status=status,
                        content_type=response.headers.get("Content-Type"),
                        body_length=response.content_length,
                        error_type=type(err).__name__,
                        endpoint=request_url,
                    )
                    if status >= 400:
                        _LOGGER.error(
                            "SLENERGY_API token endpoint returned an unreadable "
                            "HTTP error response (http_status=%s)",
                            status,
                        )
                        try:
                            response.raise_for_status()
                        except ClientResponseError as response_err:
                            raise_mapped_token_error(response_err, DOMAIN)
                    _LOGGER.error(
                        "SLENERGY_API token endpoint returned invalid JSON "
                        "(http_status=%s, content_type=%s)",
                        status,
                        response.headers.get("Content-Type"),
                    )
                    raise OAuth2TokenRequestConnectionError(domain=DOMAIN) from err

                self._record_diagnostic(
                    grant_type=grant_type,
                    http_status=status,
                    content_type=response.headers.get("Content-Type"),
                    body_length=response.content_length,
                    response=payload,
                    record_response=True,
                    endpoint=request_url,
                )
                if status >= 400:
                    self._log_api_error(payload, status)
                    try:
                        response.raise_for_status()
                    except ClientResponseError as response_err:
                        raise_mapped_token_error(response_err, DOMAIN)

                if not isinstance(payload, dict):
                    _LOGGER.error(
                        "Invalid SLENERGY_API token response: expected an object "
                        "(http_status=%s, response_type=%s)",
                        status,
                        type(payload).__name__,
                    )
                    raise SlenergyApiTokenEndpointError(domain=DOMAIN)

                api_code = payload.get("code")
                if (
                    isinstance(api_code, bool)
                    or not isinstance(api_code, int)
                    or api_code != 200
                ):
                    self._log_api_error(payload, status)
                    raise SlenergyApiTokenEndpointError(domain=DOMAIN)

                access_token = payload.get("access_token")
                if not isinstance(access_token, str) or not access_token.strip():
                    _LOGGER.error(
                        "Invalid SLENERGY_API token response: access_token is "
                        "missing or empty (response_fields=%s)",
                        sorted(payload),
                    )
                    raise SlenergyApiTokenEndpointError(domain=DOMAIN)

                expires_in = payload.get("expires_in")
                if isinstance(expires_in, bool) or not isinstance(
                    expires_in, (int, str)
                ):
                    _LOGGER.error(
                        "Invalid SLENERGY_API token response: expires_in is "
                        "missing or invalid (response_fields=%s)",
                        sorted(payload),
                    )
                    raise SlenergyApiTokenEndpointError(domain=DOMAIN)
                try:
                    expires_in_seconds = int(expires_in)
                except ValueError:
                    _LOGGER.error(
                        "Invalid SLENERGY_API token response: expires_in is "
                        "not an integer (response_fields=%s)",
                        sorted(payload),
                    )
                    raise SlenergyApiTokenEndpointError(domain=DOMAIN) from None
                if expires_in_seconds <= 0:
                    _LOGGER.error(
                        "Invalid SLENERGY_API token response: expires_in must be "
                        "positive (response_fields=%s)",
                        sorted(payload),
                    )
                    raise SlenergyApiTokenEndpointError(domain=DOMAIN)

                refresh_token = payload.get("refresh_token")
                if require_refresh_token and (
                    not isinstance(refresh_token, str) or not refresh_token.strip()
                ):
                    _LOGGER.error(
                        "Invalid SLENERGY_API token response: refresh_token is "
                        "missing or empty (response_fields=%s)",
                        sorted(payload),
                    )
                    raise SlenergyApiTokenEndpointError(domain=DOMAIN)

                token_received_at = time.time()
                token: dict[str, Any] = {
                    "access_token": access_token,
                    "expires_in": expires_in_seconds,
                    "expires_at": token_received_at + expires_in_seconds,
                }
                if isinstance(refresh_token, str) and refresh_token.strip():
                    token["refresh_token"] = refresh_token
                refresh_expires_in = payload.get("refresh_expires_in")
                if refresh_expires_in is not None:
                    if isinstance(refresh_expires_in, bool) or not isinstance(
                        refresh_expires_in, (int, str)
                    ):
                        _LOGGER.error(
                            "Invalid SLENERGY_API token response: "
                            "refresh_expires_in is invalid"
                        )
                        raise SlenergyApiTokenEndpointError(domain=DOMAIN)
                    try:
                        refresh_expires_in_seconds = int(refresh_expires_in)
                    except ValueError:
                        _LOGGER.error(
                            "Invalid SLENERGY_API token response: "
                            "refresh_expires_in is not an integer"
                        )
                        raise SlenergyApiTokenEndpointError(domain=DOMAIN) from None
                    if refresh_expires_in_seconds <= 0:
                        _LOGGER.error(
                            "Invalid SLENERGY_API token response: "
                            "refresh_expires_in must be positive"
                        )
                        raise SlenergyApiTokenEndpointError(domain=DOMAIN)
                    token["refresh_expires_in"] = refresh_expires_in_seconds
                    token["refresh_expires_at"] = (
                        token_received_at + refresh_expires_in_seconds
                    )
                for field in ("token_type", "scope"):
                    if field in payload:
                        token[field] = payload[field]
                _LOGGER.debug(
                    "Validated SLENERGY_API token response "
                    "(api_code=%s, response_fields=%s)",
                    api_code,
                    sorted(payload),
                )
                return token
        except (OAuth2TokenRequestError, OAuth2TokenRequestConnectionError):
            raise
        except ClientError as err:
            self._record_diagnostic(
                grant_type=grant_type,
                http_status=None,
                content_type=None,
                error_type=type(err).__name__,
                endpoint=request_url,
            )
            raise_mapped_token_error(err, DOMAIN)
        except TimeoutError:
            self._record_diagnostic(
                grant_type=grant_type,
                http_status=None,
                content_type=None,
                error_type="TimeoutError",
                endpoint=request_url,
            )
            raise

    def _record_diagnostic(
        self,
        *,
        grant_type: str,
        http_status: int | None,
        content_type: str | None,
        response: Any = None,
        record_response: bool = False,
        body_length: int | None = None,
        error_type: str | None = None,
        method: str = "GET",
        endpoint: str | None = None,
    ) -> None:
        """Store a bounded, redacted token exchange record for the sensor."""
        record: dict[str, Any] = {
            "timestamp": time.time(),
            "method": method,
            "endpoint": endpoint or self.token_url,
            "grant_type": grant_type,
            "http_status": http_status,
            "content_type": content_type,
            "body_length": body_length,
        }
        if error_type is not None:
            record["error_type"] = error_type
        if record_response:
            record["response"] = _redact_response(response)

        domain_data = self.hass.data.setdefault(DOMAIN, {})
        diagnostics = domain_data.setdefault(DATA_OAUTH_DIAGNOSTICS, {})
        records = diagnostics.setdefault(self.client_id, [])
        records.append(record)
        del records[:-_MAX_DIAGNOSTIC_RESPONSES]
        self.hass.bus.async_fire(
            EVENT_OAUTH_DIAGNOSTICS_UPDATED, {"client_id": self.client_id}
        )

    @staticmethod
    def _log_api_error(payload: Any, http_status: int) -> None:
        """Log bounded API error details without logging token or profile values."""
        if isinstance(payload, dict):
            api_code = payload.get("code")
            message = payload.get("msg")
            if not isinstance(message, str):
                message = "not provided"
        else:
            api_code = "unavailable"
            message = "response was not a JSON object"
        _LOGGER.error(
            "SLENERGY_API token endpoint rejected the request "
            "(http_status=%s, api_code=%s, api_message=%s)",
            http_status,
            api_code,
            message[:300],
        )

    async def async_resolve_external_data(self, external_data: Any) -> dict:
        """Validate the callback data and the token endpoint response."""
        if not isinstance(external_data, Mapping):
            self._record_diagnostic(
                grant_type="callback",
                http_status=None,
                content_type=None,
                error_type="callback_data_not_object",
                method="CALLBACK",
                endpoint=self.redirect_uri,
            )
            _LOGGER.error("OAuth callback data is not an object")
            raise OAuth2TokenRequestConnectionError(domain=DOMAIN)

        code = external_data.get("code")
        state = external_data.get("state")
        if not isinstance(code, str) or not code.strip():
            self._record_diagnostic(
                grant_type="callback",
                http_status=None,
                content_type=None,
                response=external_data,
                record_response=True,
                error_type="missing_authorization_code",
                method="CALLBACK",
                endpoint=self.redirect_uri,
            )
            _LOGGER.error("OAuth callback has no usable authorization code")
            raise OAuth2TokenRequestConnectionError(domain=DOMAIN)
        if not isinstance(state, Mapping):
            self._record_diagnostic(
                grant_type="callback",
                http_status=None,
                content_type=None,
                response=external_data,
                record_response=True,
                error_type="invalid_callback_state",
                method="CALLBACK",
                endpoint=self.redirect_uri,
            )
            _LOGGER.error("OAuth callback state is missing or invalid")
            raise OAuth2TokenRequestConnectionError(domain=DOMAIN)
        if state.get("redirect_uri") != self.redirect_uri:
            self._record_diagnostic(
                grant_type="callback",
                http_status=None,
                content_type=None,
                response=external_data,
                record_response=True,
                error_type="redirect_uri_mismatch",
                method="CALLBACK",
                endpoint=self.redirect_uri,
            )
            _LOGGER.error("OAuth callback redirect URI does not match configuration")
            raise OAuth2TokenRequestConnectionError(domain=DOMAIN)

        self._record_diagnostic(
            grant_type="callback",
            http_status=None,
            content_type=None,
            response=external_data,
            record_response=True,
            method="CALLBACK",
            endpoint=self.redirect_uri,
        )
        _LOGGER.debug(
            "OAuth callback validated; exchanging authorization code "
            "(grant_type=authorization_code, method=GET)"
        )
        try:
            token = await self._async_request_token(
                {
                    "grant_type": "authorization_code",
                    "code": code,
                }
            )
        except (OAuth2TokenRequestError, OAuth2TokenRequestConnectionError) as err:
            _LOGGER.error(
                "SLENERGY_API authorization-code exchange failed "
                "(error_type=%s, http_status=%s); the code is omitted from logs. "
                "Check whether the code is valid, unused, and associated with "
                "the configured redirect URI and client credentials.",
                type(err).__name__,
                getattr(err, "status", None),
            )
            raise
        return token

    async def _async_refresh_token(self, token: dict) -> dict:
        """Refresh the access token using SLENERGY_API's GET endpoint."""
        refresh_token = token.get("refresh_token")
        if not isinstance(refresh_token, str) or not refresh_token.strip():
            _LOGGER.error("Cannot refresh SLENERGY_API token: refresh_token is missing")
            raise OAuth2TokenRequestConnectionError(domain=DOMAIN)

        refreshed_token = await self._async_request_token(
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            require_refresh_token=False,
            endpoint=REFRESH_URL,
        )
        refreshed_at = time.time()
        refreshed_token["last_refresh_at"] = refreshed_at
        refresh_expires_in = refreshed_token.get("refresh_expires_in")
        if isinstance(refresh_expires_in, (int, float)):
            refreshed_token["refresh_expires_at"] = (
                refreshed_at + refresh_expires_in
            )
        elif isinstance(token.get("refresh_expires_at"), (int, float)):
            refreshed_token["refresh_expires_at"] = token["refresh_expires_at"]
        return {**token, **refreshed_token}


def _redact_response(value: Any, key: str = "", depth: int = 0) -> Any:
    """Keep response structure while masking secrets and personal values."""
    normalized_key = key.casefold().replace("_", "").replace("-", "")
    if any(field in normalized_key for field in _SENSITIVE_RESPONSE_FIELDS):
        return {"type": type(value).__name__, "value": "<redacted>"}
    if normalized_key in _SAFE_RESPONSE_FIELDS:
        if normalized_key == "code" and (
            isinstance(value, bool) or not isinstance(value, int)
        ):
            return {"type": type(value).__name__, "value": "<redacted>"}
        if isinstance(value, str):
            return value[:300]
        if value is None or isinstance(value, (int, float, bool)):
            return value
        return {"type": type(value).__name__, "value": "<redacted>"}
    if depth >= 5:
        return {"type": type(value).__name__, "value": "<redacted>"}
    if isinstance(value, Mapping):
        items = list(value.items())
        result = {
            str(child_key): _redact_response(child_value, str(child_key), depth + 1)
            for child_key, child_value in items[:50]
        }
        if len(items) > 50:
            result["_truncated_fields"] = len(items) - 50
        return result
    if isinstance(value, list):
        result = [_redact_response(item, key, depth + 1) for item in value[:10]]
        if len(value) > 10:
            result.append({"_truncated_items": len(value) - 10})
        return result
    if value is None:
        return None
    return {"type": type(value).__name__, "value": "<redacted>"}


def _is_valid_redirect_uri(redirect_uri: str) -> bool:
    """Return whether the redirect URI is an absolute HTTP(S) URL."""
    if any(character.isspace() for character in redirect_uri):
        return False
    try:
        parsed_uri = urlsplit(redirect_uri)
        return (
            parsed_uri.scheme in {"http", "https"}
            and parsed_uri.hostname is not None
            and not parsed_uri.fragment
        )
    except ValueError:
        return False


def _is_valid_api_identifier(identifier: str) -> bool:
    """Return whether an API identifier is a non-empty numeric path segment."""
    return bool(identifier) and identifier.isascii() and identifier.isdigit()


class SlenergyApiConfigFlow(
    config_entry_oauth2_flow.AbstractOAuth2FlowHandler, domain=DOMAIN
):
    """Handle SLENERGY_API OAuth2 authorization."""

    DOMAIN = DOMAIN
    VERSION = 3
    _client_id: str
    _client_secret: str
    _redirect_uri: str
    _api_scan_interval: int

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Create the options flow for an existing entry."""
        return SlenergyApiOptionsFlow()

    @property
    def logger(self) -> logging.Logger:
        """Return the config flow logger."""
        return _LOGGER

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for and store the OAuth client credentials."""
        if user_input is None:
            return self.async_show_form(step_id="user", data_schema=USER_SCHEMA)

        client_id = user_input[CONF_CLIENT_ID].strip()
        client_secret = user_input[CONF_CLIENT_SECRET]
        redirect_uri = user_input[CONF_REDIRECT_URI].strip()
        scan_interval = int(user_input[CONF_API_SCAN_INTERVAL])
        if not client_id or not client_secret.strip():
            return self.async_show_form(
                step_id="user",
                data_schema=USER_SCHEMA,
                errors={"base": "invalid_credentials"},
            )
        if not _is_valid_redirect_uri(redirect_uri):
            return self.async_show_form(
                step_id="user",
                data_schema=USER_SCHEMA,
                errors={"base": "invalid_redirect_uri"},
            )
        await self.async_set_unique_id(client_id)
        self._abort_if_unique_id_configured()
        self._set_flow_implementation(
            client_id,
            client_secret,
            redirect_uri,
            api_scan_interval=scan_interval,
        )
        return await self.async_step_auth()

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Discover the site and device identifiers again."""
        entry = self._get_reconfigure_entry()
        schema = vol.Schema({})
        if user_input is None:
            return self.async_show_form(
                step_id="reconfigure",
                data_schema=schema,
            )

        token = entry.data.get("token")
        if not isinstance(token, dict):
            return self.async_show_form(
                step_id="reconfigure",
                data_schema=schema,
                errors={"base": "missing_token"},
            )
        try:
            site_id, device_id = await self._async_discover_device(token)
        except DeviceDiscoveryError:
            return self.async_show_form(
                step_id="reconfigure",
                data_schema=schema,
                errors={"base": "discovery_failed"},
            )

        return self.async_update_reload_and_abort(
            entry,
            data_updates={
                CONF_SITE_ID: site_id,
                CONF_DEVICE_ID: device_id,
            },
            reason="reconfigure_successful",
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Restart authorization using the saved credentials and callback."""
        entry = self._get_reauth_entry()
        client_id = entry.data.get(CONF_CLIENT_ID)
        client_secret = entry.data.get(CONF_CLIENT_SECRET)
        if not isinstance(client_id, str) or not isinstance(client_secret, str):
            return self.async_abort(reason="oauth_error")

        redirect_uri = entry.data.get(CONF_REDIRECT_URI)
        if not isinstance(redirect_uri, str) or not _is_valid_redirect_uri(
            redirect_uri
        ):
            return self.async_show_form(
                step_id="reauth_redirect_uri",
                data_schema=REAUTH_REDIRECT_URI_SCHEMA,
            )

        self._set_flow_implementation(
            client_id,
            client_secret,
            redirect_uri,
            api_scan_interval=entry.options.get(
                CONF_API_SCAN_INTERVAL,
                entry.data.get(
                    CONF_API_SCAN_INTERVAL,
                    DEFAULT_API_SCAN_INTERVAL,
                ),
            ),
        )
        return await self.async_step_auth()

    async def async_step_reauth_redirect_uri(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask existing entries for a callback URI that was not stored."""
        if user_input is None:
            return self.async_show_form(
                step_id="reauth_redirect_uri",
                data_schema=REAUTH_REDIRECT_URI_SCHEMA,
            )

        redirect_uri = user_input[CONF_REDIRECT_URI].strip()
        if not _is_valid_redirect_uri(redirect_uri):
            return self.async_show_form(
                step_id="reauth_redirect_uri",
                data_schema=REAUTH_REDIRECT_URI_SCHEMA,
                errors={"base": "invalid_redirect_uri"},
            )

        entry = self._get_reauth_entry()
        client_id = entry.data.get(CONF_CLIENT_ID)
        client_secret = entry.data.get(CONF_CLIENT_SECRET)
        if not isinstance(client_id, str) or not isinstance(client_secret, str):
            return self.async_abort(reason="oauth_error")

        self._set_flow_implementation(
            client_id,
            client_secret,
            redirect_uri,
            api_scan_interval=entry.options.get(
                CONF_API_SCAN_INTERVAL,
                entry.data.get(
                    CONF_API_SCAN_INTERVAL,
                    DEFAULT_API_SCAN_INTERVAL,
                ),
            ),
        )
        return await self.async_step_auth()

    def _set_flow_implementation(
        self,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        *,
        api_scan_interval: int,
    ) -> None:
        """Configure the OAuth implementation for authorization."""
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._api_scan_interval = api_scan_interval
        self.flow_impl = SlenergyApiImplementation(
            self.hass,
            DOMAIN,
            client_id,
            client_secret,
            AUTHORIZE_URL,
            TOKEN_URL,
            redirect_uri,
        )

    async def async_oauth_create_entry(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Create or update the entry with its OAuth token."""
        token = data.get("token")
        if isinstance(token, dict):
            token = {**token}
            expires_at = token.get("expires_at")
            expires_in = token.get("expires_in")
            refresh_expires_in = token.get("refresh_expires_in")
            if (
                isinstance(expires_at, (int, float))
                and isinstance(expires_in, (int, float))
                and isinstance(refresh_expires_in, (int, float))
            ):
                token_issued_at = expires_at - expires_in
                token["last_refresh_at"] = token_issued_at
                token["refresh_expires_at"] = (
                    token_issued_at + refresh_expires_in
                )
            data = {**data, "token": token}
        else:
            return self.async_abort(reason="oauth_error")

        try:
            site_id, device_id = await self._async_discover_device(token)
        except DeviceDiscoveryError:
            return self.async_abort(reason="discovery_failed")

        entry_data = {
            **data,
            CONF_CLIENT_ID: self._client_id,
            CONF_CLIENT_SECRET: self._client_secret,
            CONF_REDIRECT_URI: self._redirect_uri,
            CONF_SITE_ID: site_id,
            CONF_DEVICE_ID: device_id,
            CONF_API_SCAN_INTERVAL: self._api_scan_interval,
        }
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(),
                data=entry_data,
            )
        return self.async_create_entry(title="SLENERGY_API", data=entry_data)

    async def _async_discover_device(
        self,
        token: dict[str, Any],
    ) -> tuple[str, str]:
        """Discover the first available site and its inverter device ID."""
        access_token = token.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise DeviceDiscoveryError

        session = async_get_clientsession(self.hass)
        headers = {
            "Accept": "application/json",
            "Access-Token": access_token,
            "Content-Type": "application/x-www-form-urlencoded",
        }
        try:
            async with asyncio.timeout(API_TIMEOUT):
                async with session.get(
                    API_BASE_URL,
                    headers=headers,
                    params={"pageNo": 1, "pageSize": SITE_PAGE_SIZE},
                ) as response:
                    response.raise_for_status()
                    sites_payload = await response.json(content_type=None)
        except (ClientError, TimeoutError, ValueError) as err:
            _LOGGER.error(
                "Unable to discover SLENERGY_API site (error_type=%s)",
                type(err).__name__,
            )
            raise DeviceDiscoveryError from err

        site_id = self._site_id_from_response(sites_payload)
        if site_id is None:
            _LOGGER.error("SLENERGY_API site discovery returned no valid site ID")
            raise DeviceDiscoveryError

        try:
            async with asyncio.timeout(API_TIMEOUT):
                async with session.get(
                    f"{API_BASE_URL}/{site_id}/devices",
                    headers=headers,
                    params={"pageNo": 1, "pageSize": DEVICE_PAGE_SIZE},
                ) as response:
                    response.raise_for_status()
                    devices_payload = await response.json(content_type=None)
        except (ClientError, TimeoutError, ValueError) as err:
            _LOGGER.error(
                "Unable to discover SLENERGY_API device (site_id=%s, error_type=%s)",
                site_id,
                type(err).__name__,
            )
            raise DeviceDiscoveryError from err

        device_id = self._device_id_from_response(devices_payload)
        if device_id is None:
            _LOGGER.error(
                "SLENERGY_API device discovery returned no valid inverter ID"
            )
            raise DeviceDiscoveryError
        return site_id, device_id

    @staticmethod
    def _site_id_from_response(payload: Any) -> str | None:
        """Extract the first site ID from a sites response."""
        if not isinstance(payload, Mapping):
            return None
        result = payload.get("result")
        if not isinstance(result, Mapping):
            return None
        records = result.get("records")
        if not isinstance(records, list) or not records:
            return None
        record = records[0]
        if not isinstance(record, Mapping):
            return None
        site_id = record.get("id")
        if isinstance(site_id, bool):
            return None
        normalized = str(site_id) if isinstance(site_id, (int, str)) else ""
        return normalized if _is_valid_api_identifier(normalized) else None

    @staticmethod
    def _device_id_from_response(payload: Any) -> str | None:
        """Extract the preferred inverter ID from a devices response."""
        if not isinstance(payload, Mapping):
            return None
        devices = payload.get("result")
        if not isinstance(devices, list):
            return None
        preferred = devices[1] if len(devices) > 1 else None
        candidates = [preferred, *devices]
        for device in candidates:
            if not isinstance(device, Mapping):
                continue
            inverter_id = device.get("inverterId")
            if isinstance(inverter_id, bool):
                continue
            normalized = (
                str(inverter_id) if isinstance(inverter_id, (int, str)) else ""
            )
            if _is_valid_api_identifier(normalized):
                return normalized
        return None


class SlenergyApiOptionsFlow(OptionsFlow):
    """Configure the SLENERGY_API polling interval."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update the polling interval."""
        current = self.config_entry.options.get(
            CONF_API_SCAN_INTERVAL,
            self.config_entry.data.get(
                CONF_API_SCAN_INTERVAL,
                DEFAULT_API_SCAN_INTERVAL,
            ),
        )
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_API_SCAN_INTERVAL: int(
                        user_input[CONF_API_SCAN_INTERVAL]
                    )
                },
            )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_API_SCAN_INTERVAL,
                        default=current,
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=MIN_API_SCAN_INTERVAL,
                            max=MAX_API_SCAN_INTERVAL,
                            step=1,
                            mode=selector.NumberSelectorMode.BOX,
                            unit_of_measurement="min",
                        )
                    )
                }
            ),
        )

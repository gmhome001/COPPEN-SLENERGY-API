"""Constants for the SLENERGY_API integration."""

DOMAIN = "slenergy_api"

AUTHORIZE_URL = "https://eu.slenergytech.com/sso/oauth2/authorize"
TOKEN_URL = "https://eu.slenergytech.com/sso/oauth2/token"
REFRESH_URL = "https://eu.slenergytech.com/sso/oauth2/refresh"
API_BASE_URL = "https://eu.slenergytech.com/coppen/api/v1/sites"
SCOPE = "userinfo"
SITE_PAGE_SIZE = 15
DEVICE_PAGE_SIZE = 10
API_TIMEOUT = 15

CONF_CLIENT_ID = "client_id"
CONF_CLIENT_SECRET = "client_secret"
CONF_REDIRECT_URI = "redirect_uri"
CONF_SITE_ID = "site_id"
CONF_DEVICE_ID = "device_id"
CONF_API_SCAN_INTERVAL = "api_scan_interval"

DATA_OAUTH_DIAGNOSTICS = "oauth_diagnostics"
EVENT_OAUTH_DIAGNOSTICS_UPDATED = f"{DOMAIN}_oauth_diagnostics_updated"

DEFAULT_API_SCAN_INTERVAL = 3
MIN_API_SCAN_INTERVAL = 3
MAX_API_SCAN_INTERVAL = 120
TOKEN_REFRESH_EXPIRY_LEEWAY = 5 * 60
REFRESH_TOKEN_EXPIRY_LEEWAY = 24 * 60 * 60
TOKEN_REFRESH_MAX_FAILURES = 3
TOKEN_REFRESH_RETRY_INTERVAL = 5 * 60

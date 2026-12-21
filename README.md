# SLENERGY_API

An unofficial Home Assistant custom integration for monitoring COPPEN SLENERGY inverter and battery systems through the SLENERGY cloud API.

> [!NOTE]
> This project is not affiliated with, endorsed by, or supported by SLENERGY.
> It uses the cloud API provided by SLENERGY and therefore depends on that
> service remaining available and compatible.

## Features

- OAuth2 authorization with automatic token refresh
- Automatic discovery of the site ID and inverter ID
- Config flow setup and reconfiguration from the Home Assistant UI
- Configurable cloud-polling interval from 3 to 120 minutes
- PV production, home consumption, and battery measurements
- Token and battery status binary sensors
- Diagnostic API response sensors
- Translations for German, English, Spanish, French, Italian, Japanese, Polish,
  Croatian, Simplified Chinese, and Traditional Chinese

## Requirements

- A working Home Assistant installation
- A COPPEN requested SLENERGY cloud account
- OAuth2 client credentials supplied or registered for the SLENERGY API
- The exact redirect URI registered with SLENERGY

The integration does not require additional Python packages.

## Installation

### Marketplace

The integration is not part of the official Marketplace catalog. Install it as
a non-official Marketplace repository:

1. Open the **Marketplace** in Home Assistant.
2. Choose the option to add a **non-official repository**.
3. Enter this GitHub repository URL:

   ```text
   https://github.com/gmhome001/COPPEN-SLENERGY-API
   ```
4. Select **Integration** as the repository type or category, if requested.
5. Find **SLENERGY_API** in the repository and install it.
6. Restart Home Assistant.

When updates are available, install them from the same Marketplace repository.

### Manual installation

1. Download the latest release.
2. Copy the `custom_components/slenergy_api` directory into your Home
   Assistant `config/custom_components` directory.
3. The final path must be:

   ```text
   config/custom_components/slenergy_api/manifest.json
   ```

4. Restart Home Assistant.

## Configuration

1. In Home Assistant, open **Settings** > **Devices & services**.
2. Select **Add integration**.
3. Search for **SLENERGY_API**.
4. Enter:
   - Client ID
   - Client secret
   - The exact registered OAuth2 redirect URI
   - API update interval (3 to 120 minutes)
5. Complete the OAuth2 authorization in the browser.

After authorization, the integration automatically reads the available site and
selects the inverter device. Site ID and device ID do not need to be entered
manually.

## Token handling

The SLENERGY API returns `expires_in` and `refresh_expires_in` for each token
response. The integration converts these relative lifetimes to absolute expiry
timestamps and uses those values for scheduling. The access token is refreshed
automatically with the existing refresh token five minutes before it expires.
For example, an `expires_in` value of `43199` schedules renewal after
approximately 11 hours and 55 minutes.

The API-provided refresh-token lifetime is normally 30 days. Home Assistant
therefore starts the OAuth2 reauthorization flow one day before the calculated
refresh-token expiry, or immediately if the token is rejected. A new authorization code can
only be issued through the OAuth2 provider's authorization endpoint. If the
provider requires an interactive login, no integration can retrieve that code
silently in the background. The reauthorization opens the provider in the
browser; an existing valid provider session may avoid another username/password
prompt.

This means that after 29 days the integration creates a **Home Assistant
notification** for the user. The OAuth2 reauthorization is not performed
silently: the user must open the link and confirm the SLENERGY authorization in
the browser. Until that confirmation is completed, the still-valid refresh
token continues to renew access tokens where the provider permits it.

Temporary connection or API errors are retried automatically before manual
reauthorization is requested. A browser reauthorization notification is also
shown after automatic recovery has failed repeatedly.

You can manually start authorization again with the **Request token** button
provided by the integration.

## Entities

Depending on the available API data, the integration provides sensors for:

- PV power 1 and PV power 2
- Combined PV power
- Home load power
- Total daily PV generation
- Battery charge, health, and cycle count
- Battery charging and discharging power
- Radiator and internal ambient temperatures
- API response code and timestamp

It also provides status sensors for the access token, refresh token, battery
charging, and battery discharging.

## Reconfiguration

Use **Options** to change the API polling interval. Use the integration's
**Reconfigure** action to discover the site and inverter IDs again. This is
useful if devices were added, replaced, or assigned differently in the
SLENERGY account.

## Troubleshooting

### The integration cannot discover a site or inverter

- Confirm that the OAuth2 authorization completed successfully.
- Verify that the account can access at least one site and inverter in the
  SLENERGY web application.
- Confirm that the configured OAuth2 client has permission to access site and
  device data.
- Check the Home Assistant logs for the `slenergy_api` domain.

### Authorization is requested again

SLENERGY may have rejected or expired the stored refresh token. Use the
notification or the **Request token** button to authorize the account again.
Temporary API and network failures are retried automatically and do not
immediately trigger reauthorization.

### OAuth redirect errors

The redirect URI entered during setup must exactly match the URI registered with
SLENERGY, including its scheme, host, port, path, and trailing slash.

## Privacy and security

- Client secrets and tokens are stored in Home Assistant's config entry data.
- Do not publish client secrets, tokens, config entries, diagnostics containing
  credentials, or redacted-but-sensitive log files.
- Use HTTPS for the registered redirect URI whenever possible.

## Development

The integration is located at:

```text
custom_components/slenergy_api/
```

All user-facing text belongs in `strings.json` and the matching files under
`translations/`. Keep the translation keys synchronized when adding or changing
an entity or config-flow message.

## Limitations

- This integration depends on an undocumented or provider-specific cloud API;
  response formats and endpoints may change without notice.
- The first available site is selected automatically.
- The second returned inverter is preferred, with fallback to the first valid
  inverter ID.
- This integration only works while the SLENERGY cloud service is reachable.

## Support

Use GitHub Issues to report bugs or request features. Include the Home Assistant
version, integration version, relevant log messages, and the API response
structure where possible. Remove tokens, client secrets, account details, and
other personal information before posting diagnostics.

## Disclaimer

This is an unofficial community integration provided without warranty. The
authors are not responsible for loss of data, missed notifications, or device
or cloud-service issues caused by use of this integration.


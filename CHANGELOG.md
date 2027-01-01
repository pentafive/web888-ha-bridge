# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.3.0] - 2026-12-31

### Security

- **Debug logging wrote the admin password to the log** - With debug logging turned on, the log showed the admin password sent to the Web-888, and could show parts of the device's own settings, including passwords. This affects the integration when it is enabled from its page in Home Assistant, and the Docker bridge with `LOG_LEVEL=DEBUG`. If you shared such a log, change the admin password.

### Added

- **Reconfigure** - Change the address, port, admin password or MAC address without removing the integration. Your sensors and their history are kept. Leave the password empty to keep the current one.

### Changed

- **The admin password is hidden** - The setup dialog shows dots instead of the text you type.
- After an error, the setup dialog keeps what you typed.
- The connection test in the setup dialog uses Home Assistant's shared web session.

### Fixed

- **The options could not be saved** - Saving them failed unless you had also changed Enable Per-Satellite Sensors.

### Removed

- **PSKReporter Callsign option** - It never did anything.

---

## [1.2.4] - 2026-12-20

Five small fixes found in further review of v1.2.3. None changes a sensor.

### Fixed

- **Docker bridge reported "disconnected" for a moment at every connect** - The first status update after a successful login was published before the client marked itself connected, so `connected: false` went to MQTT just ahead of `true`. The Home Assistant integration was not affected.

- **A failed connection attempt could leave its socket open** - If connecting failed after the socket was opened, the socket stayed open until the next attempt replaced it. It is now closed at once, and the integration releases the client after any failed attempt.

- **A clock change could upset the reconnect logic** - How long a link stayed up, and how long it has been silent, were measured on the wall clock. A clock step (for example NTP correcting a board without a real-time clock) could make a short-lived link look stable, or a live one look dead. Both now use a clock that only counts forward.

- **Unloading during a connection attempt could keep the new connection** - If the integration was unloaded or reloaded while a connect was in flight, the connection that then succeeded was kept by a coordinator that had already shut down. It is now closed.

- **A connection attempt cut short could be left half-open** - If a connect was cancelled part-way (a timeout in the caller, or an unload), the client could stay marked as connected with its socket open and nothing reading it. It now closes the socket and reports disconnected.

---

## [1.2.3] - 2026-12-19

### Fixed

- **WebSocket connection dropped every 30 seconds** - Since v1.2.1 the client sent WebSocket ping frames (20 s interval, 10 s timeout). The Web-888 does not answer them, so the `websockets` library closed every connection about 30 seconds after it opened, and the integration reconnected roughly once a minute per receiver. Pings are now off, and the client sends the device protocol's own `SET keepalive` about every 10 seconds, which the server needs to keep an admin connection open past 60 seconds. The device answers each keepalive, so a receiver that vanishes without closing the connection (power loss, pulled cable) is now noticed after 45 seconds of silence.

- **"Authentication response not received" when the admin page is open** - The Web-888 allows one primary admin connection. A second one is accepted with status `badp=7`, sent after the configuration instead of before it. The client waited only 0.3 seconds per message and treated any non-zero status as a wrong password. It now waits up to 2 seconds for the reply, connects as a secondary admin connection on `badp=7` (config and stats still arrive), and reports the real reason for other rejections.

- **Sequence Errors showed network bandwidth** - The sensor read the wrong field of the device's statistics (`as`, total bandwidth in kB/s) and so hovered around the receiver's throughput. It now reads the sequence error count (`ae`). Expect its value to drop, usually to 0.

- **A failed `/status` request dropped a healthy WebSocket** - In WebSocket mode the extra HTTP status request could mark the client disconnected while the socket was fine, forcing a reconnect. The socket alone now decides the connection state.

- **Reconnect warnings never quietened down** - The failure count was reset on every successful reconnect, so a link that kept dropping logged a WARNING each cycle and never backed off. The count now starts over only after a connection has stayed up for 3 minutes, measured to the last message received. Failed connection attempts and errors during an update are counted too, and failed attempts no longer log a traceback.

- **Old connection left open** - The previous connection and its tasks are now closed before reconnecting, on shutdown, and after the connection test in the setup dialog (which could hold the device's admin slot for a minute after a timeout). Cleanup finishes even if the device never completes the close, and an integration that is unloaded while waiting to reconnect no longer reconnects. The Docker bridge now closes the old connection before it reconnects.

- **Sensors wrongly marked as counters** - Total Decodes, FT8 Total Decodes, WSPR Total Decodes, the per-channel Decoded sensors, Sequence Errors and Audio Underruns used state class `total_increasing`, but the device sums them over the channels active at that moment, so they go down when a channel restarts. Home Assistant logged "state is not strictly increasing" and inflated their long-term statistics. They are now `measurement`. If *Developer tools → Statistics* flags one of these entities after the update, accept the fix it offers.

- **Slow connects reported as timeouts** - All stages of connecting now share one 8-second budget, with optional steps skipped when it runs out, and closing a rejected connection is limited to 2 seconds. A slow device no longer turns a valid login, or a wrong password, into "timeout".

### Changed

- **Docker bridge shares the integration's client** - `web888_client.py` at the repository root was an older, separate copy. The Docker image now uses the same client as the Home Assistant integration, so it gets these connection fixes and every parser improvement since v1.1.0. MQTT topics and entities are unchanged. Status is published when the device sends data, not on every keepalive reply.
- Options flow no longer uses the phased-out `OptionsFlowWithConfigEntry` base class.
- Minimum Home Assistant version is now **2024.12** (`hacs.json`). Running the Docker bridge outside its container needs Python 3.11 or newer.
- `aiohttp` removed from the manifest requirements (Home Assistant already provides it).
- Development probe scripts moved from the repository root to `tools/`.

### Added

- **Marketplace metadata** - `categories` and `connectivity` in the manifest, brand images in `custom_components/web888/brand/`, and README install steps for the Home Assistant Marketplace.
- **Tests** - First test suite, 77 tests (client connection handling, reconnect logic, state classes, options flow, Docker bridge reconnect), run in CI on pushes and pull requests to `master`.
- Issue templates.

### Known issue

- WebSocket mode with an empty password does not send a login and is disconnected by the device. Use Auto or HTTP mode when no admin password is set.

## [1.2.2] - 2026-02-06

### Fixed

- **WebSocket Log Noise Reduction** - Consolidated disconnect logging from 3 warnings per event per device to 1. Client-level WebSocket close and poll error messages demoted to DEBUG; coordinator emits single WARNING on first failure per cycle.

- **Exponential Reconnect Backoff** - Added progressive backoff when device is unreachable: 10s → 20s → 40s → 80s → 160s → 300s max. Resets on successful reconnect. Prevents log flooding when SDR devices are temporarily offline.

- **Repeated Failure Log Demotion** - After initial disconnect WARNING, subsequent reconnect attempts log at DEBUG level until connection is restored. Reduces log noise from ~190 warnings/32min to ~2 warnings per device.

- **pyproject.toml Version Sync** - Fixed version mismatch (was 1.0.0, now synced to 1.2.2).

### Added

- **Buy Me a Coffee Support Link** - Added donation badge to README and `.github/FUNDING.yml`.

## [1.2.1] - 2026-01-25

### Fixed

- **EntityCategory.CONFIG Error** - Changed `EntityCategory.CONFIG` to `EntityCategory.DIAGNOSTIC` for all v1.2.0 feature flag binary sensors and session config sensors. Home Assistant does not allow CONFIG category for sensor/binary_sensor entities - only DIAGNOSTIC is valid for read-only entities.
  - Affected binary sensors: GPS Enabled, GPS Correction, DRM Enabled, WSPR Enabled, WSPR Spot Logging, WSPR Auto-Update Grid, Server Enabled, Airband Mode, Static IP Mode, SDR.hu Listed, KiwiSDR.com Listed
  - Affected sensors: Inactivity Timeout, Password-Free Channels, Camping Slots, API Channels

- **WebSocket Disconnection Handling** - Improved WebSocket connection stability:
  - Enabled keep-alive pings (`ping_interval=20`, `ping_timeout=10`) to detect dead connections
  - Added coordinator state sync - coordinator now detects when client reports disconnected and triggers reconnect
  - Reduces "code=1006" (abnormal closure) errors that caused sensors to become unavailable

- **WebSocket Authentication Validation** - Now validates that authentication actually succeeded before continuing. Previously, if the auth response wasn't received within the drain loop, connection would proceed as if authenticated.

- **Config Flow Import Error** - Fixed missing return statement after ImportError in password validation. Previously, if the web888_client module failed to import, auth test was silently skipped.

- **Callback Error Isolation** - Wrapped `on_update` callbacks in try/except to prevent Home Assistant sensor update errors from disconnecting the WebSocket client.

- **Thermal Warning Null Check** - Fixed thermal warning check using `is not None` instead of truthy evaluation. Previously, CPU temp of exactly 0°C would incorrectly skip the warning check.

- **HTTP Session Management** - Implemented connection pooling by reusing aiohttp ClientSession instead of creating a new session per request. Session is now properly closed on disconnect.

- **Public API for HTTP Status** - Changed `_fetch_http_status()` to public `fetch_http_status()` method. Private name kept as alias for backward compatibility.

- **Web-888 Device Detection** - Changed device validation logic from AND to OR - now requires BOTH `offline=` and `users=` fields to be present (stricter validation prevents non-Web-888 devices from being added).

- **Config Drain Loop Timeout** - Added 5-second overall timeout for the initial WebSocket config message drain loop. Previously, slow connections could hang for up to 6 seconds.

- **Timeout Constants** - Replaced hardcoded timeout values with named constants (`HTTP_TIMEOUT`, `WS_PING_INTERVAL`, `WS_PING_TIMEOUT`, `WS_CLOSE_TIMEOUT`, `CONFIG_DRAIN_TIMEOUT`) for maintainability.

- **Satellite Sensor Availability** - Fixed satellite sensors showing as "unavailable" when fewer than 12 satellites are tracked. Array is now padded to MAX_SATELLITES (12) with placeholder entries for untracked slots. Added `tracked` attribute to distinguish active satellites.

### Added

- **MAC Address Auto-Discovery** - Automatically discovers MAC address, serial number, and hardware DNA from WebSocket `config_cb` message when admin mode is connected. No manual MAC entry needed for device registry linking. Falls back to user-provided MAC if auto-discovery unavailable.

- **New Diagnostic Sensors** (WebSocket only):
  - **Sequence Errors** - Sequence error counter from device stats
  - **Realtime Errors** - Realtime error counter from device stats
  - **Total Session Hours** - Combined runtime of all active channels (hours)
  - **Preemptible Channels** - Count of channels that can be preempted by users

- **Enhanced Channel Attributes** - Per-channel sensors now include:
  - `session_time` - Channel runtime in HH:MM:SS format (e.g., "518:00:56")
  - `session_seconds` - Channel runtime in seconds (for automations)
  - `preemptible` - Whether the channel can be preempted by users

## [1.2.0] - 2026-01-25

### Added

#### Full Device Configuration Exposure (WebSocket Only)

All device configuration is now parsed from WebSocket `load_cfg` and `load_adm` messages and exposed as sensors.

##### Calibration Sensors (Diagnostic)
- **S-Meter Calibration** - S-meter offset (dB)
- **Waterfall Calibration** - Waterfall offset (dB)
- **DC Offset I/Q** - ADC DC offset correction
- **Clock Adjustment** - Clock trim value
- **ADC Clock Correction** - ADC clock frequency correction
- **Overload Mute** - Overload mute threshold (dB)

##### Session/Access Config Sensors
- **Inactivity Timeout** - Auto-disconnect timeout (minutes)
- **IP Rate Limit** - Per-IP connection rate limit (minutes)
- **Password-Free Channels** - Channels without password requirement
- **Camping Slots** - Number of camping slots allowed
- **API Channels** - Channels for external API access
- **TDoA Channels** - Channels for TDoA operations

##### Network Config Sensors
- **Configured IP** - Static IP if configured
- **Service Port** - Web service port

##### Device Info Sensors
- **Device Location** - Location string from config
- **Antenna Description** - Antenna info from config
- **Altitude ASL** - Altitude above sea level (meters)
- **Owner Info** - Owner contact email
- **Admin Email** - Admin contact email

##### Feature Flag Binary Sensors (Diagnostic Category)
- **GPS Enabled** - Whether GPS is enabled
- **GPS Correction** - GPS frequency correction enabled
- **DRM Enabled** - Digital Radio Mondiale extension enabled
- **WSPR Enabled** - WSPR extension enabled
- **WSPR Spot Logging** - WSPR spot logging to file
- **WSPR Auto-Update Grid** - Auto-update grid from GPS
- **Server Enabled** - KiwiSDR server mode enabled
- **Airband Mode** - Airband receive mode
- **Static IP Mode** - Using static IP configuration
- **SDR.hu Listed** - Registered with SDR.hu directory
- **KiwiSDR.com Listed** - Registered with KiwiSDR.com

### Changed

- **Separate WSPR and FT8 Reporter Fields**: Reporter callsign/grid now stored separately for WSPR and FT8
  - `wspr_callsign`, `wspr_grid` - For wsprnet.org reporting
  - `ft8_callsign`, `ft8_grid` - For PSKReporter (often empty, falls back to WSPR)
  - Computed properties provide effective callsign/grid (FT8 if set, else WSPR)

### Technical Notes

- New `DeviceConfig` dataclass with ~50 configuration fields
- Parses both `MSG load_cfg=` (main config) and `MSG load_adm=` (admin config)
- Feature flags use `EntityCategory.CONFIG` for HA organization
- Calibration sensors use `EntityCategory.DIAGNOSTIC`
- All config sensors are `websocket_only=True` (admin mode required)
- New sensor count (v1.2.0):
  - Device sensors: ~70 (adds ~15 config sensors)
  - Binary sensors: 17 (adds 11 feature flag sensors)
  - Channel/satellite sensors: unchanged

---

## [1.1.0] - 2026-01-24

### Added

#### New Sensors (WebSocket/Admin Mode)
- **CPU Frequency** - Processor clock speed (MHz)
- **CPU Usage** - Average CPU utilization (%)
- **Waterfall Bandwidth** - Waterfall data rate (B/s)
- **HTTP Bandwidth** - HTTP traffic rate (B/s)
- **Audio Dropped** - Dropped audio packet count
- **Audio Underruns** - Audio buffer underrun events
- **GPS Tracking** - Satellites currently being tracked
- **GPS In Solution** - Satellites used in position fix
- **GPS Avg SNR** - Average satellite signal-to-noise ratio (dB)
- **ADC Clock** - ADC reference clock frequency (MHz)
- **GPS Acquiring** (binary) - Whether GPS is acquiring satellites

#### New Sensors (Both Modes)
- **GPS Fixes/min** - GPS position fixes per minute
- **GPS Fixes/hour** - GPS position fixes per hour
- **Frequency Offset** - Calibration frequency offset (Hz)

#### Thermal Monitoring
- **Thermal Warning** (binary) - Triggers when CPU exceeds threshold
- Configurable threshold via options (default: 70°C)

#### Per-Satellite Sensors (Optional)
- Enable via "Enable Satellite Sensors" option
- Per-satellite metrics: SNR, RSSI, Azimuth, Elevation, In Solution
- Security use case: Detect interference or line-of-sight issues
- Supports up to 12 tracked satellites

#### Reporter Config Auto-Discovery (WebSocket Only)
- **Reporter Callsign** - FT8/WSPR callsign from device config
- **Reporter Grid** - FT8/WSPR grid square from device config
- Auto-parsed from WebSocket config handshake (no manual entry needed)

#### Channel Type Tracking (WebSocket Only)
- **FT8 Channels** - Count of channels running FT8 extension
- **WSPR Channels** - Count of channels running WSPR extension
- **User Channels** - Count of channels with real users connected
- **Idle Channels** - Count of unused channels
- **FT8 Total Decodes** - Combined FT8 decode count across all channels
- **WSPR Total Decodes** - Combined WSPR decode count across all channels
- Per-channel attributes now include `channel_type`, `extension`, `is_extension`, `client_ip`

#### PSKReporter/wsprnet Correlation
- Optional `pskr_callsign` configuration for PSKReporter correlation
- FT8 decodes correlate with PSKReporter spots
- WSPR decodes correlate with wsprnet reports (via wspr-ha-bridge)
- Template sensors for upload efficiency calculations

#### Dashboard Generator
- Web-based dashboard YAML generator (`docs/dashboard-generator.html`)
- Pre-built templates for common layouts
- Example dashboard configurations

### Changed

- **Hybrid Mode**: WebSocket mode now also fetches HTTP `/status` for device metadata
  - Fixes "Unnamed device" issue in Home Assistant device registry
  - Ensures name, location, version, antenna info are always populated
- Improved WebSocket error handling with specific exception types
- Better logging for connection issues and diagnostics

### Fixed

- "Unnamed device" bug - device name now correctly shows in HA
- WebSocket disconnect errors now properly logged with error codes
- Connection state properly tracked on WebSocket close events

### Technical Notes

- New config options: `enable_satellites`, `thermal_threshold`, `pskr_callsign`
- New sensor count (v1.1.0):
  - Device sensors: ~55 (includes reporter config, channel type counts, per-mode decode totals)
  - Binary sensors: 6 (GPS Acquiring, Thermal Warning, Connected, GPS Lock, Antenna, Offline)
  - Channel sensors: 36 (12 channels × 3: frequency, mode, decoded)
  - Satellite sensors: up to 60 (12 satellites × 5 metrics, optional)
- Satellite sensors create 5 entities per tracked satellite (12 max = 60 sensors)
- Channel sensors now include `channel_type` attribute for FT8/WSPR/user/idle classification

## [1.0.0] - 2026-01-04

### Added

- Initial release of Web-888 HA Bridge
- Dual deployment architecture:
  - **Docker/MQTT Bridge**: Standalone container with environment variable configuration
  - **HACS Integration**: Native Home Assistant custom component with ConfigFlow UI
- Support for both HTTP and WebSocket connection modes:
  - HTTP mode: Read-only status polling (no authentication required)
  - WebSocket mode: Full admin data access (requires password)
- Device sensors:
  - Users (active channel count)
  - Uptime
  - CPU Temperature
  - GPS Satellites
  - GPS Fixes
  - Grid Square
  - GPS Position (latitude/longitude)
  - Total Decodes
  - Audio Bandwidth
- Binary sensors:
  - Connected status
  - GPS Lock status
- Per-channel sensors (12 channels):
  - Frequency
  - Mode
  - Decoded count
- MQTT auto-discovery for Home Assistant
- MAC address support for device registry linking
- Exponential backoff reconnection logic (5s -> 60s)
- Comprehensive logging with configurable levels

### Technical Notes

- Requires Python 3.10+
- Compatible with Home Assistant 2024.1.0+
- WebSocket protocol based on KiwiSDR admin interface

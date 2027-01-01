<p align="center">
  <img src="images/logo.png" alt="Web-888 HA Bridge" width="600">
</p>

<p align="center">
  <a href="https://www.home-assistant.io/integrations/marketplace"><img src="https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg" alt="Home Assistant Marketplace"></a>
  <a href="https://github.com/pentafive/web888-ha-bridge/blob/master/LICENSE"><img src="https://img.shields.io/github/license/pentafive/web888-ha-bridge" alt="License"></a>
  <a href="https://buymeacoffee.com/pentafive"><img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-support-yellow?logo=buymeacoffee" alt="Buy Me a Coffee"></a>
</p>

Monitor your [Web-888 SDR](https://www.rx-888.com/web/) software-defined radio receiver in Home Assistant. Track users, GPS status, signal-to-noise ratio, channel activity, and more with real-time dashboard integration.

## Features

- **Real-time SDR Monitoring** - Connected users, uptime, CPU temperature
- **GPS Tracking** - Lock status, satellites, grid square, coordinates
- **Signal Quality** - SNR measurements for all bands and HF
- **Channel Activity** - Frequency, mode, and decode counts per channel (WebSocket mode)
- **System Health** - ADC overflow, antenna status, device status
- **Two Deployment Options** - Native Home Assistant integration or Docker/MQTT bridge

## Supported Hardware

This integration works with **Web-888 SDR** receivers from the RX-888 project:

- Web-888 (Xilinx ZYNQ XC7Z010)
- Other KiwiSDR-compatible devices (basic HTTP mode support)

## Installation

### Option 1: Home Assistant Integration (Recommended)

<!-- ha-marketplace:exclude-start -->
Install it from the Home Assistant Marketplace:

1. Open **Settings → Marketplace** (Home Assistant 2026.11 or newer; on older versions, open **HACS**)
2. Search for "Web-888 SDR Monitor" and install it
3. Restart Home Assistant if asked (HACS always needs a restart)

Then set it up:
<!-- ha-marketplace:exclude-end -->

1. Go to **Settings → Devices & Services → Add Integration**
2. Search for "Web-888 SDR Monitor" and configure

### Option 2: Docker/MQTT Bridge (standalone alternative)

For users who prefer container deployment or need MQTT-based integration:

1. **Clone the repository:**
    ```bash
    git clone https://github.com/pentafive/web888-ha-bridge.git
    cd web888-ha-bridge
    ```

2. **Configure:** Copy `.env.example` to `.env` and edit:
    ```bash
    cp .env.example .env
    nano .env
    ```

3. **Run with Docker Compose:**
    ```bash
    docker compose up -d
    ```

## Sensors

| Category | Sensors |
|----------|---------|
| **Users** | Connected Users, Users Max |
| **System** | Uptime, CPU Temperature*, ADC Overflow Count |
| **GPS** | GPS Lock, GPS Fixes, GPS Good Satellites, Grid Square*, Latitude, Longitude, Altitude |
| **Signal** | SNR All Bands, SNR HF |
| **Status** | Connected, Antenna Connected, Offline, Device Status, Frequency Bands |
| **Channels*** | Frequency, Mode, Decoded Count (×12 channels) |

*\* WebSocket mode only (requires admin password)*

### Connection Modes

| Mode | Authentication | Data Available |
|------|----------------|----------------|
| **HTTP** | None required | Basic status, GPS, SNR, users |
| **WebSocket** | Admin password | Full data including CPU temp, channels, grid square |

**Sharing the admin connection:** the Web-888 allows one primary admin connection at a time. In WebSocket mode the integration normally holds it, so the device's own admin page will say *"Another admin connection already open"* and offer **Kick other admin**. Use that button: the integration reconnects by itself as a secondary connection and keeps receiving the same data.

## Configuration

### Home Assistant Integration

Configure via the UI - no YAML required:

| Option | Description | Default |
|--------|-------------|---------|
| Host | IP address of your Web-888 | Required |
| Port | WebSocket port | 8073 |
| Password | Admin password (enables WebSocket mode) | Optional |
| MAC Address | For HA device registry linking | Optional |
| Scan Interval | Update frequency (seconds) | 30 |
| Enable Channels | Create per-channel sensors | True |

To change the address, password or MAC address later, open the integration's menu (⋮) and select **Reconfigure**. Your sensors and their history are kept.

### Docker Bridge

All configuration via environment variables:

| Variable | Description | Default |
|----------|-------------|---------|
| `WEB888_HOST` | Web-888 IP address | Required |
| `WEB888_PORT` | WebSocket port | 8073 |
| `WEB888_PASSWORD` | Admin password | Optional |
| `WEB888_MAC` | MAC address for device linking | Optional |
| `HA_MQTT_BROKER` | MQTT broker host | Required |
| `HA_MQTT_PORT` | MQTT broker port | 1883 |
| `SCAN_INTERVAL` | Update frequency (seconds) | 30 |

See `.env.example` for all configuration options.

## Documentation

📚 **[Full Documentation Wiki](https://github.com/pentafive/web888-ha-bridge/wiki)**

- [Home](https://github.com/pentafive/web888-ha-bridge/wiki/Home) - Overview and quick start
- [Sensor Reference](https://github.com/pentafive/web888-ha-bridge/wiki/Sensor-Reference) - Understanding each metric
- [Dashboard Examples](https://github.com/pentafive/web888-ha-bridge/wiki/Dashboard-Examples) - Lovelace configs
- [Troubleshooting](https://github.com/pentafive/web888-ha-bridge/wiki/Troubleshooting) - Common issues and solutions

## Dashboard Examples

### Entities Card

```yaml
type: entities
title: Web-888 SDR
entities:
  - entity: binary_sensor.web_888_connected
  - entity: sensor.web_888_users
  - entity: sensor.web_888_snr_all_bands
  - entity: sensor.web_888_gps_fixes
  - entity: sensor.web_888_uptime
```

See `examples/` directory for more dashboard configurations.

## Requirements

- **Web-888 SDR** with network connectivity
- **Home Assistant** 2024.12 or newer (for the integration)

### For Docker Bridge Only

- **MQTT Broker** (e.g., Mosquitto)
- **MQTT Integration** in Home Assistant with discovery enabled

## Technical Details

### Protocol

The integration supports two connection modes:

- **HTTP Mode:** Polls `http://<host>:<port>/status` for basic data
- **WebSocket Mode:** Connects to `ws://<host>:<port>/kiwi/<ts>/admin` for full real-time data

### Data Sources

| Mode | Endpoint | Data |
|------|----------|------|
| HTTP | `/status` | Users, GPS, SNR, uptime, device info |
| WebSocket | Admin channel | CPU temp, channels, grid square, audio stats |

## Related Projects

If you're using your Web-888 for FT8/WSPR spotting, check out:

- **[pskr-ha-bridge](https://github.com/pentafive/pskr-ha-bridge)** - Monitor PSKReporter spots in Home Assistant. Track your station's FT8/WSPR/CW activity, spots per band, DX records, and more.

## Version History

See [CHANGELOG.md](CHANGELOG.md) for full release history.

| Version | Type | Description |
|---------|------|-------------|
| 1.3.0 | Both | Reconfigure, options fix, no password in debug logs |
| 1.2.4 | Both | Connection clean-up fixes: no brief "disconnected" at connect (Docker), failed attempts close their socket, clock changes no longer affect reconnects |
| 1.2.3 | Both | Stable WebSocket connection (keepalive), secondary admin connections, corrected sensor state classes, Marketplace metadata |
| 1.2.2 | Integration | WebSocket log noise reduction, exponential reconnect backoff |
| 1.2.1 | Integration | Entity category fix, connection stability improvements |
| 1.2.0 | Integration | Full device config exposure, feature flag sensors |
| 1.1.0 | Both | Hybrid mode, thermal monitoring, satellite sensors |
| 1.0.0 | Both | Initial release with HTTP and WebSocket support |

## License

Apache License 2.0 - see [LICENSE](LICENSE) for details.

## Support

If you find this integration useful, consider supporting development:

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-support-yellow?logo=buymeacoffee)](https://buymeacoffee.com/pentafive)

## Acknowledgements

- **[RX-888 Team](https://www.rx-888.com/)** - Web-888 SDR hardware
- **[KiwiSDR Project](https://github.com/jks-prv/kiwiclient)** - WebSocket protocol reference
- **[RaspSDR/server](https://github.com/RaspSDR/server)** - Server implementation reference
- **[Home Assistant](https://www.home-assistant.io/)** - Home automation platform

## Resources

- [Web-888 Product Page](https://www.rx-888.com/web/)
- [RaspSDR Server (Web-888 firmware)](https://github.com/RaspSDR/server)
- [KiwiClient Python Library](https://github.com/jks-prv/kiwiclient)
- [Home Assistant MQTT Integration](https://www.home-assistant.io/integrations/mqtt/)

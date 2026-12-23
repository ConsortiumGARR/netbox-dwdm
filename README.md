<img src="https://raw.githubusercontent.com/ConsortiumGARR/netbox-dwdm/main/docs/images/icon.svg" alt="NetBox DWDM icon" width="96" align="right">

# NetBox DWDM

**Document a DWDM optical network in NetBox, down to where every light goes, and let the database
refuse what could not work.**

[NetBox](https://github.com/netbox-community/netbox) records devices, modules, ports and cables, but
not what the optical hardware does with light. This plugin adds the optical and OTN layer:

- **Hardware described once, on device types and module types**: amplifiers, WSSs, splitters, mux/demux,
  their pins and the internal fibres between them; transceivers with their modes; ODU muxes and switches.
  Every installed device and module gets its pins automatically.
- **Cross-connects** on the WSS, OXC and ODU switches of installed hardware.
- **Services**: spectrum services, transport signals and digital services, stored by their two ends. The
  plugin follows each light pin by pin through cables, patch panels, cards and cross-connects, works out
  each service's path and state, and **refuses any change that would make two lights overlap in
  frequency on the same fibre**, enforced by PostgreSQL itself.
- **Path computation**: routes and free spectrum for new and changed services, checked against every
  light already in the network, from the plugin's pages or the REST API.
- **Diagrams**: a map of the network's sites and fibres, a block diagram of a site, location, rack or
  virtual chassis, and a service viewer that draws a service end to end.

Everything is available in the UI, the REST API and GraphQL.

> [!NOTE]
> The plugin is in early development (0.x): the data model may still change between minor releases.

## Screenshots

| Site diagram | Optical internals of a module type |
|---|---|
| ![Site diagram](https://raw.githubusercontent.com/ConsortiumGARR/netbox-dwdm/main/docs/images/site-diagram.png) | ![Optical internals](https://raw.githubusercontent.com/ConsortiumGARR/netbox-dwdm/main/docs/images/optical-internals.png) |

To try it with something to look at, import the made-up hardware in
[develop/seed/acme](https://github.com/ConsortiumGARR/netbox-dwdm/tree/main/develop/seed/acme) and
run its example network: these screenshots are of it.

## Compatibility

| Plugin release | NetBox |
|----------------|--------|
| 0.1.x          | 4.7.x  |

The pairing is strict: each release declares the NetBox versions it supports, and NetBox refuses to
load it with any other. See [COMPATIBILITY.md](https://github.com/ConsortiumGARR/netbox-dwdm/blob/main/COMPATIBILITY.md).

## Dependencies

| Dependency | Version | Why |
|---|---|---|
| NetBox | 4.7.x | The plugin runs inside it |
| Python | 3.12 or later (as NetBox 4.7) | |
| PostgreSQL | the versions NetBox 4.7 supports | The plugin uses PostgreSQL-only features: functions, triggers and exclusion constraints |
| PostgreSQL extension `btree_gist` | ships with PostgreSQL | Created by the plugin's migrations: the database user NetBox connects with needs the right to create it |

No other Python package, NetBox plugin or external service is needed. The diagrams lay out with
[elkjs](https://github.com/kieler/elkjs) (EPL-2.0), shipped with the plugin's static files: no CDN, so
offline installations work. The network map draws with [Leaflet](https://leafletjs.com) (BSD 2-Clause),
shipped the same way; its background comes from OpenStreetMap unless
[configured otherwise](https://consortiumgarr.github.io/netbox-dwdm/configuration/).

## Installation

On a NetBox 4.7 installation (see the
[full installation guide](https://consortiumgarr.github.io/netbox-dwdm/#installation)):

1. Install the package in NetBox's virtual environment:

   ```bash
   source /opt/netbox/venv/bin/activate
   pip install netbox-dwdm
   ```

2. Add it to `local_requirements.txt`, so that NetBox's upgrade script reinstalls it:

   ```bash
   echo netbox-dwdm >> /opt/netbox/local_requirements.txt
   ```

3. Enable it in `/opt/netbox/netbox/netbox/configuration.py`:

   ```python
   PLUGINS = [
       'netbox_dwdm',
   ]
   ```

4. Create its tables and collect its static files:

   ```bash
   cd /opt/netbox/netbox
   python manage.py migrate
   python manage.py collectstatic --no-input
   ```

5. Restart NetBox:

   ```bash
   sudo systemctl restart netbox netbox-rq
   ```

With [netbox-docker](https://github.com/netbox-community/netbox-docker), follow its
[guide to using plugins](https://github.com/netbox-community/netbox-docker/wiki/Using-Netbox-Plugins)
with `netbox-dwdm` as the package and `netbox_dwdm` as the plugin name.

## Documentation

The documentation is at **https://consortiumgarr.github.io/netbox-dwdm/**:

| Page | Contents |
|---|---|
| [Introduction](https://consortiumgarr.github.io/netbox-dwdm/) | Purpose and full installation guide |
| [Describing hardware](https://consortiumgarr.github.io/netbox-dwdm/hardware/) | How to describe a device type or module type, with examples |
| [Network map](https://consortiumgarr.github.io/netbox-dwdm/map/) | The sites and fibres on a map; a service lit up from site to site |
| [Site diagram](https://consortiumgarr.github.io/netbox-dwdm/diagram/) | The block diagram of a site, location, rack or virtual chassis; the service viewer |
| [Services](https://consortiumgarr.github.io/netbox-dwdm/services/) | Spectrum services, transport signals and digital services, and their state |
| [Spectrum claims](https://consortiumgarr.github.io/netbox-dwdm/models/spectrumclaim/) | Where each service's light is, and why two lights never overlap on a fibre |
| [Path computation](https://consortiumgarr.github.io/netbox-dwdm/routing/) | Routes and spectrum for spectrum services and digital services: pages, REST API |
| [Configuration](https://consortiumgarr.github.io/netbox-dwdm/configuration/) | Plugin settings under `PLUGINS_CONFIG` |
| [Changelog](https://github.com/ConsortiumGARR/netbox-dwdm/blob/main/CHANGELOG.md) | Release notes and upgrade instructions |

## Contributing

Pull requests are welcome: see
[CONTRIBUTING.md](https://github.com/ConsortiumGARR/netbox-dwdm/blob/main/CONTRIBUTING.md) for the
development environment and the tests.

## License

[Apache License 2.0](https://github.com/ConsortiumGARR/netbox-dwdm/blob/main/LICENSE). The vendored
elkjs is under the [Eclipse Public License 2.0](https://github.com/ConsortiumGARR/netbox-dwdm/blob/main/netbox_dwdm/static/netbox_dwdm/vendor/elkjs/LICENSE.md),
the vendored Leaflet under the [BSD 2-Clause License](https://github.com/ConsortiumGARR/netbox-dwdm/blob/main/netbox_dwdm/static/netbox_dwdm/vendor/leaflet/LICENSE).
The icon (`docs/images/icon.svg`) is under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

# Changelog

All notable changes to this project are documented in this file. Each release opens with a short
summary saying whether it is a major, minor or patch release and what it brings (bug fixes, new
features, enhancements); breaking changes are listed under **Breaking Changes**, with links to their
issues, and upgrade steps follow where a release needs them.

## 0.1.0 (unreleased)

**First public release, for NetBox 4.7.** It describes what optical and OTN hardware does with light
and signals, records the cross-connects and services set on installed hardware, follows every light
through the network so that two can never overlap on a fibre, finds routes for new services, and
draws sites and services as diagrams.

### Features

- **Hardware described on types** ([Describing hardware](https://consortiumgarr.github.io/netbox-dwdm/hardware/)):
  optical blocks (amplifier, VOA, filter, mux, demux, WSS, OXC, splitter, combiner, circulator),
  their pins on front ports, rear ports, interfaces and bay connectors, BiDi pins, and the internal
  links between them, backplanes included; transceivers on interface templates with their grid,
  tuning range and modes; ODU muxes and switches. A grey port needs nothing: the type NetBox has for
  the interface (400GBASE-SR4) names its signal.
- An **Optical Internals** tab on every device type and module type: a diagram of the type, laid out
  by ELK and edited by hand (blocks, pads and lines move, links are drawn by dragging), saved for
  everyone; a **Ports** panel with every port position's pins.
- **Installed pins**: every installed device and module has the pins of its type, and every port
  position its fibres, kept by the database and checked at every commit.
- **Optical and digital cross-connects** on the WSS, OXC and ODU switches of installed hardware:
  frequency slots, or tributary slots of 1.25G checked against ITU-T G.709. Overlapping
  cross-connects are refused (optical ones by a PostgreSQL exclusion constraint).
- **Services** ([Services](https://consortiumgarr.github.io/netbox-dwdm/services/)): spectrum services
  between two add/drop ports, both ways (optionally another band Z→A, for BiDi optics); transport
  signals; digital services, with reverse multiplexing over several lines, from transponders and from
  coherent pluggables in routers. Each is stored by its ends;
  its path, platforms and state (complete, or broken and where) are worked out. A spectrum service whose
  band moves takes along its transport signals and its WSS slots.
- **Spectrum claims** ([Spectrum claims](https://consortiumgarr.github.io/netbox-dwdm/models/spectrumclaim/)):
  the database follows each spectrum service's light pin by pin and refuses any write that would make
  two lights overlap in frequency on the same fibre, with a sentence naming the pin and the services.
  A WSS slot belongs to its services, guard band included.
- **Free spectrum** on every installed pin: on its page, in the REST API and in GraphQL.
- **Path computation** ([Path computation](https://consortiumgarr.github.io/netbox-dwdm/routing/)):
  routes for new and re-routed spectrum services (fewest hops first, symmetric, each checked against
  every light already there), with a band or only a width and the free spectrum of each route, and
  constraints (sites, devices, cables to avoid; sites to cross); plans for digital services on
  existing or new transport signals. **Find a route** and **Re-route** pages, and the REST API.
- **Site diagram** ([Site diagram](https://consortiumgarr.github.io/netbox-dwdm/diagram/)): every
  device and module of a site, location, rack or virtual chassis drawn as its type's cell, with
  cables, port mappings, blocks and backplanes; selecting something lights up where its light and
  ODUs go; filters; units moved, turned and mirrored, saved as named views for everyone. A
  **service viewer** draws a service end to end.
- **Network map** ([Network map](https://consortiumgarr.github.io/netbox-dwdm/map/)): the sites with
  optical hardware on a map, by their coordinates, the fibres between them and the services on each;
  a service lit up from site to site.
- Pages with CSV and YAML import, **Export → All data** in the import's shape, bulk edit and delete;
  REST API and GraphQL for every object; global search. Frequencies are shown and typed in THz to
  the MHz; the REST API and GraphQL use whole MHz.
- Settings `path_k`, `spectrum_window`, `map_tile_url` and `map_tile_attribution` ([Configuration](https://consortiumgarr.github.io/netbox-dwdm/configuration/)).

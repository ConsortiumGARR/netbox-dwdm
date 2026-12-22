# Design: site diagram, cross-connects and services

Status: agreed with the maintainer on 2026-11-30, being implemented in the phases below.
This page is the source of truth for the work; tick the checklists as phases land.

## 1. What we are building

1. A **site diagram**: a block diagram of every installed device and module in a scope
   (site, location, rack or virtual chassis), on a page of its own in the DWDM menu.
2. **Cross-connects**: the reconfigurable connections set on installed switching blocks
   (frequency slots on WSS/OXC, tributary slots on ODU switches).
3. **Services**: Optical Spectrum Service, Single-platform Spectrum Segment, Optical
   Transport Signal and Optical Digital Service, aligned with orchestrator-optical.
4. A **trace** that follows light and ODUs through all of it, used by the diagram and to
   derive each service's state.

## 2. Decisions

| # | Topic | Decision |
|---|---|---|
| 1 | Granularity | One box per installed device, module and submodule, nested to any depth; a monolithic device is one box. A module box can be expanded to show its optical blocks (as on the Optical tab), joined to the blocks of other cards. |
| 2 | Box content | Every NetBox component of the unit: interfaces, front ports, rear ports, console (server) ports, power ports/outlets, module bays. |
| 3 | Lines | NetBox cables of every kind; bay-connector joins and backplanes (chassis internal links); front ↔ rear port mappings (`dcim.PortMapping`); internal links inside expanded modules; cross-connects. |
| 4 | Cables leaving the scope | End on a label at the edge naming the far end (device, component, site/rack), linked. The far device is not drawn. |
| 5 | Selecting | Highlights the path (everything reachable through cables, port mappings, bay joins, internal links, fixed blocks and cross-connects) and opens a side panel with the object's details and a link to its NetBox page. |
| 6 | Filters | NetBox attributes: role, manufacturer, device type / module type, status, tenant, tag. |
| 7 | Filtered-out objects | Stay in place, dimmed and not clickable: the layout does not move. |
| 8 | Editing | Create cables by dragging (REST API, NetBox rules and messages); edit and delete cables; install and remove modules in bays; create cross-connects by dragging inside an expanded switching block. |
| 9 | Layout | Grouped physically (location → rack → device, a virtual chassis as one group ordered by `vc_position`, devices by U, modules by bay); inside a group, placed by signal flow. Nothing about the layout is stored. |
| 10 | Where | A page of its own in the DWDM menu with a scope picker (site / location / rack / virtual chassis) combined with the filters. |
| 11 | Default expansion | All collapsed: each device a box with its first-level modules as boxes, no components. |
| 12 | Cables between collapsed boxes | Aggregated: one line per pair of boxes with the count (`×12`); expanding splits it. |
| 13 | View state | In the URL (scope, filters, expanded boxes, selection), so a link reproduces the view. Nothing stored on the server. |
| 14 | Trace depth | Through everything, switching blocks included, following the cross-connects set on them. |
| 15 | Who writes cross-connects | The orchestrator, custom scripts and people. Last write wins **on the same cross-connect**. |
| 16 | Services | Local cross-connects are the base and enough for the trace. On top, services are stored (DB-centric). Which cross-connects serve a service is **derived** by the trace, not stored. |
| 17 | Service model | orchestrator-optical's, renamed: Optical Transport Channel → **Optical Transport Signal**, Optical Spectrum Section → **Single-platform Spectrum Segment**. Things the orchestrator stores that can be derived are not stored. |
| 18 | Overlapping cross-connects | **Refused.** Whoever writes must delete the old one first. |
| 19 | "Single-platform" | Every device a segment passes through has the same `dcim.Platform`. |
| 20 | Digital service client ends | `dcim.Interface`. |
| 21 | Interfaces and pins | A transceiver's digital pin can surface on an interface template (new `OpticalPin.interface_template`), so it works for IPoDWDM (coherent pluggable in a router), transponders with built-in line ports, and grey client pluggables. |
| 22 | Transport signal ends | `dcim.Interface`. The transceiver block and the frequency to set are derived from the pin surfacing on it. |

## 3. Data model

### 3.1 Hardware description (changed)

`OpticalPin` gains a third place to surface:

| Field | Meaning |
|---|---|
| `interface_template` | FK `dcim.InterfaceTemplate`, same hardware type. Only the digital pin of a transceiver block. |

Rules: a pin surfaces on at most one of front port / bay connector / interface
(extends the existing check constraint); only digital pins surface on an interface
(constraint); the block is a transceiver (`clean()`); one pin per interface template
(unique constraint). On an installed unit, the interface is the one created from that
template, found by `module`/`device` + name, as NetBox instantiates templates.

### 3.2 Installed units (new principle)

Cross-connects and services are the first objects about **installed units**. The design
rule "describe hardware models, never installed units" becomes: *the hardware is
described on types; only what is configured or ordered (cross-connects, services) refers to
installed units, and it never copies what the types or NetBox already record.*

An installed unit is referenced as `device` xor `module` (mirroring `device_type` xor
`module_type`): `device` for a block on the device type, `module` for a block on a module
type. A pin's type must be the unit's type.

### 3.3 Cross-connects

**OpticalCrossConnect**

| Field | |
|---|---|
| `device` / `module` | The unit, exactly one. |
| `source_pin`, `target_pin` | FK `OpticalPin`: an `in` and an `out` pin of the same WSS or OXC block of the unit's type. |
| `frequency_start`, `frequency_end` | MHz, end excluded. Required on WSS (checked against the block's grid), empty on OXC (whole fibre). |
| `description`, tags, custom fields | as every NetBox model. |

**DigitalCrossConnect**

| Field | |
|---|---|
| `device` / `module` | The unit, exactly one. |
| `source_pin`, `target_pin` | FK `OpticalPin`: two digital pins of the same ODU switch block. |
| `source_tributary_slots`, `target_tributary_slots` | `int[]`, same length, within the pin's signal (via `g709.py`) where known. |

Rules:

- Single row (check constraints): exactly one unit; two different pins; `start < end`;
  both or neither frequency; same number of slots on both sides.
- **No overlap**, enforced by Postgres `ExclusionConstraint` (needs `btree_gist`): on the
  same unit and pin, frequency ranges (`int4range(start, end)` `&&`) do not overlap, on
  the source side and on the target side. Tributary slots: checked on save under a per-unit
  `pg_advisory_xact_lock` (an exclusion constraint on arrays would need `intarray`, which
  breaks NetBox's own array queries). This is an
  exception to "multi-row rules go in `clean()`": three writers work concurrently, and
  only the database closes the race. `clean()` checks the same thing first to give a
  readable message.
- `clean()`: pins belong to the unit's type, to the same block, of the right block type,
  directions; frequencies fit the grid and both pins' passbands.

### 3.4 Services

**OpticalSpectrumService**: `name` (unique), `frequency_start`, `frequency_end` (MHz).

**SinglePlatformSpectrumSegment**: `spectrum_service` (FK), `a_front_port` + `a_position`,
`z_front_port` + `z_position` (add/drop, installed `dcim.FrontPort`). Express ports are not
stored: they are the trace from A to Z. `clean()`: positions exist; both ends on devices
with the same platform. Derived: path, platform, state.

**OpticalTransportSignal**: `name` (unique), `central_frequency` (MHz), `mode` (FK
`TransceiverMode`), `spectrum_service` (FK), `a_interface`, `z_interface` (`dcim.Interface`).
Derived: transceiver blocks (the digital pin surfacing on each interface), capacity (from
`mode.signal` via `g709.py`), carrier width (`mode.carrier_width`), state. `clean()`: both
interfaces have a transceiver behind them whose type offers `mode`; the carrier
`central ± width/2` lies inside the spectrum service and inside both transceivers' tuning
ranges.

**OpticalDigitalService**: `name` (unique), `signal` (client signal, `SignalChoices`, from
which speed and framing derive), `a_interface`, `z_interface` (`dcim.Interface`),
`transport_signals` (M2M, 1–2: two is reverse multiplexing). Derived: state.

### 3.5 Derived state

Computed by the trace on read, never stored:

| State | Meaning |
|---|---|
| complete | the trace reaches Z from A with this service's spectrum / slots |
| broken | it stops; the place where it stops is reported |
| conflicting | it reaches somewhere other than Z |

## 4. The trace (`trace.py`)

One module, pure Python over a graph loaded with a fixed number of queries per scope.

Nodes: (unit, pin) for plugin pins; NetBox components for the rest.

Edges, with how light (or an ODU) crosses them:

| Edge | From |
|---|---|
| Internal link | `InternalOpticalLink` of the unit's type. |
| Bay join | Card pin with `connector` C ↔ parent unit's pin with `module_bay_template` = the bay the card sits in + `connector` C. Recursive for submodules. |
| Faceplate | Pin on `front_port_template` + position ↔ the installed front port of that unit + position. |
| Interface | Pin on `interface_template` ↔ the installed interface. |
| Cable | NetBox cable termination; per position through the cable profile when it has one, otherwise position *n* to *n*. |
| Port mapping | `dcim.PortMapping`: front port position ↔ rear port position. |
| Fixed block | Passive blocks: every in to every out, limited by pin passbands; ODU mux by fixed slots; transceiver optical ↔ digital. |
| Switching block | Only through the cross-connects set on that unit, limited by their frequency range / slots. |

A trace carries a filter (frequency range, or ODU slots) and narrows it at every
passband. It never loops (visited set on node + filter).

Lanes name their component by model label, id and position (`["dcim.frontport", 12, 1]`).
A cable with a profile maps a lane through the profile; without one, the n-th termination of
one end meets the n-th of the other, lane to lane, and ends with different numbers of
terminations are not crossed. ODU tributary slots ride along the optical part of a trace, so
a muxponder client reaches only the matching far client.

## 5. The diagram page

- URL `plugins/netbox-dwdm/diagram/?site=…|location=…|rack=…|virtual_chassis=…&role=…&manufacturer=…&device_type=…&module_type=…&status=…&tenant=…&tag=…&expand=…&select=…`
- Server: a view renders the page; a JSON endpoint returns the graph for a scope (units,
  components, cables, mappings, bay joins, blocks/pins/links of expanded units,
  cross-connects, out-of-scope cable ends) and a trace endpoint returns a path. Both respect
  NetBox object permissions (`.restrict(user, "view")`).
- Client: `site-diagram.js`, no new dependencies, sharing drawing helpers with
  `optical-diagram.js` (factored into `diagram-common.js`).
- Editing goes through NetBox's REST API (`dcim/cables`, `dcim/modules`) and the plugin's
  (`cross-connects`); errors are shown with the API's message.

## 6. Phases and checklists

Each phase ends with migrations generated by `make migrations`, `make test` green,
`make update-query-counts`, docs, `CHANGELOG.md`.

### Phase 1: pins on interfaces

- [x] `OpticalPin.interface_template` + constraints + `clean()`
- [x] form, filterset, table, serializer, GraphQL type/filter, YAML import/export
- [x] Optical tab diagram: the interface shown under the digital pin, like a bay connector
- [x] tests (models, API, views)
- [x] `docs/hardware.md`, `docs/models/opticalpin.md`, IPoDWDM and transponder examples

### Phase 2: the trace

- [x] `trace.py`: edges of §4 without cross-connects (reads lazily, cached per type and unit; stops at switching blocks)
- [x] tests on built fixtures: monolithic devices, chassis + card + subcard, patch panel with port mappings, plain and profiled trunks, muxponder slots across the line. A virtual chassis adds nothing to the trace (its members are devices), so it is tested with the diagram's scope in phase 3.

### Phase 3: the diagram page (read-only)

- [x] view + navigation + JSON endpoint + trace endpoint
- [x] `diagram-common.js` factored out of `optical-diagram.js`
- [x] `site-diagram.js`: groups, nested boxes, components, aggregated cables, edge labels, filters (dimmed), expansion, selection + side panel + path highlight, URL state, zoom. Devices follow the light where ports say which way it crosses them.
- [x] tests (view, endpoint shapes, scopes, filters, expansion, mappings, trace endpoint, permissions); the layout code was run in Node on real data. Not checked in a browser yet.
- [x] `docs/diagram.md`

### Phase 4: cross-connects

- [x] `btree_gist` extension migration. `intarray` was tried for the digital slots and dropped: it redefines `&&` on integer arrays for every query and breaks NetBox's own `positions__overlap`. Digital overlaps are checked on save under a per-unit transaction lock instead.
- [x] `OpticalCrossConnect`, `DigitalCrossConnect` across every file listed in `CLAUDE.md` (not in global search: they have no name)
- [x] trace through switching blocks
- [x] diagram: show and create cross-connects in expanded switching blocks
- [x] tests; `docs/models/*.md`

### Phase 5: services

- [x] the four models across every file listed in `CLAUDE.md` (the segment is not in global search: it has no name)
- [x] derived state + panel on each detail page with the traced path (`services.py`); a segment's trace runs downstream only and ends at Z
- [x] diagram: highlight a service picked in the form
- [x] tests; `docs/models/*.md`; `docs/services.md`

### Phase 6: editing in the diagram

- [x] drag to create cables (NetBox's API); edit (NetBox's form, back to the diagram) and delete cables; install (NetBox's form, filled in) and remove modules
- [x] tests (the page offers exactly what the user may change)

### Phase 7: wrap-up

- [x] `CLAUDE.md`: status, the amended design rule (§3.2), new modules
- [x] `README.md`, `docs/index.md`, `mkdocs.yml` nav, `CHANGELOG.md`
- [ ] orchestrator-optical (follow-up, separate repo, not changed here): it could stop storing a section's express ports and a channel's total capacity, write services and cross-connects to NetBox, and read their state back from the plugin

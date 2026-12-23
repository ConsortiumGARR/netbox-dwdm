# Path computation

A spectrum service is stored by its ends and its band; the light is where the hardware sends it.
Path computation finds where it **can** go: the cross-connects to set on the switches (WSS, OXC)
between its two ends, so that its light arrives whole both ways and meets no other light. The
design and its stress test are in `docs/design/path-computation.md`.

## What it reads

Nothing is stored for routing. The engine follows light exactly as the
[spectrum claims](models/spectrumclaim.md) do, through every cable (with or without a profile),
patch panel, internal link, bay connector and block, and tries new cross-connects on the switches
it reaches. A route is a set of new cross-connects (and existing OXC ones to share); what it costs
in spectrum is everything its light reaches, spill included. Each candidate is checked by following
its light, both ways, against every claim already there, and the database checks again when it is
written.

## Rules

- **Fewest hops first**: a hop is a cable between two sites. Among routes of as many hops, fewer
  cross-connects. Up to `path_k` routes (see [configuration](configuration.md)) are offered.
- **Always symmetric**: the Z→A light crosses exactly the cables between sites the A→Z light crosses.
- A route may cross a site twice (two ROADMs of a site on two rings) or come back to its own node
  round a ring; a light reaching a pin twice is what is refused.
- A **WSS slot belongs to its services, guard band included**: no light goes through another
  service's WSS cross-connect, not even outside its band. An **OXC** cross-connect switches the
  whole fibre and is shared: a route through one adds the service to it.
- **Other services' light**: a new cross-connect may let in other services' light (an OXC on a
  multicast-switch drop hands every channel of its degree to the client port). The route says
  which; it is claims for them, and breaks nothing.
- On a flex-grid WSS the slot is the narrowest grid slot around the band.
- **Constraints**: sites, devices and cables to avoid; sites to cross, in order. Something avoided
  may still receive spill; it is never on the way the light arrives by.

## Spectrum

Give a **band** (and a Z→A band for a BiDi single fibre), or only a **width**: then each route
comes with the spectrum free on it (exactly the bands the full check accepts), inside
`spectrum_window`, and the band is chosen on it. Scripts can ask for the lowest band that fits
(first fit, `spectrum_assignment.first_fit`).

## In the UI

- **Optical spectrum services → Find a route**: the ends, a band or a width, constraints, then
  the candidates: sites crossed, hops, the cross-connects to set and to share, other services'
  light let in, the free spectrum. Choosing one creates the service and its cross-connects in one
  transaction.
- A spectrum service's **Re-route** button: the same, for the service with new ends, band or
  constraints, worked out as if it had none of its cross-connects (its own light counts against
  nothing). Choosing one replaces its cross-connects.
- **Optical digital services → Find a route**: the two client interfaces and the signal. The
  engine finds the line each client reaches (a mux client its line, on its fixed slots; a switch
  port every line port of its switch, through a new digital cross-connect on the lowest free
  tributary slots G.709 asks for, 1.25G each, in fours on an OTUC*n*, the same at both ends; a coherent
  pluggable in a router is its own line), then an existing transport signal between them with room, or a new one on a
  mode both transceivers have, inside a new spectrum service routed with the mode's width on the
  lowest band that fits. Each plan is written in a savepoint and offered only if the digital service
  and its transport signal are complete there. A line transceiver sends one carrier: one transport
  signal per line. A client is routed whole, over one transport signal: reverse multiplexing is
  configured by hand, with two digital cross-connects. The signal may be left empty: the one client
  signal both ends have.

## REST API

| Call | |
|---|---|
| `POST /api/plugins/dwdm/optical-spectrum-services/routes/` | Candidates for a new spectrum service: `a_front_port`, `z_front_port` (and positions), `frequency_start`/`frequency_end` (MHz) or `width` (MHz), `z_to_a_frequency_start`/`end`, `k`, `exclude_sites`, `exclude_devices`, `exclude_cables`, `waypoints`. Each candidate has `crossings`, `hops`, `sites`, `cross_connects`, `shared_cross_connects`, `other_services`, `free_spectrum`. |
| `POST /api/plugins/dwdm/optical-spectrum-services/` with `route` | The service, written with the cross-connects of a candidate's `crossings`, checked again first. A route that no longer fits is refused (400). |
| `POST /api/plugins/dwdm/optical-spectrum-services/{id}/routes/` | Candidates for re-routing a service: the same fields, what is not given is the service's. |
| `PATCH /api/plugins/dwdm/optical-spectrum-services/{id}/` with `route` | The service on another route (its cross-connects replaced), with its new band or ends. |
| `POST /api/plugins/dwdm/optical-digital-services/routes/` | Plans for a digital service: `a_interface`, `z_interface`, `signal`, `k`, constraints. Each has a `plan`. |
| `POST /api/plugins/dwdm/optical-digital-services/routes/create/` | `name`, `signal`, the interfaces and a `plan`: everything written in one transaction. |

## Scale

What a request reads grows with the length of the route, not with the network: on grids of
route-and-select ROADMs, about a hundred installed rows per hop. `manage.py dwdm_routing_bench
--size N` builds a grid and times it (on a copy of a database).

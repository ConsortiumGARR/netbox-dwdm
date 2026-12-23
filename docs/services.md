# Services

A service is what is ordered on the network. The plugin stores each one by its **ends and
parameters**, as orchestrator-optical does. Where its light goes is not entered: the database
works it out and keeps it, as [spectrum claims](models/spectrumclaim.md), on every installed pin
the light reaches, and refuses anything that would make two lights overlap in frequency on one
fibre (see `docs/design/spectrum-claims.md`).

| Service | Stored | Worked out |
|---|---|---|
| [Optical spectrum service](models/opticalspectrumservice.md) | name; A→Z band, and a Z→A band when it differs; the A and Z add/drop ports (front port and position) | its claims; the path, the platforms it crosses, the state |
| [Optical transport signal](models/opticaltransportsignal.md) | name, central frequency (and a Z→A one for BiDi optics), mode, spectrum service, A and Z interfaces | the transceivers behind the interfaces, capacity (from the mode's signal, G.709), width (from the mode), the state |
| [Optical digital service](models/opticaldigitalservice.md) | name, client signal, A and Z client interfaces | its transport signals, the state |

These follow orchestrator-optical's products, with one name changed: *Optical Transport Channel*
is **Optical Transport Signal**. A spectrum service crossing several line systems is one service:
*Optical Spectrum Sections* (one per platform) are derived, not stored.

[Optical cross-connects](models/opticalcrossconnect.md) belong to the spectrum services that use
them: they are created with the service (by whoever routes it and assigns its spectrum) and go with
the last service that uses them.

## The light

A spectrum service's light enters at its **A end** (the first port after the transceiver) on its
A→Z band and goes towards Z; it enters at its **Z end** on its Z→A band (the same band, unless set:
a single fibre needs two) and goes towards A. The database follows it pin by pin, through every
passive block, along cross-connects, cables, port mappings, internal links and bay connectors, and
stops it at the far end's `out` fibre or at a receiver. It follows again whenever the service, the
cabling, a cross-connect, a module or a type changes.

On one installed pin, **two claims never overlap**. A service whose light would meet another's (or
its own, by two ways, both directions on one fibre, or a loop) is refused, and so is any later
change (a cable, a cross-connect, a module, a type) that would make it so; the sentence says where
and with what. NetBox's pages show it as an error message; the REST API answers 409.

## State

Each service's page has a **State** panel: **Complete** or **Broken**, with what is wrong, the
devices the light goes through, the platforms they are on, **In the service viewer**, which draws
the service end to end (see [Site diagram](diagram.md#service-viewer)), and **On the site
diagram**, which opens the diagram of the first device's site with the service lit up.

| Service | Complete when |
|---|---|
| Spectrum service | Its A→Z band arrives whole at the Z end, and its Z→A band at the A end; the cross-connects on the chains by which they arrive are its own, and its own are all on them (one not on its way, or one of another service it arrives through, is named). Light that spills elsewhere (a splitter, a multicast-switch drop handing every channel of a degree to each client port) is claims and nothing more: it takes spectrum where it is, and breaks no service. Where the light does not arrive, the trace says why: a switch with no matching cross-connect, an empty bay, a missing component. |
| Transport signal | Its spectrum service is complete, and each transceiver's light (from its interface) reaches the service's end on its side. |
| Digital service | The digital walk from the A client interface, into its ODU mux or switch (a mux on its fixed slots, a switch along its cross-connects), across lines along their transport signals, reaches the Z client interface; a client split over two lines, part by part, each on the same part at Z, the parts making the whole client; and the transport signals it crosses are complete. A coherent pluggable in a router is client and line at once: the walk starts, or ends, on its line, whose mode must carry the client whole (400GE on a 400GE line). |

## Changing a band

To move a service to other spectrum, change its band: on its form, with **Re-route**, or through
the REST API. In the same transaction, what depends on the band follows it:

- **Transport signals.** A band moved as it is, its width the same, takes its carriers along, all by
  as much. Carriers that all still fit in the new band stay where they are: no laser is retuned
  without need. Each way on its own, when the Z→A band is another one.
- **WSS slots.** A slot of the service that no longer holds the band moves with it, or widens, with
  the guard band it had, on the grid. One shared with another service stays: the service's state
  says so. (Re-route sets new cross-connects instead.)

Everything is checked where it goes, and all of it is refused if one part cannot be there: a carrier
outside its laser's tuning range, a slot over another service's, light that would meet another's.
A band whose width changes never moves a carrier, so one that would leave a carrier outside is
refused: move the band first, then change its width.

A script that writes a band and its carriers itself, without the model's `save()` (`update()`, SQL),
defers the two checks first: `SET CONSTRAINTS netbox_dwdm_transport_signal_carriers,
netbox_dwdm_service_carriers DEFERRED`.

## Free spectrum

What is still free on an installed pin is its passband (unbounded where its type gives none) minus
the claims on it. It is on the pin's page (**Spectrum**), in the REST API (`free_spectrum` on
`device-or-module-optical-pins`) and in GraphQL (`free_spectrum`): what a routing and spectrum
assignment engine reads. The site diagram's side panel says what a selected port or pin carries.

## Rules

- A spectrum service runs between two different add/drop ports; each position exists on its port.
  A Z→A band has both ends or none.
- A transport signal runs between two different interfaces, each a transceiver. The A transceiver
  offers the mode; the Z one a mode with the same signal and width. Its carriers (each way) fit in
  the spectrum service's band that way, in both transceivers' tuning ranges (on the 6.25 GHz grid
  for a flex-grid laser), and apart from the carriers of the service's other transport signals (the database
  checks this too, under a lock on the service).
- A digital service runs between two client interfaces of its signal (left empty: the one client
  signal both have): the interface's type in NetBox names it, or a transceiver's modes, or its mux. A router port with a coherent pluggable is a
  client interface too; one with a grey pluggable is not: the service ends on the transponder's port
  it is cabled to. Its transport signals are the ones its walk
  crosses: one, or two when the client is split over two lines (reverse multiplexing).
- A spectrum service with transport signals on it cannot be deleted; a front port or interface
  that is the end of a service cannot be deleted either.

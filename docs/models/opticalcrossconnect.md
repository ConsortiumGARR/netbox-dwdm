# Optical cross-connects

Light switched from an `in` pin to an `out` pin of a WSS or an OXC on one installed unit. The
pins are those the unit's type describes; the cross-connect is what is set on this one unit.
See [Site diagram](../diagram.md) for how a trace follows it.

| Field | Meaning |
|---|---|
| Device / Module | The installed unit (exactly one): the device for a block of its device type, the module for a block of its module type. |
| From | An `in` pin of a WSS or OXC block of the unit's type. |
| To | An `out` pin of the same block. |
| Spectrum services | The spectrum services that use it, at least one: a WSS slot has one in practice, an OXC carries many. |
| Frequency start / end | THz in the UI, forms and imports, to the MHz; whole MHz in the database, the REST API and GraphQL; the end not included. Required on a WSS, empty on an OXC (it switches the whole fibre). On a flex-grid WSS, the slot is on the ITU-T G.694.1 grid: its centre is 193.1 THz + n × 6.25 GHz and its width m × 12.5 GHz. Inside the passband of both pins, when they have one. |
| Description | Free text. |

## Rules

- A cross-connect **belongs to the spectrum services that use it**. It is created with them (the
  routing and spectrum assignment that creates a service creates its cross-connects), never on its
  own: one left without a service at commit is refused. When its last service goes, it goes too;
  an OXC cross-connect another service still uses stays. The site diagram no longer creates
  optical cross-connects by dragging.
- The cross-connects on one pin of one unit never overlap in spectrum. An OXC cross-connect
  takes the whole fibre, so it overlaps any other on its pins. A cross-connect that would
  overlap is **refused**: delete the old one first. PostgreSQL checks this (an exclusion
  constraint, with the `btree_gist` extension), so writers working at the same time cannot get
  round it.
- **A WSS slot belongs to its services, guard band included.** No light goes through a WSS
  cross-connect that does not belong to its service, on its way or as spill, not even in the
  part of the slot outside the service's band; and a new WSS slot is refused if it would let in
  another service's light. The database checks it: at once for a cross-connect that already has
  its services, at commit for a new one. A slot shared by two services must say so (both among
  its spectrum services). An OXC cross-connect has no slot: it switches the whole fibre, and any
  light on it goes through.
- Several writers (the orchestrator, scripts, people) may change the same cross-connect: the
  last change wins, and NetBox's change log keeps each one.

## Retuning and cloning

- **Bulk edit** sets one frequency slot on all the selected cross-connects, for example to move
  a channel on every ROADM it goes through. The rules above apply to each one; if any is
  refused, none changes.
- **Clone** (on a cross-connect's page, or the copy button next to the pencil in the list) opens
  a new cross-connect on the same unit with the same slot and description: choose its in and out
  pins.

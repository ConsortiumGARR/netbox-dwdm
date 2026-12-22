# Spectrum claims

`SpectrumClaim`: where a spectrum service's light is. One [installed pin](deviceormoduleopticalpin.md)
and the part of the service's band that reaches it. They exist so that **two lights can never
overlap in frequency on the same fibre**, however the hardware is built: switches, splitters,
combiners, couplers, muxes, circulators, in any combination.

**Nobody writes them.** The database puts them down and keeps them right. They have no pages of
their own: what they say is shown where people look for it, as the light on an installed pin, port
or interface (its **Spectrum** panel), what a port selected on the [site diagram](../diagram.md)
carries, and a spectrum service's state. They are read through the REST API (`spectrum-claims`,
read only) and GraphQL (`netbox_dwdm_spectrum_claim(_list)`).

| Field | Meaning |
|---|---|
| Pin | The installed pin (a fibre of a port position, or a pin of a unit's type). |
| Frequency start / end | The part of the band that gets there, MHz (narrowed by passbands and cross-connect slots on the way). |
| Spectrum service | Whose light it is. |
| A→Z | The light entering at the service's A end; otherwise the Z→A light. |
| Root | Where the light enters: the service's end. |
| Heading | On a BiDi pin only: whether the light is going in (deeper into the unit or block) or out. |
| Parent | The claim the light came from. |
| Via | What it crossed to get here: a cable, a port mapping, an internal link, a cross-connect, a bay connector (the module). Empty through a passive block. |

## How the light goes

From a service's A end (its `in` fibre) on its A→Z band, and from its Z end on its Z→A band,
the database follows the light pin by pin: along cables (with or without a profile), patch
panels' port mappings, internal links, bay connectors, through every out pin of a passive block
(narrowed by the pins' passbands; through a common port, see [Describing hardware](../hardware.md)),
through switches along their cross-connects (narrowed by the slot). It stops at the far end's
`out` fibre, at a receiver, or where nothing goes on.

It follows again whenever something changes: a service's band or ends, a cable or its profile, a
port mapping, a cross-connect, a module installed, a type's pins, links or blocks. Removing
anything removes the claims that crossed it and all below them.

## The rule

On one pin, **two claims never overlap**: PostgreSQL refuses it (an exclusion constraint), so no
writer, and no two writers at once, can get round it. The write that would cause it is refused
with a sentence, for example:

> 193.1–193.15 THz on ROADM-1 1/3 out already carries S-42; S-77 cannot use it.

> 193.1–193.15 THz of S-42 reaches ROADM-1 COMB.OUT out twice (by two ways, both directions on one fibre, or in a loop).

NetBox's pages show it as an error message, the REST API answers 409.

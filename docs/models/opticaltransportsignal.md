# Optical transport signals

A carrier between two coherent transceivers, inside a spectrum service. Its ends are the
transceivers' interfaces: a router port with a coherent pluggable,
or a transponder's line port. See [Services](../services.md).

| Field | Meaning |
|---|---|
| Name | Unique. |
| Spectrum service | The band the carrier is in. |
| Mode | A mode of the A end's transceiver: its signal gives the capacity (G.709), its carrier width the spectrum taken. |
| Central frequency | THz in the UI, forms and imports, to the MHz; whole MHz in the database, the REST API and GraphQL. |
| Z→A central frequency | Only for BiDi optics: the frequency the Z end sends on, when it is not the A end's. Its carrier must fit in the spectrum service's Z→A band. |
| A / Z interface | The ends. |
| Description | Free text. |

The carriers of a spectrum service's transport signals, each way, never overlap, and each fits in
the service's band that way: PostgreSQL checks it, under a lock on the service. To retune a signal
beyond its band, move the [band](../services.md#changing-a-band): the signal follows.

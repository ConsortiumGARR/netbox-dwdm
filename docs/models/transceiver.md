# Transceivers

Where a signal becomes light: an interface of a device type or module type. Describe the coherent
lines; a grey Ethernet port needs none, its type in NetBox names its signal. See
[Describing hardware](../hardware.md#transceivers).

| Field | Meaning |
|---|---|
| Interface | The interface template it is: `{module}` on a pluggable, or a built-in port. One transceiver per interface. Its hardware type is the interface's. |
| Grid | The frequencies the laser takes: *free*, or *ITU-T G.694.1 flex-grid* (a transport signal's centre is then on the 6.25 GHz grid). Empty on a grey transceiver. |
| Tuning range start / end | THz in the UI, forms and imports; whole MHz in the database, the REST API and GraphQL; the end not included. A laser that tunes has a grid. |
| Description | Free text. |

Its page lists its [modes](transceivermode.md). Its light is the interface's: what NetBox cables to
the interface, or the type's pins on it.

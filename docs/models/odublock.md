# ODU blocks

An ODU mux or an ODU switch of a device type or module type: where client signals go inside a
transponder. See [Describing hardware](../hardware.md#odu-muxes-and-switches).

| Field | Meaning |
|---|---|
| Device type / Module type | The hardware type it belongs to (exactly one). |
| Name | Unique within the hardware type, for example `MUX1`. |
| Kind | *ODU mux (fixed)* or *ODU switch*. |
| Line interface / Line module bay | A mux's line: a built-in line transceiver's interface, or the cage of a line pluggable. Exactly one on a mux; none on a switch. |
| Client signal | What each client of a mux carries, for example 100GE. A mux only. Left empty, it is filled in with the one signal its client interfaces have; cages have none, so give it. |
| Interfaces / Module bays | A mux's clients, or a switch's ports: built-in interfaces, and cages (or slots) for what is installed in them. |
| Description | Free text. |

A mux's clients take the line's tributary slots (1.25G each) in the natural order of their names,
as many as G.709 says the client signal takes in the line's mode: the block's page shows them for
each line signal, for example `81-160 (100G)` for the second 100GE at OTUC2. Nothing about slots is stored. A port is in one ODU block of its type at most.

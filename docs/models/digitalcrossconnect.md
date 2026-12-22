# Digital cross-connects

An ODU switched between two installed interfaces of one ODU switch: the only part of the digital
layer that is configured rather than worked out (an ODU mux has none, its slots are fixed). See
[Describing hardware](../hardware.md#odu-muxes-and-switches). Cross-connects work both ways.

| Field | Meaning |
|---|---|
| A interface / Z interface | Two installed interfaces whose transceivers are ports of the same ODU switch on one unit. |
| A slots / Z slots | Tributary slots of 1.25G, on every interface. On a line: those the ODU takes, for example `1-80` for a 100GE. On a client: empty for its whole signal, or the part of it on this line (reverse multiplexing). Pages show them with their rate: `1-80 (100G)`. |
| Description | Free text. |

The switch and the unit it is on are worked out from the interfaces: nothing about them is stored.

## Rules

- A slot is 1.25G everywhere (see [the design](../design/tributary-slots.md)). A line offers 80
  per 100G: an OTU4 1-80, an OTUC*n* 1-80*n*. On an OTUC*n* line slots go in fours, G.709's 5G
  slots: a range starts at 4*k*+1 and takes whole fours (1-8, 41-48…).
- A client to a line: as many line slots as G.709 says the client's ODU takes in the line's (80
  for a 100GE in an ODUC*n*, 8 for a 10GE, 31 for a 40GE in an ODU4 and 32 in an ODUC*n*), within
  the line's capacity: the mode of its transport signal, or its transceiver's largest. Whole to
  whole when both signals are carried in the same ODU (a 100GE onto an OTU4 line). Line to line (an
  ODU passed through, a regenerator): as many slots on each side.
- A part of a client to a line (**reverse multiplexing**): a client's own slots are numbered the
  same way, by its size in an ODUC*n* (100GE 1-80, 400GE 1-320); each part goes onto a line's
  slots, as many on each side. A 400GE over two 200G lines is two cross-connects: `1-160` onto L1
  `1-160`, `161-320` onto L2 `1-160`, and the same at the far end. A part goes onto a line, never
  onto another client.
- A slot of an interface is used once, and a whole side uses its interface alone. An overlapping
  cross-connect is **refused**: delete the old one first. Saving takes a transaction lock on the
  switch's unit and checks again, so writers working at the same time cannot get round it.

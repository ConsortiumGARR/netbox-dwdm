# Transceiver modes

An operating mode a transceiver supports: the modem of a coherent line (a grey Ethernet port needs none: its
type in NetBox names its signal). See [Describing hardware](../hardware.md#transceivers).

| Field | Meaning |
|---|---|
| Transceiver | The transceiver. |
| Name | The vendor's name for the mode, for example `400G-16QAM`. |
| Signal | What the transceiver sends and receives: an Ethernet client (1GE … 800GE, 1.6TE) or an OTN signal (OTU2 … OTUCn), shown with its rate: *OTUC4 (400G)*. For a line, its capacity. |
| Carrier width | MHz of spectrum the carrier takes. Coherent line modes only: a transceiver with one is a line. |
| Description | Free text. |

The **G.709** column is worked out from the signal, never stored: for example OTUC2
*carries ODUC2: 200G, 160 tributary slots of 1.25G, in fours*, and 100GE is *carried in ODU4*.

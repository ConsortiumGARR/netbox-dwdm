# Optical digital services

A client signal carried between two client interfaces. See [Services](../services.md).

| Field | Meaning |
|---|---|
| Name | Unique. |
| Signal | The client signal, for example 100GE: its speed and framing. Left empty, it is the one client signal both ends have. |
| A / Z interface | The client interfaces, each a transceiver with a mode of the service's signal: a transponder's client port, or a router port with a coherent pluggable (client and line at once). |
| Description | Free text. |

Its **transport signals** are worked out, never stored: the ones the digital walk from its A client
crosses (a mux on its fixed slots, a switch along its cross-connects), one, or two when the client
is split over two lines (reverse multiplexing: see [Digital cross-connects](digitalcrossconnect.md)).
The page lists them; the REST API and GraphQL give them read-only (`transport_signals`), and a
transport signal's `digital_services` the other way.

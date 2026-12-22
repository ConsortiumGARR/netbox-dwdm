# Design: tributary slots of 1.25G, and digital services worked out

Status: agreed with the maintainer on 2026-12-15. It changes decisions 6 and 7 of
`digital-layer.md` and decision 8's "one or two transport signals".

## 1. Why

A tributary slot meant 1.25G on an OTU4 line and 5G on an OTUCn line, and nothing on a page, in
the REST API or in GraphQL said which: slot 21 was another amount of capacity on each line.
Reverse multiplexing was declared (a digital service with two transport signals) but could not be
configured: a client's side of a cross-connect was always its whole signal, and a whole side uses
its interface alone. And a digital service stored its transport signals, while its state already
worked them out from the walk: a copy that could disagree.

## 2. Decisions

| # | Topic | Decision |
|---|---|---|
| 1 | One slot, 1.25G | Every tributary slot is 1.25G, on every interface. A line offers 80 per 100G: an OTU4 1–80, an OTUC*n* 1–80*n*. On an OTUC*n* line slots go in fours, G.709's 5G slots: 1–4, 5–8… (a range starts at 4*k*+1 and takes whole fours). What a client takes is G.709's, counted in 1.25G: 8 for a 10GE in an ODU4 or an ODUC*n*, 31 for a 40GE in an ODU4 and 32 in an ODUC*n*, 80 for a 100GE in an ODUC*n*, 320 for a 400GE. Pages show slots as runs with their rate: `1-80 (100G)`. |
| 2 | A client has slots too | A client's own slots are numbered the same way, by its size in an ODUC*n*: 100GE 1–80, 400GE 1–320, 10GE 1–8. A cross-connect side on a client gives none (the whole signal) or a part of it. Reverse multiplexing is two cross-connects, each a part of the client onto a line's slots, as many on each side (400GE 1–160 onto L1 1–160, 161–320 onto L2 1–160). A part of a client goes onto a line; parts of a client never overlap; a client given whole is in one cross-connect. G.709 itself has no such split (dual-carrier transponders and routers do it): the model says how much of each line a client uses. |
| 3 | Line capacity is the mode | The mode of a line transceiver names its signal once, in the hardware description (OTUC4); a transport signal takes the mode. Choice labels carry the rate (`OTUC4 (400G)`) and a mode's summary the slots (`carries ODUC4: 400G, 320 tributary slots of 1.25G`). Nothing new to enter. |
| 4 | Client signal from the transceivers | A digital service's signal may be left empty: it is the one client signal the transceivers at both ends have (a QSFP28 LR4 has only 100GE). When they have several, people choose. Not from the interface's speed or the module's data rate: NetBox has no speed on interface templates, a data rate is free text on modules only, and neither says G.709's mapping. |
| 5 | Transport signals worked out | A digital service has no stored transport signals: they are the ones its walk crosses, from its A client, part by part (`digital.py`). A transport signal's digital services are the services whose walk crosses it. REST API and GraphQL show both, read-only; the filters work them out. A service is complete when every part of its A client reaches Z on the same part, the parts make the whole client, and its transport signals are complete. |
| 6 | Routing | The route finder takes the lowest free slots of a line, in fours on an OTUC*n*. It routes a client whole, over one transport signal; reverse multiplexing is configured with two cross-connects. |
| 7 | Existing data | A migration turns the slots of every cross-connect side on an OTUC*n* line (its transport signal's mode, or its transceiver's modes when it has none) into fours: slot *s* becomes 4*s*−3 … 4*s*. The stored transport signals of digital services are dropped. |

## 3. Checklist

- [x] `g709.py`: slots of 1.25G (`line_slots`, `step`, `slots_in`, `client_slots`), rates in labels.
- [x] `digital.py`: mux slots, cross-connect rules (parts of clients, fours), the walk by parts, a
      service's transport signals and a transport signal's services.
- [x] Models: no `OpticalDigitalService.transport_signals` field, an optional signal, the data
      migration; forms, import, API, GraphQL, filters, tables, panels.
- [x] Route finder: lowest free slots in fours.
- [x] Site diagram: slots in labels; the cross-connect prompt.
- [x] Docs: models, services, hardware, routing.
- [x] Tests.

# Design: transceivers and the digital layer, from first principles

Status: agreed with the maintainer on 2026-12-09 ("everything, from first principles, made
incredibly simple"); implemented on branch `digital-layer`. It replaces the transceiver blocks,
the digital pins and the ODU blocks of `hardware.md`. Slots of 1.25G everywhere, reverse
multiplexing and worked-out transport signals of digital services: `tributary-slots.md`, which
changes decisions 6, 7 and 8 below.

## 1. Why

Describing a transponder card (two CFP2 cages for coherent lines, four QSFP28 cages for 100GE
clients, a fixed mux per line) took blocks, pins, bay connectors whose names had to match on both
sides, and an exception for a pluggable's digital pin (on its interface *and* its bay connector). A
coherent line was a front port and an interface at once. And the OTN rules were not kept: fixed
tributary slots stored on a mux's pins did not follow the line's mode, a 100GE in an OTU4 took one
slot of eighty, ODUflex was never sized, a digital cross-connect's slots were not checked against
G.709.

The optical layer needs blocks and pins: light goes through the hardware fibre by fibre, and the
spectrum claims are rows on those fibres. The digital layer does not. Inside a transponder,
three facts are all there is:

1. **Where a signal becomes light**: a transceiver, on an interface, with its modes (the modem)
   and its tuning range (the laser).
2. **Where the client signals go**: into a line by fixed positions (an ODU mux), or wherever a
   cross-connect puts them (an ODU switch).
3. **What G.709 says**: which ODU carries a client, how many tributary slots it takes in a line.

So the digital layer is described with those facts, on NetBox's device types, module types,
interface templates and module bay templates, and nothing else.

## 2. Decisions

| # | Topic | Decision |
|---|---|---|
| 1 | A transceiver is an interface | `Transceiver`: one per interface template (of a device type or module type): its grid, its tuning range, its modes. A pluggable is a module type with an interface `{module}` and a transceiver on it; a built-in port is an interface of the type with a transceiver on it. No block, no pins, no front port. Its light is the interface's: the cable on the interface (to an add/drop port, a patch panel, a router port), or the type's optical pins on the interface, when the type has optics between the transceiver and its faceplate. |
| 2 | Modes | `TransceiverMode` belongs to a transceiver: its signal (100GE, OTU4, OTUC2…) and, for a coherent line, its carrier width. Capacity comes from the signal (G.709). A transceiver with a carrier width in a mode is a line: a transport signal can end on it. |
| 3 | ODU mux and ODU switch | `OduBlock`, on a device type or module type, of kind *mux* or *switch*. Its ports are the type's interface templates (built-in ports) and module bay templates (cages: the transceiver of the module installed there). A mux has one line port, client ports, and the client signal; a switch has ports. |
| 2b | A grey port is NetBox's | Nobody says twice what NetBox knows. An interface with no transceiver described has the signal its NetBox type names (400GBASE-SR4: 400GE; `signal_of_type`), read from the installed interface when it is needed, never copied. A mux names its built-in clients' (NetBox channels included). A transceiver described wins: a line, an OTU*n* client, a multi-rate port. Management ports and split ports (with channels) name nothing. A mux's client signal left empty is filled in from its client interfaces when it is saved. |
| 4 | A mux's slots are derived | Client k of a mux, in the natural order of the client ports' names, takes the k-th group of `slots_needed(client ODU, line ODU)` tributary slots of the line, the line ODU being the one of the mode its transport signal runs in. When the client's ODU is the line's (100GE in OTU4), the mux has one client and it takes the whole line. A client that does not fit (the second 100GE on a 100G OTUC1 line) is not carried. Nothing about slots is stored on a mux, and a mux has no cross-connects: there is nothing to configure. |
| 5 | A bay reaches the transceivers in it | A bay port reaches the transceivers of the module installed in the bay, and of the modules installed in that module, except those a block of a module below already has as ports. A mux's port reaches exactly one transceiver. The nearest block wins: so a chassis with an ODU fabric is a switch on the chassis with its slots as ports, and a sled with its own switch keeps its cages. No bay connector names. |
| 6 | Digital cross-connects | Only on ODU switches, and only what is reconfigurable: an ODU between two installed interfaces of one switch, with the line's tributary slots on a line side and none (the whole signal) on a client side. Whole to whole when the two signals are carried in the same ODU. The switch and the unit are derived from the interfaces. Checked by G.709: as many slots as the client's ODU takes in the line's, within the line's capacity (its transport signal's mode, or its largest mode), never twice on an interface. |
| 7 | G.709 | ODU4: 80 slots of 1.25G; ODUCn: 20n of 5G. ODU0 1/1, ODU1 2/1, ODU2 and ODU2e 8/2, ODU3 31/8, ODU4 –/20 (in ODU4 / in ODUCn). ODUflex in ODUCn: 25GE 5, 200GE 40, 400GE 80, 800GE 154 (G.709 Table 7-9). 1.6TE has no mapping yet (Amendment 4, 07/2025): it only goes whole on a 1.6TE line. A client in the line's own ODU (100GE or OTU4 in an OTU4 line) takes the whole line. |
| 8 | Services | Unchanged in shape. A transport signal runs between two line interfaces: both transceivers have its mode, its carrier is in both tuning ranges (and on the 6.25 GHz grid on a flex-grid one), its spectrum service starts at the first optical port after each. A digital service runs between two client interfaces that have its signal (decision 2b). Its state is the digital walk (§4): from A, through blocks and transport signals, to Z. |
| 9 | Optical pins are optical | Pins lose their layer, their tributary slots and every digital rule; block types lose transceiver, ODU mux and ODU switch. An optical pin can still be on an interface: the fibre between the type's optics and the transceiver on that interface. |
| 10 | Diagrams | The Optical Internals diagram and the site diagram draw an ODU block as a box joined to the pads of its ports (an interface pad, or a bay's pad), and a transceiver on its interface pad. On the site diagram an installed pluggable sits in its bay's pad (its cage), facing out of the unit. Dragging between two ports of an ODU switch on the site diagram adds a digital cross-connect. |
| 11 | Existing data | A migration turns each transceiver block whose digital pin is on an interface into a transceiver on that interface, with its modes and the tuning range of its optical pins; transport signals keep their modes. ODU blocks and digital cross-connects are deleted (they cannot be turned into ports reliably): describe them again with the new forms. |

## 3. Describing hardware

| What | How |
|---|---|
| A coherent pluggable (ZR+, CFP2-DCO) | Module type with interface `{module}`; a transceiver on it: flex-grid, tuning range, its modes (`400G 16QAM`: OTUC4 or 400GE, 75 GHz). |
| A grey pluggable (QSFP28 LR4) | NetBox only: a module type with interface `{module}` of type 100GBASE-LR4. |
| A router (IPoDWDM) | NetBox only: a device type with module bays. The pluggable's interface is the router port, client and line at once. |
| A pluggable with channels (2x100GE on one carrier) | Module type with interface `{module}` (the line) and NetBox channel interfaces `{module}:0`, `{module}:1` (the clients), a transceiver on the line; an ODU mux between them. |
| A modular transponder (a card with pluggable lines) | The chassis: NetBox only (slots). The card: module bays for the cages; one ODU mux per line: line = the CFP2 bay, clients = the QSFP28 bays, client signal 100GE. |
| A switchponder (a card with embedded lines) | The card: interfaces with built-in line transceivers, bays for the clients; one ODU switch with all of them as ports. |
| A monolithic transponder | A device type with its line and client interfaces, a transceiver on each line, a mux or a switch with the interfaces as ports. |
| An OTN switch with a fabric | A switch on the chassis with its slots as ports: every transceiver of the cards and their pluggables. |

Not covered: a grey breakout pluggable in a mux's client cage (a mux port reaches one transceiver),
several carriers on one interface, multi-stage multiplexing (ODU0 in ODU2 in ODU4), FlexO groups.

## 4. The digital walk

From an installed interface and what it carries (the whole signal, or tributary slots of a line):

1. **Into its block**: the nearest ODU block that has the transceiver as a port (decision 5).
   - A mux, from a client: the line, on that client's slots (decision 4); from the line, on
     slots: the client whose slots they are.
   - A switch: along each digital cross-connect on this interface whose side matches: to its
     other interface, on its other side.
   - No block: the interface is where the signal ends. A walk that starts there goes straight across
     the line, when it is one: a coherent pluggable in a router is client and line at once. Its
     transport signal's mode must then carry the service's client whole (the service's state says so).
2. **Across a line**: from a line interface, on slots, along each transport signal that ends on
   it, to its other end, on the same slots.
3. **Out**: an interface reached from a block that is not a line is a client: the walk ends
   there.

A digital service is complete when the walk from A reaches Z. Where it stops it says why: an empty
bay, a client that does not fit the line's mode, a line with no transport signal, a switch with no
matching cross-connect. Routing a digital service (`routing_digital.py`) walks the same way, and
at a switch tries a new cross-connect to each line port, on the lowest free slots G.709 asks for.

## 5. Checklist

- [x] Design (this file).
- [x] G.709: whole-line clients, ODUflex in ODUCn, 200GE.
- [x] Models: `Transceiver`, `TransceiverMode.transceiver`, `OduBlock`, `DigitalCrossConnect` on
      interfaces; pins and blocks optical only; migrations, conversion, SQL without `layer`.
- [x] `digital.py`: transceivers, blocks and ports of installed units, mux slots, the walk.
- [x] Services: transport signal and digital service checks and state from `digital.py`; trace
      optical only.
- [x] Routing of digital services on the new model.
- [x] UI and APIs: forms, tables, filtersets, REST, GraphQL, views, panels, navigation, search.
- [x] Diagrams: Optical Internals and site diagram.
- [x] Tests.
- [x] Docs (`hardware.md`, `services.md`, models, changelog) and the seed (a card
      with pluggable lines and one with embedded lines).

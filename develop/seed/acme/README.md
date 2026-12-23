# Acme example hardware

A made-up line system, transponders and a router, to try the plugin and to copy from. None of it
is a product: it is textbook optics with invented names and sizes.

Import the files in this order, each with the page's **Import** button (YAML):

| File | What | Import page |
|---|---|---|
| `1-manufacturers.yaml` | Acme | Devices → Manufacturers |
| `2-device-types.yaml` | 4 device types | Devices → Device Types |
| `3-module-types.yaml` | 11 module types | Devices → Module Types |
| `4-optical-blocks.yaml` | 8 blocks | DWDM → Blocks |
| `5-optical-pins.yaml` | their 90 pins | DWDM → Device/module type pins |
| `6-internal-optical-links.yaml` | their 4 internal links | DWDM → Internal links |
| `7-transceivers.yaml` | 4 transceivers, the coherent lines | DWDM → Transceivers |
| `8-transceiver-modes.yaml` | their 10 modes | DWDM → Transceiver modes |
| `9-odu-blocks.yaml` | 3 ODU blocks | DWDM → ODU muxes and switches |

`optical_layouts.py` then loads the diagrams people arranged (`optical-layouts.yaml`), so that the
**Optical Internals** tabs look the same everywhere. It also writes there the ones you save.

Then `example_network.py` builds a ring of three sites with it, placed on the network map at Milan, Rome and Venice, and three services, and
`site_views.py` loads the arranged site diagrams (`site-views.yaml`), to pick in **Saved view**.
How to run each script is at its top.

## Hardware

| Chassis | Slots | Cards |
|---|---|---|
| Modular Line System Chassis | 1 to 8, controller in 9 | ROADM degree 1x20 twinWSS, OLS CTRL card |
| Modular Line System Passive Shelf | 1 to 6 | Splitter-combiner card, Shuffle Panel |
| Modular Transponder Chassis | 1 to 4, controller in 5 | Transponder card with embedded lines, Transponder card with pluggable lines, TRX CTRL card |
| Router with QSFP-DD cages | none, four cages | |

- **ROADM degree 1x20 twinWSS**: an add WSS and a drop WSS, one amplifier each way. Its 20 WSS
  ports are on five MPO connectors, four on each.
- **Splitter-combiner card**: colorless, directionless add/drop. Its 16 ports each reach four
  degrees, one per position of its MPO; the WSS of the degrees choose.
- **Shuffle Panel**: eight MPO connectors in two banks. Position *n* of MPO *m* meets position *m* of
  MPO 4 + *n*, so each connector of a bank reaches all four of the other.
- **Transponder card with embedded lines**: two coherent lines built in, 16 QSFP28/QSFP-DD client
  cages, and an ODU switch between them.
- **Transponder card with pluggable lines**: two CFP2 line cages, four QSFP28 client cages, and an ODU
  mux per line (clients 1 and 2 on line 1, 3 and 4 on line 2).
- **Pluggables**: CFP2-DCO 200G, QSFP-DD 400G ZR+, QSFP-DD 400G SR4, QSFP28 100G LR4. The last two are
  grey: the types of their interfaces (400GBASE-SR4, 100GBASE-LR4) say all there is.

## Port names

Every port is `NAME chassis/slot/port`: `LINE 1/2/1`, `SYS 1/2/5`, `ADD-DROP 101/1/16`,
`TRIB 1/1/16`. A router has no slots: its ports are in slot 0, `ETH 1/0/1`.

- A chassis gives its slots the position `{vc_position:1}/<slot>`, so a card's `{module}` is
  `<chassis>/<slot>`, and its ports are named `LINE {module}/1`. A cage has the port's whole name as
  its position (`TRIB {module}/1`), which the pluggable's interface `{module}` takes.
- The chassis number is the position in the virtual chassis, 1 for a device in none. Passive shelves
  count from 101, to tell them from the chassis they serve: `{vc_position:101}`.
- NetBox names the ports when it makes them. Put a device in its virtual chassis when you create it:
  its ports are not renamed if it joins one later.

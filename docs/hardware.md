# Describing hardware

The plugin describes what a piece of optical hardware can do, once per hardware *model*.
You add the description to a NetBox **device type** (a chassis, an amplifier shelf, a
pizza-box ROADM) or **module type** (a card, a pluggable). Every installed unit of that
model then shares it.

Nothing is described per installed unit. The units are joined by what NetBox already
records:

- a **cable** between two front ports joins the pins on those ports;
- a **card installed in a module bay** joins its bay-connector pins to the pins the chassis
  has on that bay.

So a backplane is described once, on the chassis type, exactly as the vendor built it.

A pin on a port of the type is on the port NetBox made from that port's template on each
installed unit. NetBox does not record which template a port came from, so the plugin finds it
by the template's name (`{module}` resolved). You may rename the ports of an installed unit (to
the names the equipment itself uses, for example): a port no template's name finds is matched
to the template no port's name finds, in the order NetBox created them, among the ports of the
same type and number of positions. A port added by hand, with no template left for it, is not
on any pin.

## Two parts: the optics and the digital layer

Light goes through the hardware fibre by fibre, and the plugin follows it pin by pin (the spectrum
claims are rows on those pins). The digital layer has no fibres: inside a transponder there is only
where a signal becomes light and where the client signals go. So the two are described differently.

| Object | What it is |
|---|---|
| **Block** | An optical stage: an amplifier, a mux, a WSS… Its *type* says what it does to the light. |
| **Pin** | One fibre end of a block, or of the hardware type itself. |
| **Internal link** | A fixed fibre between two pins of the same hardware type. |
| **Transceiver** | An interface where a signal becomes light: a pluggable's `{module}`, or a built-in port. |
| **Transceiver mode** | An operating mode a transceiver supports, such as *400G 16QAM*. |
| **ODU block** | An ODU mux or an ODU switch, with the type's interfaces and module bays as its ports. |

Transceivers and ODU blocks are described on NetBox's own interface templates and module bay
templates: no pins, no connectors. A pluggable is a module type with an interface `{module}` and a
transceiver on it; a transponder card is a module type with module bays (its cages) and an ODU mux
or switch. Installing them is all it takes: the plugin works out the rest (see
[Transceivers and ODU blocks](#transceivers-and-odu-blocks)).

You find all of them on the **Optical Internals** tab of a device type or module type, and under the
**DWDM** menu.

The Optical Internals tab opens with a **diagram** of the hardware type, drawn like a cell of an
integrated circuit. The type is a rectangle; its **front ports, rear ports, interfaces and bay
connectors** are pads just inside the rectangle's border (all those of a side as deep as the deepest), and its **blocks** sit inside them. The cell grows
and shrinks around what is inside it. Each block is a box with its pins on its edges. Each pad shows, for each
position, its **Rx** and its **Tx** side by side, each an arrow of the light across the border:
Rx points into the type, Tx out of it (on the left border `>` is Rx and `<` Tx, on the right the
reverse; on the top `∨` is Rx, on the bottom `∧`). Its **Rx/Tx** (`<>`) is where a BiDi pin makes
the position a single fibre. An interface with a transceiver also shows it (a diamond, *Transceiver*), and a
module bay an ODU block has as a port is a pad of its own (a diamond, *Cage*). An ODU block is a box
with a pin on each of its ports, joined to the port's pad. A pin of the type itself is drawn on its
Rx or Tx; a block's pin on a port is joined to it by a dotted line. A dashed glyph is free.

It works like draw.io: **click selects, double-click opens** the object.

- Each kind of block has its own symbol, drawn the way the light goes through it (from the side
  most of its in pins are on): an **amplifier** is a triangle, a **mux** (and an ODU mux) a
  trapezoid narrowing towards its out side, a **demux** one widening, a **splitter** and a
  **combiner** are cut on their single side, a **filter** is an ellipse, a **VOA** a box with an
  arrow across it and an **OXC** a box with its corners cut. Their name and type are above the
  symbol, and a short lead joins each pin on the box to the outline. WSS and ODU blocks are plain
  boxes with their name inside. A block is always wide enough for its name,
  its type (written short: *WSS*, *VOA*) and the names of its pins.
- The canvas moves and zooms as the site diagram's does ([Moving around](diagram.md#moving-around)):
  drag the background, the wheel scrolls, **Ctrl + wheel** (⌘ + wheel, or a pinch) zooms about
  the pointer, the buttons bottom left zoom and fit, and a map of the whole sits bottom right
  while not everything is in view. Its keys work while the pointer is over the canvas; **?** (or
  the button at the end of the bar) lists them.
- **Drag a block** to move it inside the cell. What you drag snaps to the grid of dots behind the
  diagram, every 20 px (bolder every fifth), as on the site diagram: a block's corner, a pad's
  start along the border, a pin along its block, a line's waypoint.
- **Shift-click** (or Ctrl- / ⌘-click) blocks to pick several. The buttons that appear above the
  diagram align them (left, centre, right, top, middle, bottom) or distribute them evenly,
  vertically or horizontally, at least a block gap apart. Dragging one moves them all; **Esc** or
  a click elsewhere lets them go.
- **Drag a pad** to slide it along the cell's border, onto any side.
- **Drag a block's pin** to slide it along any side of its block; lines leave it perpendicular
  to that side.
- **Hover a pin** to show its arrow, and drag the arrow to another pin to create an internal
  link, or onto a free glyph to put the pin on that port position. Both are checked by the
  same rules as the forms, and refused with their message. An ODU block's pins are its ports:
  edit the block to change them.
- **Select a line** to edit its route: drag a square waypoint to move it, double-click it to
  remove it, and drag the dot in the middle of a run to add one. **Reset route** goes back to
  the automatic route.

The starting point is laid out automatically with [ELK](https://eclipse.dev/elk/)'s layered
algorithm. Blocks go in columns in the order the light goes. Each pad goes on the side of the
cell nearest to where its light passes (an unlinked one on the left for a front port or
interface, on the right otherwise). Each block's pin faces what it is linked to (the side of
the cell its pad is on, or the other block), in the same order, so lines run side by side; an
unlinked pin goes on the left for `in`, on the right for `out` and at the bottom for digital.
A line you have not routed takes an orthogonal route around the blocks, inside the cell, with
the fewest turns; lines that would run along the same track run side by side instead, a few
pixels apart, in the order that keeps them from crossing each other where they part. Each side
of the cell leaves room for the lines from its pads.
**Undo** (or Ctrl+Z / ⌘Z) takes back the last change, one at a time. **Auto layout** lays everything out again. **Re-layout inside** keeps the pads where you put
them (their side and their order and spacing along it) and lays out the inside again, as a chip
is placed between its I/O pads: each block goes where what it is linked to pulls it, the blocks
are moved apart, each pin faces what it is linked to, and the lines are routed again. **Save layout** keeps the arrangement exactly as shown
(blocks, pads, pins and waypoints) for everyone, as the type's *optical layout*; a block added to
the type later is placed next to what it is linked to. **Discard** forgets your changes and
**Reset layout** goes back to the automatic one. Saving needs the permission to add or change
optical layouts. **+** on a block adds a pin to it.

The **Ports** panel lists the same positions as a table, with a link that adds a pin to a free
one. Apart from the saved layout, the diagram and the panel are drawn from the rows each time.

### Block types

| Layer | Types | What happens to the light |
|---|---|---|
| Passive | mux, demux, splitter, combiner, filter, amplifier, VOA, circulator | Light reaches every out pin, limited by each pin's fixed passband. On a block with a common port (a BiDi pin), the in pins go into the common port and the common port goes to the out pins, never in to out directly. |
| Switching | WSS (per frequency slot), OXC (whole fibre) | Any in pin can be switched to any out pin. |

A multicast switch (MCS) is built from splitter and OXC blocks.

The type also fixes the **shape** of a block, how many pins each side has:

| Shape | Types |
|---|---|
| 1×1: one in pin, one out pin | amplifier, VOA, filter |
| 1×N: one in pin | demux |
| N×1: one out pin | mux |
| N×M: any number | WSS, OXC, splitter, combiner |
| One in pin, one out pin and a common port | circulator |

A mux, demux, splitter or combiner may also have one **common port**: a BiDi pin, one fibre
carrying light both ways. A mux or demux with a common port takes any number of in and out pins:
a **diplexer** (one in and one out pin, each with its passband) or a **bidirectional AWG**
(several of each) separates the two directions of a single fibre by frequency. A **circulator**
separates them without filtering: light from its in pin leaves by the common port, light into
the common port leaves by its out pin. Adding a circulator creates `IN`, `OUT` and `COM`.

A monitor tap is therefore a splitter block after the amplifier, and a band split (OSC, C/L)
is a 1×2 demux. Adding a block creates its pins: the one-pin sides get `IN` or `OUT`,
and the **Inputs** and **Outputs** counts give the others (`IN1`…`INn`, `OUT1`…`OUTm`). The
counts are not kept: a block's shape is its pins, which you can add or remove afterwards.

A WSS has a **grid**: *free* or *ITU-T G.694.1 flex-grid*. It is where a passband is set, so the
grid applies to its cross-connects.

### Pins

- **A pin is one fibre end.** Most are one-way: on a block, light enters through an `in` pin and
  leaves through an `out` pin. On a pin without a block (an end point of the hardware type itself),
  `in` means light enters the type from outside.
- **A BiDi pin** (direction *both ways*) is a single fibre carrying light both ways: the common
  port of a passive block, or a single-fibre port. Its internal link joins it to another BiDi pin,
  and carries light both ways.
- A pin can have a **passband** (a filter or mux port, an amplifier's band) and an **insertion
  loss**: the loss between the core of the block and this pin. Light through a block loses the in
  pin's loss plus the out pin's loss.

A pin **surfaces** in one place at most, where it meets other hardware:

| Where | Fields | Met by |
|---|---|---|
| The faceplate | front port + position | a cable |
| A rear port | rear port + position | a cable, or the front ports NetBox maps it to |
| A bay connector, on a card | connector name (for example `BP1`) | the chassis, when the card is installed |
| A bay connector, on a chassis | module bay + connector name | the card installed in that bay |
| An interface | interface | the transceiver on it, when the type has optics between the transceiver and its faceplate; or what NetBox cables to the interface |
| Nowhere | — | only internal links |

A front port position (or a connector, or an interface) is one lane: it holds an `in` and an `out`
pin (a duplex connector's Tx/Rx pair), or one BiDi pin (a single fibre).

### Internal links

Light flows from the **source** pin to the **target** pin:

- the source is where light leaves a block (its `out` pin) or enters the hardware type
  (an `in` pin without a block);
- the target is where light enters a block or leaves the hardware type.

A pin is one fibre end, so it has at most one link.

## Transceivers and ODU blocks

### Transceivers

A **grey port needs nothing here**: the type NetBox has for the interface names its signal. A
100GBASE-LR4, or a 100GE QSFP28, is a 100GE client; a 400GBASE-SR4 a 400GE one. The type read is the
installed interface's (NetBox does not carry a change of a module type to what is already installed).

Describe a **transceiver** where NetBox has no word for what the interface does: a coherent line, or
an exception. What is described wins over the type. A transceiver is an interface template; give it:

- **the interface**: `{module}` on a pluggable (the router port or the transponder cage it is
  plugged into names it), or a built-in port of the type;
- **the laser**: its grid (empty on a grey one) and its tuning range;
- **its modes** (the modem): each with the vendor's name, the **signal** it sends (100GE, OTU4,
  OTUC2…) and, for a coherent line mode, its **carrier width** in MHz.

A transceiver with a carrier width in a mode is a line: a transport signal can end on it. Its light
is the interface's: what NetBox cables to the interface (an add/drop port, a patch panel, a router
port), or the type's pins on the interface, when the type has optics between the transceiver and
its faceplate (an internal mux, an amplifier). A transceiver's line has no front port.

The exceptions, grey ports whose type does not say their signal:

- an OTU2, OTU2e or OTU4 client: NetBox has no such types;
- a port that runs at several signals: a mode for each;
- a port of type *Other*, or with a speed no signal has (2.5GE, 5GE, 50GE): better give it its type, when it has one;
- a port with NetBox **channels**, and its channels: how it is split, the type does not say. The
  channels that are a mux's interfaces need nothing: the mux says what they carry.

A management-only interface is never a client.

The plugin works out the OTN facts from the signal using ITU-T G.709. A **tributary slot is 1.25G
on every line**: OTU4 has 80, OTUC2 carries an ODUC2 with 160 (in fours: G.709's 5G slots),
100GE is carried in an ODU4, which takes 80 of them, a 10GE 8, a 400GE ODUflex 320 of an ODUC4,
an 800GE one 616 of an ODUC8 (154 of G.709's 5G slots), and so on. G.709 has no mapping for 1.6TE yet:
it only goes whole, on a 1.6TE line. Nothing about capacity is stored.

### ODU muxes and switches

An **ODU block** is where client signals go inside a transponder. Its **ports** are the type's
interfaces (built-in ports) and its **module bays** (cages): a bay port is the
transceiver of the pluggable installed there, or, for a slot, the transceivers of the card in it
and of its pluggables.

- An **ODU mux** has one **line** port, its **client** ports and the **client signal** (100GE…).
  Its slots are fixed by the hardware and worked out, not stored: client *k* (in the natural order
  of the clients' names) takes the *k*-th group of as many tributary slots of the line as G.709
  says the client signal takes in the line's mode, the mode its transport signal runs in. A client
  in the line's own ODU (a 100GE in an OTU4) takes the whole line. A client the mode has no room for
  (the second 100GE on a line at 100G) is not carried. The block's page shows the slots of each
  client at each line signal. A mux has no cross-connects: there is nothing to configure. The client
  signal left empty is filled in with the one its client interfaces have; with cages only, give it.
- An **ODU switch** has ports. Which ODU goes where is a **digital cross-connect** between two of
  its installed interfaces: the line's tributary slots on a line side, the whole signal (no
  slots) on a client side, or a part of the client (its own slots) when it is split over two lines.
  G.709 checks them: as many slots as the client takes in the line's ODU, within the line's
  capacity, in fours on an OTUC*n*, never used twice. This is the only part of the digital layer that is
  configured rather than worked out.

The **nearest block wins**: a transceiver goes into the block of its own type that has its
interface as a port; otherwise the block of the card it is plugged into that has its bay; and so on
up to the chassis. So an OTN chassis with a fabric is a switch on the chassis with its slots as
ports, and a sled with its own mux keeps its cages.

Not covered: a grey breakout pluggable in a **mux**'s client cage (a mux port reaches one
transceiver; a switch port reaches all of them), several carriers on one interface, multi-stage multiplexing (ODU0 in ODU2 in ODU4), FlexO groups.

## Examples

### An amplifier card

A card with a `LINE-IN` and a `LINE-OUT` front port and one amplifier inside:

| Block | Type |
|---|---|
| `AMP` | amplifier |

| Pin | Block | Direction | Surfaces on |
|---|---|---|---|
| `IN` | `AMP` | in | front port `LINE-IN`, position 1 |
| `OUT` | `AMP` | out | front port `LINE-OUT`, position 1 |

No internal links are needed: the amplifier's pins sit on the faceplate.

### A chassis backplane

A chassis whose backplane joins slot 1 to slot 2. Each card has a backplane connector
`BP1` with one pin each way.

On each **card** (module type):

| Pin | Block | Direction | Surfaces on |
|---|---|---|---|
| `BP-OUT` | `WSS` | out | connector `BP1` |
| `BP-IN` | `WSS` | in | connector `BP1` |

On the **chassis** (device type), with no blocks:

| Pin | Direction | Surfaces on |
|---|---|---|
| `S1-IN` | in | module bay `Slot 1`, connector `BP1` |
| `S1-OUT` | out | module bay `Slot 1`, connector `BP1` |
| `S2-IN` | in | module bay `Slot 2`, connector `BP1` |
| `S2-OUT` | out | module bay `Slot 2`, connector `BP1` |

| Internal link (chassis) | |
|---|---|
| `S1-IN` → `S2-OUT` | slot 1 to slot 2 |
| `S2-IN` → `S1-OUT` | slot 2 to slot 1 |

When cards sit in both slots, the light from slot 1's `BP-OUT` enters the chassis at
`S1-IN`, crosses the backplane to `S2-OUT`, and reaches slot 2's `BP-IN`.

### Pluggables

A **coherent pluggable** (400ZR+, CFP2-DCO) is a module type with an interface `{module}` and a
transceiver on it: flex-grid, its tuning range, its modes (`OpenZR+ 400G-16QAM`: 400GE, 75 GHz;
`200G`: OTUC2, 75 GHz…). One form, and its modes. A **grey pluggable** (QSFP28 LR4) is a
module type with an interface `{module}` of its type, 100GBASE-LR4, and nothing else.

### A router (IPoDWDM)

The router is NetBox only: a device type with a module bay per cage (position `et-0/0/0`). Install
a 400ZR+ in a cage: its interface is the router port `et-0/0/0`. Cable that interface to the
add/drop port of the ROADM. A transport signal runs between two such router ports.

Such a port is **client and line at once**: no ODU mux or switch stands between them, so there is
nothing to describe. A digital service runs between the same two ports (or from one to a transponder's
client), on that transport signal, and carries one client whole: a 400GE needs the pluggable's 400GE
mode. In an OTUC4 mode it would take tributary slots, and nothing in a router puts it there.

### A pluggable with channels (2x100GE)

A coherent pluggable that puts two 100GE on one carrier, `et-0/0/0:0` and `et-0/0/0:1` in the router.
The channels are NetBox's: on the module type, the interface `{module}` has two **channels**, and two
interfaces of type *Channel* have it as their parent.

| Interface | Type | Parent | Channel ID | Transceiver |
|---|---|---|---|---|
| `{module}` | the physical one | | (2 channels) | the line: flex-grid, tuning range, a mode `200G` (OTUC2) |
| `{module}:0` | channel | `{module}` | 1 | none: a client of the mux |
| `{module}:1` | channel | `{module}` | 2 | none: a client of the mux |

An ODU mux joins them: line `{module}`, clients `{module}:0` and `{module}:1`, client signal 100GE.
Cable `{module}` to the add/drop port. The transport signal runs between the lines, a digital service
between two channels. (OTUC2 stands for the 200G frame of the pluggable, to count its slots.) A
pluggable used both ways, whole and with channels, is two module types.

### A modular transponder: a card with pluggable lines

A chassis with card slots, and a card with two CFP2 line cages and four QSFP28 client cages (100GE).
The chassis is NetBox only: a device type with its slots, position `{vc_position:1}/1`… so that a
card's `{module}` is its chassis and slot. The card is a module type with six module bays, `LINE 1`,
`LINE 2` (position `LINE {module}/1`…) and `TRIB 1`…`TRIB 4` (position `TRIB {module}/1`…), and two ODU
muxes:

| ODU block | Kind | Line | Clients | Client signal |
|---|---|---|---|---|
| `MUX1` | mux | bay `LINE 1` | bays `TRIB 1`, `TRIB 2` | 100GE |
| `MUX2` | mux | bay `LINE 2` | bays `TRIB 3`, `TRIB 4` | 100GE |

The line pluggable is a CFP2-DCO, described like any [pluggable](#pluggables), with the modes
`200G-16QAM` (OTUC2) and `100G-QPSK` (OTUC1).

Install the card in slot 1, CFP2-DCOs in its line cages and QSFP28s in its client cages: their
interfaces are `LINE 1/1/1`, `TRIB 1/1/1`… With the line at 200G (OTUC2), client 1 takes slots 1-80 and
client 2 slots 81-160; at 100G (OTUC1) only client 1 is carried. Cable the CFP2-DCO's interface to the
add/drop port and the QSFP28's to the router.

### A switchponder: a card with embedded lines

Two built-in coherent lines (interfaces `LINE {module}/1` and `LINE {module}/2` with their
transceivers), 16 client cages (`TRIB 1`…`TRIB 16`), and an ODU switch `SW` with all 18 as ports. In slot
1 its interfaces are `LINE 1/1/1`, `LINE 1/1/2` and, for the pluggables in its cages, `TRIB 1/1/1`…
Digital cross-connects put each client on a line, on the slots G.709 gives (the digital route finder
picks the lowest free ones).

Both cards, with a line system to run them on, are in the repository's example hardware
(`develop/seed/acme`), ready to import.

### A monolithic transponder

A device type with its line and client interfaces, a transceiver on each line, and an ODU mux (or
switch) with the interfaces as its ports. The clients' types name their signals.

### An OTN switch with a fabric

An ODU switch on the chassis with its slots as ports: every transceiver of the cards in the slots,
and of their pluggables, is a port of the fabric. A card with its own mux keeps its cages.

## Rules the plugin checks

- Blocks, pins and ODU blocks belong to exactly one device type or module type, and their block,
  ports, module bays and interfaces to the same one. A transceiver's type is its interface's.
- A lane (port position, interface, bay connector) holds an `in` and an `out` pin, or one BiDi
  pin. Only the passive blocks with a common port (circulator, mux, demux, splitter, combiner) have
  a BiDi pin, one at most. A circulator's pins have no passband.
- A front port position exists on the port, and holds one pin per direction; the same for
  a bay connector and an interface.
- A pin belongs to a block, or surfaces somewhere; it surfaces in one place at most.
- A block has the shape of its type: one pin on a 1×1 block's sides, one in pin on a demux,
  one out pin on a mux (unless it has a common port), one in and one out pin on a circulator.
  Changing the type keeps to it too, and to the BiDi pin it can have.
- An internal link joins two pins of the same hardware type, in the direction light flows (two
  BiDi pins: both ways); each pin has at most one link.
- A block's pin is reached by an internal link or surfaces, not both.
- One transceiver per interface; a laser that tunes has a grid, and its range starts below its end.
- An ODU mux has one line (an interface or a module bay) and a client signal G.709 multiplexes into
  a line; an ODU switch has neither, and at least two ports. A mux's line interface has
  a transceiver; a switch's interfaces have one, or a type that names a signal; a port is in one ODU block of its type at most.
- A digital cross-connect joins two interfaces of one ODU switch on one unit (never a mux's), with
  the slots G.709 asks for (see above).

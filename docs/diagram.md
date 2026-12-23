# Site diagram

**DWDM → Network → Site diagram** draws every installed unit of a scope as a block diagram:
devices as boxes, the modules they hold nested inside them (submodules inside modules, to any
depth), and the cabling between them. It is worked out from NetBox's rows each time the page
loads; the only thing stored is how people arranged it (see *Arranging the view*).

## Scope and filters

Pick a **saved view** (see *Arranging the view*): it opens its scope and filters, arranged as it
was saved; the filters can then be changed. Or pick a **site**, **location** (with the locations under it), **rack** or **virtual
chassis**. When several are given, the narrowest one is used. The scope and filters fold into the
bar above the diagram, which says what it draws (the saved view, the scope, how many filters):
click it to open them. With nothing chosen yet, they are open.

The filters (role, manufacturer, device type, module type, status, tenant, tag) leave out the
units that do not pass them: they are not drawn, nor their cables. A unit inside one left out
is left out with it (a device type filter leaves out the device's modules too); the devices
holding the modules a module type filter keeps stay, since that filter does not apply to them. A filter applies to the units it describes: a device type filter to devices, a module type
filter to modules. A module has the role and tenant of its device. **Hide empty bays** (Yes) leaves out
the dashed boxes of the bays with nothing in them.

The URL holds the whole view (scope, filters, the boxes you opened and what is selected), so a
link shows someone else exactly what you see.

## What is drawn

- **Groups**: site → location → rack or virtual chassis, as dashed frames. A virtual chassis
  sits where its master is.
- **Boxes**: every device, and the modules in its bays as boxes inside it, to any depth. Empty
  bays are small dashed boxes with their name. Each device type and module type has its own
  background colour, the same on every diagram (it comes from the type's id).
- **Each box is its type's cell**, drawn as its **Optical Internals** tab draws it, at half the
  size: its front ports, rear ports and interfaces (and bay connectors) as pads on its border, in
  the same places as on the tab (the saved layout, or the automatic one), each position's Rx and
  Tx side by side; its blocks, pins and internal links inside, the dotted line from a pin to the
  port it is on. Console and power ports, and ports added to a unit by hand, are pads after the
  others: front ones on the left, rear and power on the right. A box's name (a module's is its
  bay; its type is on the line below) is across the top, at the diagram's own size. Each Rx and
  Tx glyph is an arrow of the light across the border: Rx points into the unit, Tx out of it.
- Devices are laid out automatically by [ELK](https://eclipse.dev/elk/)'s layered algorithm,
  inside their groups, in columns that follow the cabling with as few crossings as it can. Where
  the plugin knows which way light crosses a port (its pins only send, or only receive), the
  device the light comes from sits left of the one it goes to. The modules in a unit are not
  laid out again: they are where their bays put them in its cell.
- Lines are routed automatically: orthogonal, round the boxes in their way, out of each pad
  square, and side by side where several would run along the same track.
- The modules in a unit's bays sit inside its cell, each next to the pad of the bay connector
  it plugs into (or along the bottom when the bay has none); the cell grows to hold them and its
  lines go round them. A pluggable sits in its **cage** (a bay an ODU block has as a port): the
  cage's pad is drawn round it on the border, its ◇ on the inner edge where the block's line
  comes in, and the pluggable is turned so that its ports face out of the unit, so a cable to it
  ends on its port. An empty bay with a cage sits in it the same way, as a small dashed box.
- A **pluggable** (a module whose type has one interface with a signal and nothing else) is drawn as its pad
  with its type's name beside it, no bigger than that.

Lines:

| Line | Drawn |
|---|---|
| Cable | Between the pads of its components when their units are drawn; otherwise between the nearest boxes that are drawn. Cables between the same two boxes become one line with their count (`×12`). At its middle, a label with its type and profile. |
| Cable leaving the scope | Ends on a label just out of its device, level with its port and the way the port faces, naming the far device, component, site and rack, linked. Labels keep clear of the devices and of one another. |
| Front ⇄ rear port mapping | Inside a box, between the two pads. |
| Internal link | Between the pins of a box, routed as on the Optical Internals tab. |
| Bay connector | Between a card's pin and the pin its parent has on that bay (the backplane side). |
| Cross-connect | Inside a box, through the WSS, OXC or ODU switch it is set on, from one of its pins to the other (an ODU switch's pins are its ports), dashed: the only line drawn inside a block. |

## Arranging the view

- **Drag a box** (a device, or a module inside its parent) to move it. Its corner snaps to the
  grid of dots behind the diagram, every 20 px (bolder every fifth); the automatic places are
  on it too. Nothing overlaps: what is in the way moves aside.
- A box always holds all its modules and is as small as they and its blocks allow. A module
  moves only inside its parent: dragged past its border, it stops there, and moving modules apart
  never makes the parent bigger than with every module docked by its bay. A module moved goes
  to the free place nearest to where it is dropped (below the parent's name, off its blocks and
  its other modules), just past them when there is no room in between, so the parent grows only
  by what that module needs. The modules not moved close up, docked by their bays. While a
  module is dragged, its device stays where it is on the page.
- A pluggable in its cage stays there, facing out: it moves and turns with the unit it is in,
  and a saved view does not keep where it is.
- **Shift-click** (or Ctrl- / ⌘-click) boxes to pick several, all on the page or all in the same
  parent. The panel on the right then offers **Align left**, **Center**, **Align right**,
  **Align top**, **Middle** and **Align bottom** (the boxes' edges or middles lined up) and **Distribute vertically** or **horizontally** (evenly spaced
  between the first and the last, pads included, at least a box gap apart).
  Dragging one of them moves them all; **Esc** or a click elsewhere lets them go. Boxes that would
  end up on top of each other still move aside.
- Select a box and **turn** it (⟲ ⟳, by 90°) or **mirror** it (⇋) from the panel on the right. It
  turns as one rigid piece, with everything in it: its pads move to the turned sides, and its
  whole cell turns: every block keeps its place in the cell and turns whole (on a quarter
  turn its width and height swap, its pins stay on the same points of its border), and so do
  the lines. The modules inside turn with it, and theirs with them, to any depth: a module's
  place and turn are kept within its parent, so turning the parent never undoes them.
  Text is never upside down: on a quarter turn a block's name and its pin names run up the
  page, as on a turned schematic symbol. **Back to automatic** forgets what you did to that box.
- **Drag a cable's label**: the line follows, passing through where you drop the label (on the
  grid), its label there. A click without dragging still opens its type and profile;
  double-clicking the label puts the line back on its automatic route.
- **Save view** keeps the view for everyone, under a name: the scope, the filters, where every box
  is and how it is turned, and where the cables moved pass. Saved views are listed by name in **Saved view**
  above; picking one opens it, and a page that shows exactly its scope and its filters opens it too.
  With a view open, filters you change apply to it: what they leave out goes, the rest stays where
  it was. **Save view** then saves the changes to it, the filters too (what they leave out keeps
  its place in it), and **Save as new** keeps them as another view, so one scope can have a view for
  each combination of filters. With no view open, **Save view** asks a name and saves a new one, even
  as laid out automatically. **Discard** goes back to the view as it was saved, its filters too,
  **Auto layout** lays everything out again, and **Reset view** deletes the saved one. Saving needs
  the permission to add or change *site diagram layouts*; they are also in the REST API
  (`/api/plugins/dwdm/site-diagram-layouts/`, with `display_url`, the diagram that opens them)
  and GraphQL.
- **Undo** (or Ctrl+Z / ⌘Z) takes back the last change to the view, one at a time: a move, a
  turn, an alignment, Auto layout.

## Moving around

The diagram fills the window, as a whiteboard does; it opens with everything in view.

- **Drag the background** to move the view (or drag with the middle button, or hold **Space** and
  drag anywhere). The **wheel** or a trackpad scrolls it; **Shift + wheel** scrolls sideways.
- **Ctrl + wheel** (⌘ + wheel, or a pinch) zooms about the pointer; so do the buttons bottom left,
  **Ctrl +** and **Ctrl −**. The percentage, or **Ctrl 0**, goes back to 100%.
- **Shift + 1** (or the fit button) shows everything; **F** (or **Shift + 2**) zooms to what is
  selected. **Double-click** a box to zoom to it.
- Zoomed out, the text too small to read is left out, and each box's name is drawn in a size
  the screen can show; zoom in for the pads and pins.
- While not everything is in view, a map of the whole sits bottom right, the view on it: click
  or drag on it to move there.
- **?** (or the button at the end of the bar) lists the keys.

## Selecting

Click a box, a component, a pin, a block or a line. The panel on the right shows the object and links to
its NetBox page (**Esc**, its ×, or a click on the background lets it go), and the **trace** lights up: everything reachable from it through cables, port
mappings, bay connectors, internal links and blocks, both where the light goes and where it comes
from. Through a switching block (WSS, OXC) the trace follows the cross-connects set on that unit,
on their frequency slot; where none matches, it stops and says so in the panel. A digital service
lights up its digital walk: its clients, the ODU blocks and digital cross-connects it crosses, and
the light of its transport signals.

For a port, an interface or an optical pin, the panel also says what it **carries**: the spectrum
services whose light is on it, which way and on what band (its [spectrum claims](models/spectrumclaim.md)).

## Changing things from the diagram

What you may change, you can change from the page; everything goes through NetBox's own API
and forms, so the same rules apply and a refusal shows its reason.

- **Cables**: drag from a port's pad to another port's pad. Select a cable to
  **Edit** it (NetBox's form, then back to the diagram) or **Delete** it. Click the **label** on a
  cable (its type and profile) to change either from a list, types on the left, profiles on the
  right: it is set through NetBox's API, and the diagram is drawn again, the light following a
  new profile (a refusal says why). NetBox's API does not take a blank profile, so **No
  profile…** opens NetBox's form for the cable, where it can be cleared. The label of a line that
  stands for several cables only shows theirs.
- **Modules**: select an empty bay to **Install a module** (NetBox's form, with the device and
  bay filled in). Select a module to **Remove** it.

## Adding cross-connects

In a box, drag from one port of an ODU switch to another port of the same switch (each with
one transceiver installed): the page asks for the tributary slots on each side, empty for a
client's whole signal (`→ 1-20`), and adds the cross-connect through the REST
API, so the same rules apply as everywhere else, and a refusal shows its reason. **Optical**
cross-connects (WSS, OXC) are not added from the diagram: they belong to the spectrum services that
use them and are created with them.

To light up a **service**, pick it under *Light up a service*: a spectrum service lights up where
its light is (its claims), the others where their trace goes; the panel shows the state and what
is wrong.

Only what you may view is drawn or traced.

## Service viewer

**DWDM → Services → Service viewer** draws one service end to end: pick a spectrum service, a
transport signal or a digital service, and it draws the devices it goes through **in the order it
goes through them**, from its A end, one under the other, lined up on the left. Each device is drawn as on the
site diagram, with the modules the service goes through inside it (its other modules, its empty
bays and its other cables are left out), and the service lit up, its state in the panel. Each box
is turned and mirrored the way, of the eight, that makes the lines shortest as they are routed:
its device's lines inside it and its cables to the devices before and after it. So the signal
comes in from above and goes on below. A device first, then the modules in it, outer ones
first, down the chain; a pluggable stays facing out of its cage, and a box you turned or mirrored
stays as you left it.

Its way is what the service itself goes through: a spectrum service's light by the chains on which
it arrives at each end (all its light, the way it does not arrive), not where it spills past them
(a splitter, a multicast-switch drop); a transport signal's, from each transceiver to the service's
end on its side; a digital service's, its digital walk and its transport signals. Only the
cross-connects on it are drawn. The order follows its cables outward from the A end's device; a
device the cables do not reach (a broken service) comes after, by name.

It moves, zooms and selects as the site diagram does, a cable's type and profile change from
its label the same way, and a box can be dragged, turned or mirrored; **Auto layout** puts the
chain back. There is nothing to save: the order comes from the service each time. The URL names
the service (`?opticalspectrumservice=12`), so a link shows it to someone else.

/*
 * The Optical Internals tab's diagram, drawn like a cell of an integrated circuit: the hardware
 * type is a rectangle, its front ports, rear ports, interfaces and bay connectors are pads on the
 * rectangle's border, and its blocks sit inside with their pins, joined by internal links as
 * orthogonal lines. The cell grows and shrinks around what is inside it.
 *
 * A pad shows, for each position, its Rx and its Tx side by side (`<` and `>` on the left and
 * right borders, `∨` and `∧` on the top and bottom ones); an interface with a transceiver also
 * shows it (a diamond), as does a module bay an ODU block has as a port (a cage). An ODU block is
 * a block whose pins are its ports, fixed: they are not rows, and are not linked or moved to ports. A pin of the type itself is drawn on its Rx or Tx; a
 * block's pin on a port is joined to it by a dotted line. A dashed glyph is free.
 *
 * It works like draw.io. Click selects, double-click opens the object. Drag a block to move it;
 * drag a pad to slide it along the cell's border (onto any side); drag a block's pin to slide it
 * along any side of its block. Hovering a pin shows an arrow: drag the arrow to another pin to
 * link them, or onto a free glyph to put the pin on that port. A selected line shows its
 * waypoints: drag one to move it, double-click it to remove it, and drag the dot in the middle of
 * a segment to add one.
 *
 * The starting point is laid out by ELK (elkjs, vendored); see `autoLayout`. People adjust it;
 * Auto layout starts over. What people arrange is saved for everyone, exactly as shown (the
 * type's OpticalLayout). Every change to the hardware description goes through the REST API, so
 * the plugin's rules check it and their message is shown when it is refused.
 *
 * The layout code is plain functions over data, so it also runs outside a browser.
 */
(function (root) {
  "use strict";

  const common = typeof module !== "undefined" && module.exports ? require("./diagram-common.js") : root.DwdmDiagram;
  const { el, text, simplify, crossings, pathOf, onGrid } = common;

  const BLOCK_WIDTH = 180;
  const HEADER = 36;
  const ROW = 22;
  const DIGITAL_GAP = 64;
  const COLUMN_GAP = 100;
  const BLOCK_GAP = 30;
  const MARGIN = 16;
  const STUB = 16; // the straight run out of a pin before a line may turn
  const CELL_PAD = 32; // from the cell's border to anything inside it
  const MIN_CELL = 160;
  const ELEMENT_HEADER = 22;
  const ELEMENT_ROW = 16; // between the Rx and Tx of a pad
  const PAD_INSET = 8; // before the first glyph of a pad on the top or bottom border
  const PAD_GAP = 10; // between pads
  const SPACING = 6; // between lines running side by side
  const GLYPH = 6; // half the size of a < or > glyph
  const HANDLE = 16; // how far the connect arrow sits from its pin
  const CAGE_RIM = 6; // between a cage and the module in it
  const CAGE_STRIP = 2 * GLYPH + 10; // a cage's inner edge, where its glyph is
  const CHAR = 6.6;
  const SIDES = { left: { nx: -1, ny: 0 }, right: { nx: 1, ny: 0 }, top: { nx: 0, ny: -1 }, bottom: { nx: 0, ny: 1 } };
  const EMPTY = { items: {}, pins: {}, pads: {}, lines: {} };
  const PIN_SIDES = [["ins", "left"], ["outs", "right"], ["digital", "bottom"]];

  const textWidth = (s) => String(s || "").length * CHAR;
  const natural = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
  const upright = (side) => side === "left" || side === "right"; // a pad standing along a vertical border
  const OPPOSITE = { left: "right", right: "left", top: "bottom", bottom: "top" };

  const slotKey = (element, position, lane) => `${element}|${position}|${lane}`;
  /* A pin's id from a `pin:` key: a row's number, or an ODU block port's (`odu-3-if-12`). */
  const pinId = (id) => (/^\d+$/.test(String(id)) ? Number(id) : String(id));

  /* The point `fraction` of the way along a side of a box, with the side's outward normal. */
  function onSide(box, side, fraction) {
    const { nx, ny } = SIDES[side];
    const x = side === "left" ? box.x : side === "right" ? box.x + box.w : box.x + fraction * box.w;
    const y = side === "top" ? box.y : side === "bottom" ? box.y + box.h : box.y + fraction * box.h;
    return { x, y, nx, ny, side };
  }

  /* The side of a box nearest a point, and how far along it the point falls (kept off the corners). */
  function nearestSide(box, point) {
    const clamp = (v) => Math.min(0.95, Math.max(0.05, v));
    const fx = clamp((point.x - box.x) / box.w), fy = clamp((point.y - box.y) / box.h);
    const options = [
      ["left", fy, Math.abs(point.x - box.x)],
      ["right", fy, Math.abs(point.x - box.x - box.w)],
      ["top", fx, Math.abs(point.y - box.y)],
      ["bottom", fx, Math.abs(point.y - box.y - box.h)],
    ];
    options.sort((a, b) => a[2] - b[2]);
    return { side: options[0][0], fraction: Math.round(options[0][1] * 1000) / 1000 };
  }

  /* A block's pin in row `i` of a side, as {side, fraction}. */
  function rowPlace(b, side, i) {
    return { side, fraction: upright(side) ? (b.top + HEADER + i * ROW + ROW / 2) / b.h : (32 + i * DIGITAL_GAP) / b.w };
  }

  /* Where a pin goes when nothing says otherwise: in on the left, out on the right, digital at the bottom. */
  const naturalSide = (p) => (p.digital ? "bottom" : p.direction === "in" ? "left" : "right");

  /*
   * A block's size from the sides its pins are on (`sideOf`): a row for each pin on the left and
   * right, a column for each on the top and bottom, and room for the name below the top pins.
   * Sets `bySide`, each side's pins in name order.
   */
  function shape(b, sideOf) {
    b.bySide = { left: [], right: [], top: [], bottom: [] };
    for (const p of [...b.ins, ...b.outs, ...b.digital]) b.bySide[sideOf(p)].push(p);
    for (const list of Object.values(b.bySide)) list.sort((p, q) => natural(p.name, q.name));
    const { left, right, top, bottom } = b.bySide;
    b.top = top.length ? ROW + 4 : 0;
    b.w = Math.max(BLOCK_WIDTH, Math.max(top.length, bottom.length) * DIGITAL_GAP + 24);
    b.h = b.top + HEADER + Math.max(left.length, right.length, 1) * ROW + (bottom.length ? ROW + 4 : 0);
  }

  /* How far along its pad (from the pad's top or left) a slot sits. */
  const slotAlong = (side, i, scale = 1) => scale * (PAD_INSET + i * ELEMENT_ROW + ELEMENT_ROW / 2);
  const padLength = (e, side) => (upright(side) ? e.vh : e.hw);
  /*
   * A pad drawn smaller (`data.padScale`, as the site diagram does) keeps its middle where the
   * arrangement put it, which is always given at full size: this is its length at full size.
   */
  const fullLength = (e, side) => (e.full ? (upright(side) ? e.full.v : e.full.h) : padLength(e, side) / (e.scale || 1));

  /* The parts of the drawing and their sizes, before anything is placed. */
  function measure(data) {
    const pins = new Map(data.pins.map((p) => [p.id, { ...p }]));
    const blocks = data.blocks.map((b) => ({ ...b, ins: [], outs: [], digital: [] }));
    const byId = new Map(blocks.map((b) => [b.id, b]));
    for (const p of pins.values()) {
      const b = byId.get(p.block);
      if (!b) continue;
      p.blockBox = b;
      if (p.digital) b.digital.push(p);
      else (p.direction === "in" ? b.ins : b.outs).push(p);
    }
    for (const b of blocks) {
      for (const [list] of PIN_SIDES) b[list].sort((p, q) => natural(p.name, q.name));
      shape(b, naturalSide);
    }

    // Pads and their Rx / Tx / digital slots.
    const scale = data.padScale || 1;
    const elements = data.elements.map((e) => ({ ...e, slots: [], scale }));
    const slots = new Map();
    // An element's lanes: Rx and Tx (a duplex pair), Rx/Tx where a BiDi pin is (a single fibre),
    // and digital on a connector that has a digital pin (an ODU block's port).
    const lanesOf = (e) => {
      if (e.lanes) return e.lanes;
      const here = [...pins.values()].filter((p) => p.element === e.key);
      const optical = here.filter((p) => !p.digital);
      const bidi = optical.some((p) => p.direction === "bidi");
      const lanes = [];
      if (e.kind === "connector") {
        if (optical.some((p) => p.direction === "in") || !here.length) lanes.push("in");
        if (optical.some((p) => p.direction === "out") || !here.length) lanes.push("out");
      } else if (!bidi || optical.some((p) => p.direction !== "bidi")) {
        lanes.push("in", "out");
      }
      if (bidi) lanes.push("bidi");
      if (e.kind === "connector" && here.some((p) => p.digital)) lanes.push("digital");
      return lanes;
    };
    for (const e of elements) {
      for (let position = 1; position <= e.positions; position++) {
        for (const lane of lanesOf(e)) {
          const label = (e.positions > 1 ? `${position} ` : "") + { in: "Rx", out: "Tx", bidi: "Rx/Tx", digital: e.digital_label || "Digital" }[lane];
          e.slots.push({ key: slotKey(e.key, position, lane), element: e, position, lane, label, pin: null });
        }
      }
      const digitalHere = [...pins.values()].some((p) => p.element === e.key && p.digital);
      if (e.kind === "dcim.interface" && !e.lanes && (e.transceiver || digitalHere)) {
        e.slots.push({ key: slotKey(e.key, 1, "digital"), element: e, position: 1, lane: "digital", label: e.digital_label || "Digital", pin: null });
      }
      e.slots.forEach((s, i) => {
        s.index = i;
        slots.set(s.key, s);
      });
    }
    for (const p of pins.values()) {
      if (!p.element) continue;
      const slot = slots.get(slotKey(p.element, p.position, p.digital ? "digital" : p.direction));
      if (slot) {
        slot.pin = p;
        p.slot = slot;
      }
    }
    for (const e of elements) {
      for (const s of e.slots) s.text = s.pin && !s.pin.block ? `${s.label} · ${s.pin.name}` : s.label;
      sizePad(e);
    }
    return { pins, blocks, elements, slots };
  }

  /* A pad's size, by its name, its slots' places (`index`) and their labels. */
  function sizePad(e) {
    const scale = e.scale || 1;
    const rows = Math.max(0, ...e.slots.map((s) => s.index + 1));
    const longest = Math.max(0, ...e.slots.map((s) => textWidth(s.text)));
    // Standing on the left or right border: name on the outside running up, slots in a column.
    e.vw = scale * (ELEMENT_HEADER + longest + 2 * GLYPH + 16);
    e.vh = scale * Math.max(textWidth(e.name) + 16, 2 * PAD_INSET + rows * ELEMENT_ROW);
    // Lying on the top or bottom border: name on the outside, slots in a row, labels upright.
    e.hw = scale * Math.max(textWidth(e.name) + 16, 2 * PAD_INSET + rows * ELEMENT_ROW);
    e.hh = scale * (ELEMENT_HEADER + longest * 0.9 + 2 * GLYPH + 16);
  }

  /* A line's end on a pad: a slot, or a pin of the type (which is on one). */
  const onPad = (end) => "lane" in end || !end.block;
  const slotOf = (end) => ("lane" in end ? end : end.slot);
  /* The block or pad a line's end is on. */
  const itemOf = (end) => (onPad(end) ? slotOf(end).element.key : end.blockBox.key);

  /* The lines: internal links, and the dotted line from a block's pin to the slot it is on. */
  function lineList(data, g) {
    const shown = (p) => Boolean(p && (p.block ? p.blockBox : p.slot)); // a pin the user may view, somewhere drawn
    const lines = [];
    for (const l of data.links) {
      const s = g.pins.get(l.source), t = g.pins.get(l.target);
      if (!shown(s) || !shown(t)) continue;
      lines.push({ key: `link:${l.id}`, url: l.url, title: `${s.name} → ${t.name}`, cls: s.digital ? " dwdm-digital" : "", s, t });
    }
    for (const slot of g.slots.values()) {
      const pin = slot.pin;
      if (!pin || !pin.block || !pin.blockBox) continue;
      lines.push({ key: `port:${pin.id}`, url: pin.url, title: `${pin.name} on ${slot.element.name} ${slot.label}`, cls: " dwdm-on-port", s: slot, t: pin });
    }
    return lines;
  }

  const samePoint = (a, b) => Boolean(b) && a.x === b.x && a.y === b.y;
  const samePlace = (a, b) => Boolean(b) && a.side === b.side && (a.fraction === b.fraction && a.at === b.at);

  /* Whether the automatic route of a line still fits: both its ends are where it was laid out. */
  function autoHolds(c, placed, auto) {
    if (!auto.lines[c.key]) return false;
    for (const end of [c.s, c.t]) {
      if (onPad(end)) {
        const key = slotOf(end).element.key;
        if (placed.pads[key] && !samePlace(placed.pads[key], auto.pads[key])) return false;
        continue;
      }
      const key = end.blockBox.key;
      if (placed.items[key] && !samePoint(placed.items[key], auto.items[key])) return false;
      if (placed.pins[end.id] && !samePlace(placed.pins[end.id], auto.pins[end.id])) return false;
    }
    return true;
  }

  /*
   * The geometry of the whole drawing. `arrangement` holds what people placed: `items` maps a
   * block key to its corner {x, y}; `pads` maps a pad (element) key to {side, at}, the cell's
   * side it is on and where it starts along it (y on the left and right, x on the top and
   * bottom); `pins` maps a pin id to {side, fraction} on its block; `lines` maps a line key to
   * its waypoints [{x, y}, ...]. `defaults` has the same shape and holds the automatic layout
   * (see `autoLayout`); what people placed wins over it.
   *
   * `options` is for drawing a unit of the type inside a bigger drawing (the site diagram):
   * `docked` boxes ([{key, pad, cage, w, h, fixed}], the modules in the unit's bays) go inside the
   * cell along its border, each next to its pad (a bay connector) or else along the bottom, or at
   * `fixed` ({x, y}) when people put it there, and lines go round them; one whose pad is its
   * bay's `cage` (the bay an ODU block has as a port) goes in it instead: the pad grows round
   * the box, its glyph on its inner edge; `header` is room at the top of the cell for the unit's name; `minWidth` the
   * cell's least width; `inner` ({x, y, w, h}) the most the inner cell may be (as it is with
   * every box docked): the boxes people put (`moved`) are kept inside it, below the header, off
   * the blocks and the boxes before them, so moving them never makes the cell bigger than that.
   * The cell is as small as what is in it. The result's `docked` maps each key to its box.
   * `quick` draws the lines straight, not routed: for a size and places in a hurry.
   */
  function layout(data, arrangement, defaults, options) {
    const docked = (options && options.docked) || [];
    const quick = Boolean(options && options.quick);
    const header = (options && options.header) || 0;
    const placed = { ...EMPTY, ...(arrangement || {}) };
    const auto = { ...EMPTY, ...(defaults || {}) };
    const m = measure(data);
    const { pins, blocks, elements, slots } = m;
    const padOf = new Map(elements.map((e) => [e.key, e]));

    // A cage holding its module: as long as the module, as deep as it and the cage's inner edge.
    // Its place is still the middle of the pad on the tab (`full`).
    const caged = docked.filter((d) => d.cage && !d.fixed && padOf.has(d.pad));
    for (const d of caged) {
      const e = padOf.get(d.pad);
      e.full = { v: fullLength(e, "left"), h: fullLength(e, "top") };
      e.holds = d;
      Object.assign(e, {
        vw: d.w + CAGE_RIM + CAGE_STRIP, vh: d.h + 2 * CAGE_RIM,
        hw: d.w + 2 * CAGE_RIM, hh: d.h + CAGE_RIM + CAGE_STRIP,
      });
    }

    // Blocks, shaped by the sides their pins are on; anything neither placed nor laid out goes below the rest.
    const placeOf = (p) => placed.pins[p.id] || auto.pins[p.id];
    for (const b of blocks) shape(b, (p) => (placeOf(p) ? placeOf(p).side : naturalSide(p)));
    // A block turned with its unit keeps its turned size (`sizes`, from the site diagram).
    for (const b of blocks) if (placed.sizes && placed.sizes[b.key]) Object.assign(b, placed.sizes[b.key]);
    const loose = [];
    for (const b of blocks) {
      const at = placed.items[b.key] || auto.items[b.key];
      if (at) Object.assign(b, { x: at.x, y: at.y });
      else loose.push(b);
    }
    let below = Math.max(MARGIN, ...blocks.filter((b) => !loose.includes(b)).map((b) => b.y + b.h + BLOCK_GAP));
    for (const b of loose) {
      Object.assign(b, { x: MARGIN, y: below });
      below += b.h + BLOCK_GAP;
    }
    for (const b of blocks) {
      for (const [side, list] of Object.entries(b.bySide)) {
        list.forEach((p, i) => {
          p.place = placeOf(p) || rowPlace(b, side, i);
          Object.assign(p, onSide(b, p.place.side, p.place.fraction));
        });
      }
    }

    // The lines' waypoints, which the cell encloses.
    const lines = lineList(data, m);
    for (const c of lines) c.waypoints = placed.lines[c.key] || (autoHolds(c, placed, auto) ? auto.lines[c.key] : []);
    const inside = blocks.flatMap((b) => [{ x: b.x, y: b.y }, { x: b.x + b.w, y: b.y + b.h }]).concat(lines.flatMap((c) => c.waypoints));

    // Pads along each side, one after another, from where they were put.
    const start = inside.length ? { x: Math.min(...inside.map((p) => p.x)), y: Math.min(...inside.map((p) => p.y)) } : { x: MARGIN, y: MARGIN };
    for (const side of Object.keys(SIDES)) {
      const here = elements.filter((e) => (placed.pads[e.key] || auto.pads[e.key] || { side: e.side === "front" ? "left" : "right" }).side === side);
      const atOf = (e) => (placed.pads[e.key] || auto.pads[e.key] || {}).at;
      here.sort((a, b) => (atOf(a) ?? Infinity) - (atOf(b) ?? Infinity));
      let end = -Infinity;
      let next = upright(side) ? start.y : start.x;
      for (const e of here) {
        e.padSide = side;
        const wanted = atOf(e);
        e.at = Math.max(wanted == null ? next : wanted + (fullLength(e, side) - padLength(e, side)) / 2, end + PAD_GAP);
        end = e.at + padLength(e, side);
        next = end + PAD_GAP;
        e.w = upright(side) ? e.vw : e.hw;
        e.h = upright(side) ? e.vh : e.hh;
      }
    }

    // Docked boxes in a band along a side, each next to its pad, one after another.
    const bands = { left: [], right: [], top: [], bottom: [] };
    const pinned = docked.filter((d) => d.fixed);
    for (const d of docked) {
      if (d.fixed || caged.includes(d)) continue;
      const pad = d.pad && padOf.get(d.pad);
      const side = pad ? pad.padSide : "bottom";
      const length = upright(side) ? d.h : d.w;
      bands[side].push({ ...d, side, length, depth: upright(side) ? d.w : d.h, want: pad ? pad.at + padLength(pad, side) / 2 - length / 2 : Infinity });
    }
    const band = {};
    for (const [side, list] of Object.entries(bands)) {
      list.sort((a, b) => a.want - b.want);
      let end = -Infinity;
      let next = upright(side) ? start.y : start.x;
      for (const d of list) {
        d.at = Math.max(Number.isFinite(d.want) ? d.want : next, end + BLOCK_GAP);
        end = d.at + d.length;
        next = end + BLOCK_GAP;
      }
      band[side] = list.length ? Math.max(...list.map((d) => d.depth)) + 2 * PAD_GAP : 0;
    }

    // The cell: around the blocks, the waypoints, the docked boxes and the pads' runs along its
    // sides, with room on each side for the lines from its pads to run side by side.
    const xs = inside.map((p) => p.x), ys = inside.map((p) => p.y);
    for (const e of elements) {
      (upright(e.padSide) ? ys : xs).push(e.at, e.at + padLength(e, e.padSide));
    }
    for (const [side, list] of Object.entries(bands)) for (const d of list) (upright(side) ? ys : xs).push(d.at, d.at + d.length);
    // The boxes given a place; those people moved, in the cell given, each in turn at the free
    // place nearest to where they put it: below the header, off the blocks and the boxes before it.
    const fit = options && options.inner;
    const put = {}, taken = [...blocks];
    for (const d of pinned) {
      put[d.key] = fit && d.moved
        ? freePlace(d, taken, { x: fit.x + PAD_GAP, y: fit.y + header + PAD_GAP }, { x: fit.x + fit.w - PAD_GAP - d.w, y: fit.y + fit.h - PAD_GAP - d.h })
        : { x: d.fixed.x, y: d.fixed.y, w: d.w, h: d.h };
      taken.push(put[d.key]);
    }
    const room = { left: CELL_PAD + band.left, right: CELL_PAD + band.right, top: CELL_PAD + band.top + header, bottom: CELL_PAD + band.bottom };
    for (const c of lines) {
      for (const end of [c.s, c.t]) if (onPad(end)) room[slotOf(end).element.padSide] += SPACING;
    }
    const span = (values, lo, hi) => (values.length ? [Math.min(...values) - lo, Math.max(...values) + hi] : [MARGIN, MARGIN + MIN_CELL]);
    let [x0, x1] = span(xs, room.left, room.right);
    let [y0, y1] = span(ys, room.top, room.bottom);
    // Round the boxes given a place as close as round those docked: below the header.
    const own = Object.values(put);
    if (own.length) {
      const bx0 = Math.min(...own.map((b) => b.x)) - PAD_GAP, bx1 = Math.max(...own.map((b) => b.x + b.w)) + PAD_GAP;
      const by0 = Math.min(...own.map((b) => b.y)) - PAD_GAP - header, by1 = Math.max(...own.map((b) => b.y + b.h)) + PAD_GAP;
      [x0, x1] = xs.length ? [Math.min(x0, bx0), Math.max(x1, bx1)] : [bx0, bx1];
      [y0, y1] = ys.length ? [Math.min(y0, by0), Math.max(y1, by1)] : [by0, by1];
    }
    // The pads stand inside the border, all of a side as deep as its deepest: the cell drawn is
    // the inner one (where the slots are, the lines run and the header is) with room for them.
    // A cage holding a module makes its side deeper; the other pads keep their own depth there.
    const depth = { left: 0, right: 0, top: 0, bottom: 0 };
    const plain = { left: 0, right: 0, top: 0, bottom: 0 };
    for (const e of elements) {
      const deep = upright(e.padSide) ? e.vw : e.hh;
      depth[e.padSide] = Math.max(depth[e.padSide], deep);
      if (!e.holds) plain[e.padSide] = Math.max(plain[e.padSide], deep);
    }
    const content = { x: x1, y: y1 }; // where what is in it ends, before the cell's least size
    x1 = Math.max(x1, x0 + MIN_CELL, x0 + ((options && options.minWidth) || 0) - depth.left - depth.right);
    y1 = Math.max(y1, y0 + MIN_CELL / 2);
    // Room for the boxes docked along the borders, and the header above those at the top.
    const across = (side) => Math.max(0, ...(bands[side] || []).map((d) => (upright(side) ? d.w : d.h) + PAD_GAP));
    x1 = Math.max(x1, x0 + across("left") + across("right") + PAD_GAP);
    y1 = Math.max(y1, y0 + header + across("top") + across("bottom") + PAD_GAP);
    // Grown to its least size past the cell given: moved back as far as what is in it allows.
    if (fit) {
      const back = (end, last, hi) => Math.max(0, Math.min(end - hi, end - last));
      const bx = back(x1, content.x, fit.x + fit.w), by = back(y1, content.y, fit.y + fit.h);
      [x0, x1, y0, y1] = [x0 - bx, x1 - bx, y0 - by, y1 - by];
    }
    const inner = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
    const cell = { x: x0 - depth.left, y: y0 - depth.top, w: x1 - x0 + depth.left + depth.right, h: y1 - y0 + depth.top + depth.bottom };
    const boxes = {};
    for (const [side, list] of Object.entries(bands)) {
      for (const d of list) {
        boxes[d.key] = {
          left: { x: x0 + PAD_GAP, y: d.at }, right: { x: x1 - PAD_GAP - d.w, y: d.at },
          top: { x: d.at, y: y0 + header + PAD_GAP }, bottom: { x: d.at, y: y1 - PAD_GAP - d.h },
        }[side];
        Object.assign(boxes[d.key], { w: d.w, h: d.h });
      }
    }
    Object.assign(boxes, put);
    const obstacles = [...blocks, ...Object.values(boxes)];

    // Pads inside the border, their slots on their inner edge (the inner cell's border), facing in.
    for (const e of elements) {
      const side = e.padSide;
      if (upright(side)) e.w = e.holds ? depth[side] : plain[side];
      else e.h = e.holds ? depth[side] : plain[side];
      if (side === "left") Object.assign(e, { x: x0 - e.w, y: e.at });
      else if (side === "right") Object.assign(e, { x: x1, y: e.at });
      else if (side === "top") Object.assign(e, { x: e.at, y: y0 - e.h });
      else Object.assign(e, { x: e.at, y: y1 });
      const { nx, ny } = SIDES[side];
      for (const s of e.slots) {
        // A cage holding a module has its glyph in the middle of its inner edge.
        const along = e.at + (e.holds ? padLength(e, side) / 2 : slotAlong(side, s.index, e.scale));
        Object.assign(s, upright(side)
          ? { x: side === "left" ? x0 : x1, y: along, nx: -nx, ny: 0 }
          : { x: along, y: side === "top" ? y0 : y1, nx: 0, ny: -ny });
        // A pin of the type itself is drawn on its slot.
        if (s.pin && !s.pin.block) Object.assign(s.pin, { x: s.x, y: s.y, nx: s.nx, ny: s.ny });
      }
      // The module in a cage: against the cage's outer edge, where it comes out of the unit.
      const d = e.holds;
      if (d) {
        boxes[d.key] = {
          left: { x: e.x + CAGE_RIM, y: e.y + CAGE_RIM }, right: { x: e.x + e.w - CAGE_RIM - d.w, y: e.y + CAGE_RIM },
          top: { x: e.x + CAGE_RIM, y: e.y + CAGE_RIM }, bottom: { x: e.x + CAGE_RIM, y: e.y + e.h - CAGE_RIM - d.h },
        }[side];
        Object.assign(boxes[d.key], { w: d.w, h: d.h });
      }
    }

    const used = new Map();
    for (const c of lines) {
      const bucket = Math.round((c.s.x + c.t.x) / 60);
      const n = used.get(bucket) || 0;
      used.set(bucket, n + 1);
      c.points = quick ? [{ x: c.s.x, y: c.s.y }, { x: c.t.x, y: c.t.y }]
        : route(c.s, c.t, ((n % 7) - 3) * 8, c.waypoints, { boxes: obstacles, cell: inner });
    }
    if (!quick) {
      separate(lines, obstacles, inner);
      crossings(lines);
    }

    const corners = [...blocks, ...elements].flatMap((i) => [{ x: i.x, y: i.y }, { x: i.x + i.w, y: i.y + i.h }])
      .concat(lines.flatMap((l) => l.points), [{ x: cell.x, y: cell.y }, { x: cell.x + cell.w, y: cell.y + cell.h }]);
    const minX = Math.min(...corners.map((p) => p.x)) - MARGIN, minY = Math.min(...corners.map((p) => p.y)) - MARGIN;
    const view = {
      x: Math.floor(minX), y: Math.floor(minY),
      width: Math.ceil(Math.max(...corners.map((p) => p.x)) + MARGIN - minX),
      height: Math.ceil(Math.max(...corners.map((p) => p.y)) + MARGIN - minY),
    };
    return { pins, blocks, elements, slots, lines, cell, inner, depth, view, docked: boxes };
  }

  /*
   * A docked box (`d`, wanting `d.fixed`, kept between `lo` and `hi`: its corner), at the place
   * nearest to where it wants to be that keeps BLOCK_GAP / 2 off the `taken` boxes: between
   * them, or just past what is in the way (so it goes past `hi` only by as much as it must).
   */
  function freePlace(d, taken, lo, hi) {
    const gap = BLOCK_GAP / 2, eps = 0.5;
    const within = (v, a, b) => Math.max(a, Math.min(v, b));
    const want = { x: within(d.fixed.x, lo.x, hi.x), y: within(d.fixed.y, lo.y, hi.y) };
    const free = (x, y) => taken.every((p) => x >= p.x + p.w + gap - eps || x + d.w + gap - eps <= p.x || y >= p.y + p.h + gap - eps || y + d.h + gap - eps <= p.y);
    const xs = [want.x, lo.x, hi.x], ys = [want.y, lo.y, hi.y];
    for (const p of taken) {
      xs.push(p.x - d.w - gap, p.x + p.w + gap);
      ys.push(p.y - d.h - gap, p.y + p.h + gap);
    }
    let best = null;
    for (const x of xs) {
      for (const y of ys) {
        const far = (x - want.x) ** 2 + (y - want.y) ** 2;
        if ((!best || far < best.far) && free(x, y)) best = { far, x, y };
      }
    }
    return { x: (best || want).x, y: (best || want).y, w: d.w, h: d.h };
  }

  /* From one point to the next with horizontal and vertical runs: across first, or down first. */
  function orthogonal(from, to, acrossFirst) {
    if (Math.abs(from.x - to.x) < 0.5 || Math.abs(from.y - to.y) < 0.5) return [to];
    return acrossFirst ? [{ x: to.x, y: from.y }, to] : [{ x: from.x, y: to.y }, to];
  }

  /* Whether one score beats another: the first value that differs decides. */
  function better(a, b) {
    const i = a.findIndex((v, j) => v !== b[j]);
    return i >= 0 && a[i] < b[i];
  }

  /* Whether a segment passes through the inside of a box. */
  function crossesBox(a, b, box) {
    const x0 = Math.min(a.x, b.x), x1 = Math.max(a.x, b.x), y0 = Math.min(a.y, b.y), y1 = Math.max(a.y, b.y);
    return x1 > box.x + 0.5 && x0 < box.x + box.w - 0.5 && y1 > box.y + 0.5 && y0 < box.y + box.h - 0.5;
  }

  /*
   * The automatic route between two pins, from just outside one (s1) to just outside the other
   * (t1), among the L, Z and U shapes and their variants around the blocks nearby: one that
   * never doubles back, crosses no block and stays in the cell if there is one, then the one
   * with fewest turns, then the shortest. `scene` holds the blocks and the cell.
   */
  function shortestRoute(s, t, s1, t1, offset, scene) {
    const nearby = routeAmong(s, t, s1, t1, offset, scene, false);
    return nearby.score[0] === 0 ? nearby.middle : routeAmong(s, t, s1, t1, offset, scene, true).middle;
  }

  function routeAmong(s, t, s1, t1, offset, scene, everywhere) {
    const boxes = (scene && scene.boxes) || [s.blockBox, t.blockBox].filter(Boolean);
    const cell = scene && scene.cell;
    const room = STUB + Math.min(Math.abs(offset), CELL_PAD - STUB - 4); // around a block, still inside the cell
    const near = {
      x0: Math.min(s1.x, t1.x) - 2 * ROW, x1: Math.max(s1.x, t1.x) + 2 * ROW,
      y0: Math.min(s1.y, t1.y) - 2 * ROW, y1: Math.max(s1.y, t1.y) + 2 * ROW,
    };
    // Each coordinate once: a repeated one only repeats shapes already tried.
    const xs = new Set([(s1.x + t1.x) / 2 + offset, s1.x, t1.x]), ys = new Set([(s1.y + t1.y) / 2 + offset, s1.y, t1.y]);
    const far = everywhere ? 12 * ROW : 0; // looking everywhere: round anything up to this far off
    for (const box of boxes) {
      const own = box === s.blockBox || box === t.blockBox;
      if (!own && (box.x > near.x1 + far || box.x + box.w < near.x0 - far || box.y > near.y1 + far || box.y + box.h < near.y0 - far)) continue;
      xs.add(box.x - room).add(box.x + box.w + room);
      ys.add(box.y - room).add(box.y + box.h + room);
    }
    const outside = (p) => cell && (p.x < cell.x || p.x > cell.x + cell.w || p.y < cell.y || p.y > cell.y + cell.h);
    // A box the line is already in, just out of an end (a box too close to it), is crossed by
    // every shape: it does not count, or nothing would be clear and every line would be looked
    // for everywhere.
    const walls = boxes.filter((box) => !crossesBox(s1, s1, box) && !crossesBox(t1, t1, box));
    // How many boxes a run crosses, worked out once per run: the shapes share their runs.
    const crossing = new Map();
    const crosses = (a, b) => {
      const key = `${a.x},${a.y},${b.x},${b.y}`;
      let n = crossing.get(key);
      if (n === undefined) {
        n = 0;
        for (const box of walls) if (crossesBox(a, b, box)) n++;
        crossing.set(key, n);
      }
      return n;
    };
    let best = null;
    const consider = (middle) => {
      const path = [s, s1, ...middle, t1, t];
      if (!path.every((p, i) => i === 0 || Math.abs(p.x - path[i - 1].x) < 0.5 || Math.abs(p.y - path[i - 1].y) < 0.5)) return;
      const points = path.filter((p, i) => i === 0 || Math.abs(p.x - path[i - 1].x) >= 0.5 || Math.abs(p.y - path[i - 1].y) >= 0.5);
      // Never back over the run before.
      for (let i = 2; i < points.length; i++) {
        const a = points[i - 2], b = points[i - 1], c = points[i];
        if ((b.x - a.x) * (c.x - b.x) + (b.y - a.y) * (c.y - b.y) < 0) return;
      }
      // Blocked more than the best so far: it cannot beat it.
      const most = best ? best.score[0] : Infinity;
      let blocked = middle.filter(outside).length;
      for (let i = 1; i + 2 < points.length && blocked <= most; i++) blocked += crosses(points[i], points[i + 1]);
      if (blocked > most) return;
      const turns = simplify(points).length;
      const length = points.slice(1).reduce((sum, p, i) => sum + Math.abs(p.x - points[i].x) + Math.abs(p.y - points[i].y), 0);
      const score = [blocked, turns, length];
      if (!best || better(score, best.score)) best = { score, middle };
    };
    consider([]);
    consider([{ x: t1.x, y: s1.y }]);
    consider([{ x: s1.x, y: t1.y }]);
    for (const x of xs) consider([{ x, y: s1.y }, { x, y: t1.y }]);
    for (const y of ys) consider([{ x: s1.x, y }, { x: t1.x, y }]);
    for (const x of xs) {
      for (const y of ys) {
        consider([{ x, y: s1.y }, { x, y }, { x: t1.x, y }]);
        consider([{ x: s1.x, y }, { x, y }, { x, y: t1.y }]);
      }
    }
    // Looking everywhere, also the shapes with one more turn.
    // The first two runs out of s1, when both are there, are in every shape that starts with
    // them: blocked more than the best so far, none of those shapes can beat it.
    const hopeless = (p, q) => {
      if (!best || Math.abs(p.x - s1.x) + Math.abs(p.y - s1.y) < 0.5 || Math.abs(q.x - p.x) + Math.abs(q.y - p.y) < 0.5) return false;
      return (outside(p) ? 1 : 0) + (outside(q) ? 1 : 0) + crosses(s1, p) + crosses(p, q) > best.score[0];
    };
    if (everywhere) {
      for (const y of ys) {
        for (const a of xs) {
          const p = { x: a, y: s1.y }, q = { x: a, y };
          if (!hopeless(p, q)) for (const b of xs) consider([p, q, { x: b, y }, { x: b, y: t1.y }]);
        }
      }
      for (const x of xs) {
        for (const a of ys) {
          const p = { x: s1.x, y: a }, q = { x, y: a };
          if (!hopeless(p, q)) for (const b of ys) consider([p, q, { x, y: b }, { x: t1.x, y: b }]);
        }
      }
    }
    return best || { score: [0], middle: [{ x: t1.x, y: s1.y }] };
  }

  /*
   * Lines that run along the same track, side by side instead: runs of different lines on (or
   * within SPACING of) the same horizontal or vertical, where they overlap, are spread SPACING
   * apart, in the order of where they come from and go to so they do not cross each other. The
   * runs out of a pin and the lines people routed stay; a run is not moved where that would turn
   * a neighbouring run round or put it over a block.
   */
  function separate(lines, boxes, cell) {
    for (const horizontal of [true, false]) {
      const [at, along] = horizontal ? ["y", "x"] : ["x", "y"];
      const runs = [];
      for (const l of lines) {
        const p = l.points;
        for (let i = 0; i + 1 < p.length; i++) {
          if (Math.abs(p[i][at] - p[i + 1][at]) >= 0.5) continue;
          const movable = i > 0 && i + 2 < p.length && !l.waypoints.length;
          runs.push({ l, i, at: p[i][at], lo: Math.min(p[i][along], p[i + 1][along]), hi: Math.max(p[i][along], p[i + 1][along]), movable });
        }
      }
      runs.sort((a, b) => a.at - b.at);
      // Bundles: runs of different lines close enough, overlapping.
      const parent = runs.map((_, i) => i);
      const find = (i) => (parent[i] === i ? i : (parent[i] = find(parent[i])));
      for (let i = 0; i < runs.length; i++) {
        for (let j = i + 1; j < runs.length && runs[j].at - runs[i].at < SPACING; j++) {
          const a = runs[i], b = runs[j];
          if (a.l !== b.l && Math.min(a.hi, b.hi) - Math.max(a.lo, b.lo) > 1) parent[find(j)] = find(i);
        }
      }
      const bundles = new Map();
      runs.forEach((r, i) => bundles.set(find(i), [...(bundles.get(find(i)) || []), r]));
      for (const bundle of bundles.values()) {
        const moving = bundle.filter((r) => r.movable);
        if (bundle.length < 2 || !moving.length) continue;
        const staying = bundle.filter((r) => !r.movable);
        // Each line peels off without cutting the others: where one leaves the bundle first, it
        // runs on the side it turns to; where one joins it last, on the side it comes from.
        const ends = (r) => {
          const p = r.l.points, forward = p[r.i][along] < p[r.i + 1][along];
          const [loNext, hiNext] = forward ? [p[r.i - 1], p[r.i + 2]] : [p[r.i + 2], p[r.i - 1]];
          return { loTurn: Math.sign(loNext[at] - r.at), hiTurn: Math.sign(hiNext[at] - r.at) };
        };
        for (const r of moving) Object.assign(r, ends(r));
        moving.sort((a, b) => {
          if (Math.abs(a.hi - b.hi) > 0.5) return a.hi < b.hi ? a.hiTurn : -b.hiTurn;
          if (a.hiTurn !== b.hiTurn) return a.hiTurn - b.hiTurn;
          if (Math.abs(a.lo - b.lo) > 0.5) return a.lo > b.lo ? a.loTurn : -b.loTurn;
          return a.loTurn - b.loTurn;
        });
        // The corridor between the blocks on either side, along the whole bundle.
        const [size, across] = horizontal ? ["w", "h"] : ["h", "w"];
        const from = Math.min(...bundle.map((r) => r.lo)), to = Math.max(...bundle.map((r) => r.hi));
        const centre = staying.length ? staying[0].at : bundle.reduce((sum, r) => sum + r.at, 0) / bundle.length;
        // The cell's border is a wall too, short of the pads' first runs.
        let low = cell ? (horizontal ? cell.y : cell.x) + STUB / 2 : -Infinity;
        let high = cell ? (horizontal ? cell.y + cell.h : cell.x + cell.w) - STUB / 2 : Infinity;
        for (const box of boxes) {
          if (box[along] + box[size] <= from || box[along] >= to) continue;
          if (box[at] + box[across] <= centre) low = Math.max(low, box[at] + box[across] + 4);
          else if (box[at] >= centre) high = Math.min(high, box[at] - 4);
        }
        const count = bundle.length;
        const step = Number.isFinite(high - low) && (count - 1) * SPACING > high - low ? Math.max(2, (high - low) / (count - 1)) : SPACING;
        let tracks;
        if (!staying.length) {
          const half = ((count - 1) * step) / 2;
          const middle = Math.min(Math.max(centre, low + half), high - half);
          tracks = moving.map((_, k) => middle + (k - (count - 1) / 2) * step);
        } else {
          // Around the runs that stay, nearest first, inside the corridor, then in order.
          const taken = staying.map((r) => r.at);
          const free = [];
          for (let k = 1; free.length < moving.length && k < 4 * count; k++) {
            for (const d of [-k * step, k * step]) {
              const track = centre + d;
              if (free.length < moving.length && track > low && track < high && taken.every((t) => Math.abs(t - track) >= step - 0.5)) free.push(track);
            }
          }
          tracks = free.sort((p, q) => p - q);
        }
        moving.forEach((r, k) => {
          const p = r.l.points, a = p[r.i], b = p[r.i + 1], before = p[r.i - 1], after = p[r.i + 2];
          const track = tracks[k];
          if (track === undefined) return;
          // The runs on either side keep their direction and some length, and nothing goes over a block.
          const keeps = (end, next) => {
            const was = next[at] - end[at], now = next[at] - track;
            return Math.sign(was) === Math.sign(now) && Math.abs(now) >= 4;
          };
          if (!keeps(a, before) || !keeps(b, after)) return;
          const moved = (q) => ({ ...q, [at]: track });
          const touched = [[before, moved(a)], [moved(a), moved(b)], [moved(b), after]];
          if (touched.some(([u, v]) => boxes.some((box) => crossesBox(u, v, box)))) return;
          a[at] = track;
          b[at] = track;
        });
      }
    }
  }

  /*
   * A line from one end point to another, leaving and entering each along its normal. Without
   * waypoints it takes the automatic route; with them, it passes through each in turn.
   */
  function route(s, t, offset, waypoints, scene) {
    const out = (p) => ({ x: p.x + p.nx * STUB, y: p.y + p.ny * STUB });
    const s1 = out(s), t1 = out(t);
    const points = [{ x: s.x, y: s.y }, s1];
    if (waypoints && waypoints.length) {
      // Out of the start: on along its normal, or, for a waypoint behind it, turn at once.
      const behind = (w) => (w.x - s1.x) * s.nx + (w.y - s1.y) * s.ny < 0;
      let last = s1;
      let across = s.ny !== 0 ? behind(waypoints[0]) : !behind(waypoints[0]);
      for (const w of waypoints) {
        points.push(...orthogonal(last, w, across));
        // Keep turning: after a run across, go down next, and the other way round.
        across = Math.abs(points[points.length - 1].y - points[points.length - 2].y) >= 0.5;
        last = w;
      }
      // Into the far end from outside it, so the last run never doubles back over the pin.
      const ahead = (last.x - t1.x) * t.nx + (last.y - t1.y) * t.ny > 0;
      points.push(...orthogonal(last, t1, t.ny !== 0 ? ahead : !ahead));
    } else {
      points.push(...shortestRoute(s, t, s1, t1, offset, scene));
    }
    points.push(t1, { x: t.x, y: t.y });
    return simplify(points);
  }

  /*
   * The automatic layout, by ELK's layered algorithm (elkjs).
   *
   * 1. Blocks and pads as nodes in columns in the order the light goes: where each port's light
   *    passes. Each pad goes on the side of the cell nearest to where it landed (an unlinked one
   *    on the left for the front, on the right for the rear).
   * 2. Each block's pin faces what it is linked to: the side of the cell its pad is on, or the
   *    side of its block towards the other block. The pins along a side follow the order of what
   *    they face, so their lines run side by side.
   * 3. ELK again, with every pin where it faces, places the blocks; the pads go on the border
   *    next to where ELK put them, one after another along each side. Lines take the shortest
   *    orthogonal route.
   *
   * To lay out only the inside, the pads staying where people put them, see `layoutInside`.
   */
  const ELK_SIDES = { left: "WEST", right: "EAST", top: "NORTH", bottom: "SOUTH" };
  const ELK_OPTIONS = {
    "elk.algorithm": "layered",
    "elk.direction": "RIGHT",
    "elk.edgeRouting": "ORTHOGONAL",
    "elk.separateConnectedComponents": "false",
    "elk.spacing.nodeNode": String(BLOCK_GAP),
    "elk.spacing.edgeEdge": "8",
    "elk.spacing.edgeNode": "16",
    "elk.layered.spacing.nodeNodeBetweenLayers": String(COLUMN_GAP),
    "elk.layered.spacing.edgeNodeBetweenLayers": String(STUB + 8),
    "elk.layered.spacing.edgeEdgeBetweenLayers": "8",
    "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
    "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
  };

  /* The ELK port of a line's end: a block's pin, or a pad's slot. */
  const portOf = (end) => (onPad(end) ? `slot:${slotOf(end).key}` : `pin:${end.id}`);
  /* Lines as ELK edges, the way the light goes (out of a block into a Tx). */
  const againstLight = (c) => "lane" in c.s && c.s.lane === "out";

  /* Blocks (their pins on their sides, or where `places` puts them) and pads as nodes. */
  function flowGraph(m, lines, places) {
    const pad = (e) => ({ id: e.key, width: e.vw, height: e.vh, layoutOptions: { "elk.portConstraints": "FREE" },
      ports: e.slots.map((s) => ({ id: `slot:${s.key}`, width: 0, height: 0 })) });
    const block = (b) => ({
      id: b.key, width: b.w, height: b.h,
      layoutOptions: { "elk.portConstraints": places ? "FIXED_POS" : "FIXED_SIDE" },
      ports: [...b.ins, ...b.outs, ...b.digital].map((p) => {
        const place = places ? places[p.id] : { side: naturalSide(p) };
        const port = { id: `pin:${p.id}`, width: 0, height: 0, layoutOptions: { "elk.port.side": ELK_SIDES[place.side] } };
        if (places) {
          const at = onSide({ x: 0, y: 0, w: b.w, h: b.h }, place.side, place.fraction);
          Object.assign(port, { x: at.x, y: at.y });
        }
        return port;
      }),
    });
    return {
      id: "root",
      layoutOptions: ELK_OPTIONS,
      children: [
        ...m.elements.filter((e) => e.side === "front").map(pad),
        ...[...m.blocks].sort((a, b) => natural(a.name, b.name)).map(block),
        ...m.elements.filter((e) => e.side !== "front").map(pad),
      ],
      edges: lines.map((c) => {
        const [s, t] = againstLight(c) ? [c.t, c.s] : [c.s, c.t];
        return { id: c.key, sources: [portOf(s)], targets: [portOf(t)] };
      }),
    };
  }

  /* The side of the cell each pad goes on, from where ELK put it. */
  function padSides(m, lines, nodes) {
    const all = [...nodes.values()];
    const minX = Math.min(...all.map((c) => c.x)), maxX = Math.max(...all.map((c) => c.x + c.width));
    const minY = Math.min(...all.map((c) => c.y)), maxY = Math.max(...all.map((c) => c.y + c.height));
    const w = Math.max(1, maxX - minX), h = Math.max(1, maxY - minY);
    const linked = new Set(lines.flatMap((c) => [c.s, c.t]).filter(onPad).map((end) => slotOf(end).element.key));
    const sides = new Map();
    for (const e of m.elements) {
      const n = nodes.get(e.key);
      const cx = n.x + n.width / 2, cy = n.y + n.height / 2;
      let side = e.side === "front" ? "left" : "right";
      if (linked.has(e.key)) {
        const near = [["left", (cx - minX) / w], ["right", (maxX - cx) / w], ["top", (cy - minY) / h], ["bottom", (maxY - cy) / h]];
        near.sort((a, b) => a[1] - b[1]);
        side = near[0][0];
      }
      sides.set(e.key, side);
    }
    return sides;
  }

  /*
   * Where each block's pin goes, facing what it is linked to: {pin id: {side, fraction}}. Sets
   * each block's shape to fit.
   */
  function facePins(m, lines, nodes, sides) {
    const centre = (key) => {
      const n = nodes.get(key);
      return { x: n.x + n.width / 2, y: n.y + n.height / 2 };
    };
    const wish = new Map(); // pin id → {side, along}
    for (const c of lines) {
      for (const [end, other] of [[c.s, c.t], [c.t, c.s]]) {
        if (onPad(end) || wish.has(end.id)) continue;
        const here = centre(end.blockBox.key);
        let side, there;
        if (onPad(other)) {
          const slot = slotOf(other), pad = nodes.get(slot.element.key);
          side = sides.get(slot.element.key);
          there = { x: pad.x + pad.width / 2 + slot.index, y: pad.y + slotAlong("left", slot.index, slot.element.scale) };
        } else if (other.blockBox === end.blockBox) {
          continue;
        } else {
          there = centre(other.blockBox.key);
          const dx = there.x - here.x, dy = there.y - here.y;
          side = Math.abs(dx) >= Math.abs(dy) ? (dx > 0 ? "right" : "left") : (dy > 0 ? "bottom" : "top");
        }
        wish.set(end.id, { side, along: upright(side) ? there.y : there.x });
      }
    }
    const places = {};
    for (const b of m.blocks) {
      const sideOf = (p) => (wish.get(p.id) || { side: naturalSide(p) }).side;
      shape(b, sideOf);
      for (const [side, list] of Object.entries(b.bySide)) {
        const along = (p) => (wish.get(p.id) || { along: Infinity }).along;
        [...list].sort((p, q) => along(p) - along(q) || natural(p.name, q.name)).forEach((p, i) => (places[p.id] = rowPlace(b, side, i)));
      }
    }
    return places;
  }

  /*
   * The automatic layout as defaults for `layout`: {items, pins, pads, lines}, in whole pixels.
   * With `keep` ({pads, items, cell}: where the pads, the blocks and the cell are now), only the
   * inside, the pads staying where they are.
   */
  async function autoLayout(data, elk, keep) {
    const m = measure(data);
    const lines = lineList(data, m);
    const nodesOf = (result) => new Map(result.children.map((c) => [c.id, c]));
    if (keep) return layoutInside(m, lines, keep);
    const first = nodesOf(await elk.layout(flowGraph(m, lines, null)));
    const sides = padSides(m, lines, first);
    const places = facePins(m, lines, first, sides);
    const nodes = nodesOf(await elk.layout(flowGraph(m, lines, places)));

    // Room outside the cell for the pads on its left and on its top.
    const onSideOf = (side) => m.elements.filter((e) => sides.get(e.key) === side);
    const ox = Math.ceil(MARGIN + Math.max(0, ...onSideOf("left").map((e) => e.vw)));
    const oy = Math.ceil(MARGIN + Math.max(0, ...onSideOf("top").map((e) => e.hh)));
    const items = {};
    for (const b of m.blocks) {
      const n = nodes.get(b.key);
      items[b.key] = { x: Math.round(n.x + ox), y: Math.round(n.y + oy) };
    }
    // Each pad centred on where ELK put it, one after another along its side.
    const pads = {};
    for (const side of Object.keys(SIDES)) {
      const centreOf = (e) => {
        const n = nodes.get(e.key);
        return upright(side) ? n.y + n.height / 2 + oy : n.x + n.width / 2 + ox;
      };
      let end = -Infinity;
      for (const e of onSideOf(side).sort((a, b) => centreOf(a) - centreOf(b))) {
        const at = Math.max(Math.round(centreOf(e) - padLength(e, side) / 2), end + PAD_GAP, 0);
        pads[e.key] = { side, at };
        end = at + padLength(e, side);
      }
    }
    return { items, pins: places, pads, lines: {} };
  }

  /*
   * The inside laid out again between pads that stay, as a chip is placed between its I/O pads:
   * each block where what it is linked to pulls it (`pull`), the blocks apart (`legalize`), each
   * pin facing what it is linked to (which may make its block bigger), and the blocks apart
   * again at their final size. The drawing may move as a whole, pads too, never along a side.
   */
  function layoutInside(m, lines, keep) {
    const { centre, pulls } = pull(m, lines, keep);
    const first = legalize(m, keep, centre, pulls);
    const { x, y, w, h } = first.cell;
    const here = new Map();
    for (const b of m.blocks) here.set(b.key, { ...first.items[b.key], width: b.w, height: b.h });
    for (const e of m.elements) {
      const { side, at } = first.pads[e.key];
      const length = padLength(e, side);
      here.set(e.key, {
        left: { x: x - 1, y: at, width: 1, height: length }, right: { x: x + w, y: at, width: 1, height: length },
        top: { x: at, y: y - 1, width: length, height: 1 }, bottom: { x: at, y: y + h, width: length, height: 1 },
      }[side]);
    }
    const places = facePins(m, lines, here, new Map(m.elements.map((e) => [e.key, first.pads[e.key].side])));
    const centres = new Map(m.blocks.map((b) => [b.key, { x: first.items[b.key].x + b.w / 2, y: first.items[b.key].y + b.h / 2 }]));
    const final = legalize(m, { ...keep, pads: first.pads, cell: first.cell }, centres, pulls);
    return { items: final.items, pins: places, pads: final.pads, lines: {} };
  }

  /*
   * Where each block is pulled, the pads fixed: the average of the places of what it is linked
   * to (quadratic placement, by repeated averaging). Returns {centre, pulls}.
   */
  function pull(m, lines, keep) {
    const { x, y, w, h } = keep.cell;
    const centre = new Map(m.blocks.map((b) => [b.key, { x: keep.items[b.key].x + b.w / 2, y: keep.items[b.key].y + b.h / 2 }]));
    const fixed = (end) => {
      const slot = slotOf(end), { side, at } = keep.pads[slot.element.key];
      const along = at + slotAlong(side, slot.index, slot.element.scale);
      return { left: { x, y: along }, right: { x: x + w, y: along }, top: { x: along, y }, bottom: { x: along, y: y + h } }[side];
    };
    const pulls = new Map(m.blocks.map((b) => [b.key, []]));
    for (const c of lines) {
      const [a, b] = [c.s, c.t];
      if (!onPad(a) && !onPad(b)) {
        if (a.blockBox === b.blockBox) continue;
        pulls.get(a.blockBox.key).push(() => centre.get(b.blockBox.key));
        pulls.get(b.blockBox.key).push(() => centre.get(a.blockBox.key));
      } else if (!onPad(a) || !onPad(b)) {
        const [block, pad] = onPad(a) ? [b, a] : [a, b];
        const at = fixed(pad);
        pulls.get(block.blockBox.key).push(() => at);
      }
    }
    for (let round = 0; round < 200; round++) {
      for (const b of m.blocks) {
        const list = pulls.get(b.key);
        if (!list.length) continue;
        const points = list.map((f) => f());
        centre.set(b.key, { x: points.reduce((sum, p) => sum + p.x, 0) / points.length, y: points.reduce((sum, p) => sum + p.y, 0) / points.length });
      }
    }
    return { centre, pulls };
  }

  /*
   * The blocks apart, as a chip's legalizer does: each block, the most linked first, to the
   * free place nearest to where it wants to be (`centre`); then the drawing moved as a whole,
   * pads too, so that nothing is off it. Returns {items, pads, cell}.
   */
  function legalize(m, keep, centre, pulls) {
    const want = m.blocks.map((b) => ({ key: b.key, w: b.w + BLOCK_GAP, h: b.h + BLOCK_GAP, ...centre.get(b.key), links: pulls.get(b.key).length }));
    want.sort((p, q) => q.links - p.links || natural(p.key, q.key));
    const taken = [];
    const free = (c, box) => taken.every((p) => Math.abs(p.x - c.x) >= (p.w + box.w) / 2 - 0.01 || Math.abs(p.y - c.y) >= (p.h + box.h) / 2 - 0.01);
    for (const box of want) {
      const xs = [box.x], ys = [box.y];
      for (const p of taken) {
        xs.push(p.x - (p.w + box.w) / 2, p.x + (p.w + box.w) / 2);
        ys.push(p.y - (p.h + box.h) / 2, p.y + (p.h + box.h) / 2);
      }
      let best = null;
      for (const cx of xs) {
        for (const cy of ys) {
          const d = (cx - box.x) ** 2 + (cy - box.y) ** 2;
          if ((!best || d < best.d) && free({ x: cx, y: cy }, box)) best = { d, x: cx, y: cy };
        }
      }
      taken.push({ ...box, x: best.x, y: best.y });
    }
    // All together, pads too, never off the drawing.
    const dx = Math.max(0, MARGIN + CELL_PAD - Math.min(...taken.map((box) => box.x - box.w / 2)));
    const dy = Math.max(0, MARGIN + CELL_PAD - Math.min(...taken.map((box) => box.y - box.h / 2)));
    const items = {};
    for (const box of taken) {
      const b = m.blocks.find((block) => block.key === box.key);
      items[b.key] = { x: Math.round(box.x - b.w / 2 + dx), y: Math.round(box.y - b.h / 2 + dy) };
    }
    const pads = {};
    for (const [key, { side, at }] of Object.entries(keep.pads)) pads[key] = { side, at: Math.round(at + (upright(side) ? dy : dx)) };
    return { items, pads, cell: { ...keep.cell, x: keep.cell.x + dx, y: keep.cell.y + dy } };
  }

  /*
   * The defaults on top of a saved layout. Saved blocks stay where they are; one added since goes
   * where ELK put it next to a saved block it is linked to, moved down until it overlaps nothing.
   * A line to something moved like that takes the shortest route. Pads keep ELK's place, after
   * the saved ones along their side.
   */
  function settle(auto, saved, data) {
    const savedItems = (saved && saved.items) || {};
    if (!auto || !Object.keys(savedItems).length) return auto;
    const m = measure(data);
    const sizes = new Map(m.blocks.map((b) => [b.key, b]));
    const lines = lineList(data, m);
    const partners = new Map();
    for (const c of lines) {
      const a = itemOf(c.s), b = itemOf(c.t);
      partners.set(a, [...(partners.get(a) || []), b]);
      partners.set(b, [...(partners.get(b) || []), a]);
    }
    const boxes = Object.entries(savedItems).filter(([key]) => sizes.has(key))
      .map(([key, at]) => ({ x: at.x, y: at.y, w: sizes.get(key).w, h: sizes.get(key).h }));
    const hits = (at, item) => boxes.find((b) => at.x < b.x + b.w + BLOCK_GAP && at.x + item.w + BLOCK_GAP > b.x
      && at.y < b.y + b.h + BLOCK_GAP && at.y + item.h + BLOCK_GAP > b.y);
    const result = { ...auto, items: { ...auto.items }, lines: { ...auto.lines } };
    const moved = new Set();
    for (const b of m.blocks) {
      const own = auto.items[b.key];
      if (savedItems[b.key] || !own) continue;
      const anchor = (partners.get(b.key) || []).find((key) => savedItems[key] && auto.items[key]);
      const dx = anchor ? savedItems[anchor].x - auto.items[anchor].x : 0;
      const dy = anchor ? savedItems[anchor].y - auto.items[anchor].y : 0;
      const at = { x: Math.max(0, own.x + dx), y: Math.max(0, own.y + dy) };
      for (let hit = hits(at, b); hit; hit = hits(at, b)) at.y = hit.y + hit.h + BLOCK_GAP;
      boxes.push({ ...at, w: b.w, h: b.h });
      result.items[b.key] = at;
      if (at.x !== own.x || at.y !== own.y) moved.add(b.key);
    }
    for (const c of lines) {
      if (moved.has(itemOf(c.s)) || moved.has(itemOf(c.t))) delete result.lines[c.key];
    }
    return result;
  }

  /* What people arranged, from the saved JSON, and back: saving keeps everything as it is shown. */
  function fromSaved(positions) {
    const arrangement = { items: {}, pins: {}, pads: {}, lines: {} };
    for (const [key, value] of Object.entries(positions || {})) {
      const [kind, ...rest] = key.split(":");
      if (kind === "pin") {
        const id = rest.join(":"); // a pin row's id, or an ODU block's port (`odu-3-if-12`)
        arrangement.pins[pinId(id)] = { side: value[0], fraction: value[1] };
      }
      else if (kind === "line") arrangement.lines[rest.join(":")] = value.map(([x, y]) => ({ x, y }));
      else if (kind === "block") arrangement.items[key] = { x: value[0], y: value[1] };
      else if (SIDES[value[0]]) arrangement.pads[key] = { side: value[0], at: value[1] };
    }
    return arrangement;
  }

  function toSaved(g) {
    const positions = {};
    for (const b of g.blocks) positions[b.key] = [Math.round(b.x), Math.round(b.y)];
    for (const e of g.elements) positions[e.key] = [e.padSide, Math.max(0, Math.round(e.at))];
    for (const b of g.blocks) {
      for (const [list] of PIN_SIDES) for (const p of b[list]) positions[`pin:${p.id}`] = [p.place.side, p.place.fraction];
    }
    for (const c of g.lines) {
      if (c.waypoints.length) positions[`line:${c.key}`] = c.waypoints.map((p) => [Math.max(0, Math.round(p.x)), Math.max(0, Math.round(p.y))]);
    }
    return positions;
  }

  /*
   * Drawing, shared with the site diagram.
   */

  /* A slot's glyph, drawn on its pad between the slot and the border. */
  function glyph(parent, slot, cls) {
    const { nx, ny } = slot;
    const k = (slot.element && slot.element.scale) || 1;
    const x = slot.x - nx * (GLYPH + 3) * k, y = slot.y - ny * (GLYPH + 3) * k;
    const shape = () => {
      if (slot.lane === "digital") {
        return el("polygon", { points: `${x},${y - GLYPH} ${x + GLYPH},${y} ${x},${y + GLYPH} ${x - GLYPH},${y}`, class: cls }, parent);
      }
      if (slot.lane === "bidi") {
        // `<>` (or `∧∨` on the top and bottom): one fibre, both ways.
        const d = ny === 0
          ? `M${x - 1},${y - GLYPH} L${x - GLYPH},${y} L${x - 1},${y + GLYPH} M${x + 1},${y - GLYPH} L${x + GLYPH},${y} L${x + 1},${y + GLYPH}`
          : `M${x - GLYPH},${y - 1} L${x},${y - GLYPH} L${x + GLYPH},${y - 1} M${x - GLYPH},${y + 1} L${x},${y + GLYPH} L${x + GLYPH},${y + 1}`;
        return el("path", { d, class: cls }, parent);
      }
      // The way the light goes across the unit's border: Rx points into the unit, Tx out of it.
      // A slot's normal points where its lines come in: out of the unit on a closed box seen
      // from outside (`outward`), into it on the tab.
      const out = slot.element && slot.element.outward ? 1 : -1;
      const dir = (slot.lane === "in" ? -1 : 1) * out;
      if (ny === 0) {
        const tip = x + dir * nx * GLYPH, back = x - dir * nx * GLYPH;
        return el("polyline", { points: `${back},${y - GLYPH} ${tip},${y} ${back},${y + GLYPH}`, class: cls }, parent);
      }
      const tip = y + dir * ny * GLYPH, back = y - dir * ny * GLYPH;
      return el("polyline", { points: `${x - GLYPH},${back} ${x},${tip} ${x + GLYPH},${back}`, class: cls }, parent);
    };
    const node = shape();
    // A smaller pad's glyph: drawn at full size, then scaled about its middle (strokes too).
    if (k !== 1) node.setAttribute("transform", scaleAbout(k, x, y));
    return node;
  }

  const scaleAbout = (k, x, y) => `matrix(${k} 0 0 ${k} ${x * (1 - k)} ${y * (1 - k)})`;

  /* The arrow next to a pin, dragged to connect it: it points out along the pin's normal. */
  function arrow(parent, p) {
    const hx = p.x + p.nx * HANDLE, hy = p.y + p.ny * HANDLE;
    const g = el("g", { class: "dwdm-arrow" }, parent);
    el("circle", { cx: hx, cy: hy, r: 7, class: "dwdm-arrow-hit" }, g);
    const a = 4, ex = p.nx || 0, ey = p.ny || 0;
    const tip = { x: hx + ex * a, y: hy + ey * a };
    const left = { x: hx - ex * a - ey * a, y: hy - ey * a + ex * a };
    const right = { x: hx - ex * a + ey * a, y: hy - ey * a - ex * a };
    el("polygon", { points: `${tip.x},${tip.y} ${left.x},${left.y} ${right.x},${right.y}`, class: "dwdm-arrow-head" }, g);
    return g;
  }

  /* Pin names sit inside the block, next to the pin. */
  function pinLabel(parent, p) {
    const at = {
      left: [p.x + 10, p.y, "start"], right: [p.x - 10, p.y, "end"],
      top: [p.x, p.y + 12, "middle"], bottom: [p.x, p.y - 12, "middle"],
    }[p.side];
    text(parent, at[0], at[1], p.name, "dwdm-pin-name", at[2]);
  }

  /*
   * A pad: its box, its name on the outside, and its slots' labels next to their glyphs. An
   * `outward` pad (the site diagram's closed boxes, seen from outside) is the reverse: its glyphs
   * on the border, its labels and name inside them, laid out as a pad on the opposite side.
   */
  function drawPad(parent, e, title) {
    const group = el("g", { class: `dwdm-element dwdm-${e.kind.replace(".", "-")}` }, parent);
    // A smaller pad is drawn at full size about its corner, then scaled down: text and strokes too.
    const k = e.scale || 1;
    if (k !== 1) group.setAttribute("transform", scaleAbout(k, e.x, e.y));
    const w = e.w / k, h = e.h / k;
    const full = (p) => ({ x: e.x + (p.x - e.x) / k, y: e.y + (p.y - e.y) / k });
    const box = el("rect", { x: e.x, y: e.y, width: w, height: h, rx: 4, class: "dwdm-element-box dwdm-movable" }, group);
    box.dataset.key = e.key;
    el("title", {}, box).textContent = title || `${e.kind_label} ${e.name}: drag along the border to move, double-click to open`;
    // A cage holding a module: its frame, the module drawn in it says the rest.
    if (e.holds) return group;
    const side = e.outward ? OPPOSITE[e.padSide] : e.padSide;
    // The name along the pad's length, on its outer side (running up the page on a standing pad).
    const name = {
      left: [e.x + ELEMENT_HEADER / 2 + 1, e.y + h / 2],
      right: [e.x + w - ELEMENT_HEADER / 2, e.y + h / 2],
      top: [e.x + w / 2, e.y + ELEMENT_HEADER / 2 + 1],
      bottom: [e.x + w / 2, e.y + h - ELEMENT_HEADER / 2],
    }[side];
    const label = text(group, name[0], name[1], e.name, "dwdm-element-name dwdm-movable", "middle");
    label.dataset.key = e.key;
    if (upright(side)) label.setAttribute("transform", `rotate(-90 ${name[0]} ${name[1]})`);
    const gap = 2 * GLYPH + 10;
    for (const slot of e.slots) {
      if (!slot.text) continue;
      const s = full(slot);
      if (side === "left") text(group, s.x - gap, s.y, slot.text, "dwdm-slot-label", "end");
      else if (side === "right") text(group, s.x + gap, s.y, slot.text, "dwdm-slot-label", "start");
      else {
        // Upright, reading away from the border.
        const y = side === "top" ? s.y - gap : s.y + gap;
        text(group, s.x, y, slot.text, "dwdm-slot-label", side === "top" ? "start" : "end").setAttribute("transform", `rotate(-90 ${s.x} ${y})`);
      }
    }
    return group;
  }

  /*
   * Boxes ({x, y, w, h}) lined up within their bounding box ("left", "center", "right", "top",
   * "middle", "bottom"), or spread evenly ("vertical", "horizontal") between the first and the
   * last, at least `gap` apart. Changes their x and y in place.
   */
  const SPREADS = ["vertical", "horizontal"];
  function arrange(boxes, how, gap) {
    if (boxes.length < 2) return boxes;
    const x0 = Math.min(...boxes.map((b) => b.x)), x1 = Math.max(...boxes.map((b) => b.x + b.w));
    const y0 = Math.min(...boxes.map((b) => b.y)), y1 = Math.max(...boxes.map((b) => b.y + b.h));
    const set = {
      left: (b) => (b.x = x0), center: (b) => (b.x = (x0 + x1) / 2 - b.w / 2), right: (b) => (b.x = x1 - b.w),
      top: (b) => (b.y = y0), middle: (b) => (b.y = (y0 + y1) / 2 - b.h / 2), bottom: (b) => (b.y = y1 - b.h),
    }[how];
    if (set) {
      boxes.forEach(set);
    } else if (SPREADS.includes(how)) {
      const [at, size] = how === "vertical" ? ["y", "h"] : ["x", "w"];
      const order = [...boxes].sort((a, b) => a[at] - b[at]);
      const start = order[0][at], end = Math.max(...order.map((b) => b[at] + b[size]));
      const space = Math.max(gap, (end - start - order.reduce((sum, b) => sum + b[size], 0)) / (order.length - 1));
      let next = start;
      for (const b of order) {
        b[at] = next;
        next += b[size] + space;
      }
    }
    for (const b of boxes) Object.assign(b, { x: Math.round(b.x), y: Math.round(b.y) });
    return boxes;
  }

  const api = {
    arrange, SPREADS,
    layout, measure, shape, naturalSide, autoLayout, settle, lineList, route, separate, slotKey, nearestSide, onSide, fromSaved, toSaved,
    upright, padLength, fullLength, slotAlong,
    glyph, arrow, pinLabel, drawPad, sizePad, SIDES, ELEMENT_HEADER,
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
    return;
  }
  root.DwdmOptical = api;

  /*
   * The page.
   */


  function start(container) {
    const data = JSON.parse(document.getElementById(container.dataset.dwdmDiagram).textContent);
    const panel = container.closest(".card");
    const errorBox = panel.querySelector(".dwdm-diagram-error");
    const buttons = {};
    for (const name of ["undo", "auto", "inside", "save", "discard", "reset", "reset-route"]) buttons[name] = panel.querySelector(`[data-dwdm-layout=${name}]`);
    const saved = fromSaved(data.layout && data.layout.positions);
    const copy = (a) => ({
      items: { ...a.items }, pins: { ...a.pins }, pads: { ...a.pads },
      lines: Object.fromEntries(Object.entries(a.lines).map(([k, v]) => [k, v.map((p) => ({ ...p }))])),
    });
    let arrangement = copy(saved);
    let auto = null; // ELK's layout, once it is done
    let defaults = null; // ELK's layout on top of the saved one
    let dirty = false;
    let g = null;
    let svg = null;
    let overlay = null;
    let selected = null; // a key: block:, port:/connector: (a pad), pin:<id>, line:<key>
    let picked = new Set(); // blocks picked together (two or more), to align or move at once
    const history = []; // what the arrangement was before each change, for Undo

    /* Kept before each change, so Undo can go back to it. */
    function remember() {
      history.push({ arrangement: copy(arrangement), defaults, dirty });
      if (history.length > 100) history.shift();
    }

    function undo() {
      const last = history.pop();
      if (!last) return;
      ({ arrangement, defaults, dirty } = last);
      selected = null;
      picked = new Set();
      draw();
      showButtons();
    }
    const aligns = panel.querySelector("[data-dwdm-aligns]");
    const canConnect = Boolean(data.links_api || data.pins_api);
    const elk = root.ELK ? new root.ELK() : null;

    // The camera, as on the site diagram; its keys while the pointer is over the canvas.
    let hovered = false;
    container.parentElement.addEventListener("pointerenter", () => (hovered = true));
    container.parentElement.addEventListener("pointerleave", () => (hovered = false));
    const view = common.camera(container, {
      svg: () => g && svg,
      extent: () => g && { x: g.view.x, y: g.view.y, w: g.view.width, h: g.view.height },
      focus: () => {
        const keys = selected ? [selected] : [...picked];
        const boxes = keys.flatMap((key) => [...svg.querySelectorAll(`[data-key="${CSS.escape(key)}"]`)])
          .map((n) => n.getBBox()).filter((b) => b.width || b.height);
        if (!boxes.length) return null;
        const x = Math.min(...boxes.map((b) => b.x)), y = Math.min(...boxes.map((b) => b.y));
        return { x, y, w: Math.max(...boxes.map((b) => b.x + b.width)) - x, h: Math.max(...boxes.map((b) => b.y + b.height)) - y };
      },
      keys: (event) => hovered || event.key === "Escape",
      controls: panel,
    });

    function showError(message) {
      errorBox.textContent = message;
      errorBox.classList.remove("d-none");
    }

    function showButtons() {
      const toggle = (name, show) => buttons[name] && buttons[name].classList.toggle("d-none", !show);
      toggle("undo", history.length > 0);
      toggle("auto", Boolean(auto));
      toggle("inside", Boolean(auto) && data.blocks.length > 0 && data.elements.length > 0);
      toggle("save", dirty && data.can_save_layout);
      toggle("discard", dirty);
      toggle("reset", !dirty && data.can_reset_layout);
      const line = selected && selected.startsWith("line:") && arrangement.lines[selected.slice(5)];
      toggle("reset-route", Boolean(line && line.length));
      if (aligns) aligns.classList.toggle("d-none", picked.size < 2);
    }

    function changed() {
      dirty = true;
      draw();
      showButtons();
    }

    const urlOf = (key) => {
      if (!key) return null;
      if (key.startsWith("pin:")) return (g.pins.get(pinId(key.slice(4))) || {}).url;
      if (key.startsWith("line:")) return (g.lines.find((l) => l.key === key.slice(5)) || {}).url;
      return ([...g.blocks, ...g.elements].find((i) => i.key === key) || {}).url;
    };

    function draw() {
      container.replaceChildren();
      if (!data.blocks.length && !data.elements.length) {
        svg = el("svg", { width: 300, height: 40 }, container);
        text(svg, MARGIN, 20, "No blocks, ports or interfaces yet.", "dwdm-empty");
        return;
      }
      g = layout(data, arrangement, defaults);
      svg = el("svg", { width: "100%", height: "100%" }, container);
      if (canConnect) svg.classList.add("dwdm-can-link");

      // The cell, then the pads and the blocks, then the lines, then the pins and slots on top.
      el("rect", { x: g.cell.x, y: g.cell.y, width: g.cell.w, height: g.cell.h, rx: 8, class: "dwdm-cell" }, svg);
      for (const e of g.elements) drawPad(svg, e);
      for (const b of g.blocks) {
        const group = el("g", {}, svg);
        const box = el("rect", { x: b.x, y: b.y, width: b.w, height: b.h, rx: 6, class: "dwdm-block-box dwdm-movable" }, group);
        box.dataset.key = b.key;
        el("title", {}, box).textContent = `${b.name}: ${b.type}. Drag to move, double-click to open.`;
        for (const [y, label, cls] of [[b.y + b.top + 13, b.name, "dwdm-block-name"], [b.y + b.top + 27, b.type, "dwdm-block-type"]]) {
          const t = text(group, b.x + 10, y, label, `${cls} dwdm-movable`);
          t.dataset.key = b.key;
        }
        if (b.add_pin_url) {
          const add = el("a", { href: b.add_pin_url }, group);
          el("title", {}, add).textContent = `Add a pin to ${b.name}`;
          text(add, b.x + b.w - 12, b.y + b.top + 14, "+", "dwdm-add-pin", "middle");
        }
        for (const p of [...b.ins, ...b.outs, ...b.digital]) pinLabel(group, p);
      }
      const lineLayer = el("g", {}, svg);
      for (const c of g.lines) {
        const group = el("g", { class: "dwdm-line" }, lineLayer);
        const d = pathOf(c.points, c.jumps);
        const hit = el("path", { d, class: "dwdm-link-hit" }, group);
        el("path", { d, class: "dwdm-link" + c.cls }, group);
        el("title", {}, hit).textContent = `${c.title}: click to edit its route, double-click to open`;
        hit.dataset.key = `line:${c.key}`;
        group.dataset.key = `line:${c.key}`;
      }
      for (const s of g.slots.values()) {
        const own = s.pin && !s.pin.block;
        const held = s.pin || (s.lane === "digital" && s.element.transceiver);
        const cls = `dwdm-slot dwdm-slot-${s.lane}${held ? "" : " dwdm-free"}${own ? " dwdm-own" : ""}`;
        const group = el("g", { class: "dwdm-pin-group" }, svg);
        const node = glyph(group, s, cls);
        const trx = s.lane === "digital" && s.element.transceiver;
        el("title", {}, node).textContent = (s.pin
          ? `${s.element.name} ${s.label}: ${s.pin.block ? "" : "pin of the type "}${s.pin.name}`
          : `${s.element.name} ${s.label}: ${trx ? "" : "free"}${data.pins_api && s.lane !== "digital" ? ". Drop a pin's arrow here to put it on this port." : ""}`)
          + (trx ? ` (modes: ${trx.modes || "none yet"})` : "");
        node.dataset.slot = s.key;
        if (own) {
          node.dataset.key = `pin:${s.pin.id}`;
          if (canConnect) arrow(group, s.pin).dataset.connect = s.pin.id;
        }
      }
      for (const b of g.blocks) {
        for (const p of [...b.ins, ...b.outs, ...b.digital]) {
          const group = el("g", { class: "dwdm-pin-group" }, svg);
          const c = el("circle", { cx: p.x, cy: p.y, r: 6, class: "dwdm-pin dwdm-movable" + (p.digital ? " dwdm-digital" : "") }, group);
          el("title", {}, c).textContent = `${p.name} (${p.digital ? "digital" : p.direction})${p.surface ? ", " + p.surface : ""}: drag to move along the block, double-click to open`;
          c.dataset.key = `pin:${p.id}`;
          if (canConnect && !p.fixed) arrow(group, p).dataset.connect = p.id;
        }
      }
      overlay = el("g", {}, svg);
      showSelection();
      if (!view.cam) view.fit();
      // The map of the whole: the cell, its blocks and its pads; and the view.
      view.minimap((mini) => {
        el("rect", { x: g.cell.x, y: g.cell.y, width: g.cell.w, height: g.cell.h, class: "dwdm-mini-group" }, mini);
        for (const i of [...g.blocks, ...g.elements]) el("rect", { x: i.x, y: i.y, width: i.w, height: i.h, class: "dwdm-mini-unit" }, mini);
      });
    }

    /* The selection, and a selected line's handles, drawn over everything. */
    function showSelection() {
      if (!svg || !overlay) return;
      svg.querySelectorAll(".dwdm-selected, .dwdm-picked").forEach((n) => n.classList.remove("dwdm-selected", "dwdm-picked"));
      overlay.replaceChildren();
      for (const key of picked) svg.querySelectorAll(`.dwdm-block-box[data-key="${CSS.escape(key)}"]`).forEach((n) => n.classList.add("dwdm-picked"));
      if (!selected) return;
      svg.querySelectorAll(`[data-key="${CSS.escape(selected)}"]`).forEach((n) => n.classList.add("dwdm-selected"));
      if (!selected.startsWith("line:")) return;
      const line = g.lines.find((l) => l.key === selected.slice(5));
      if (!line) return;
      const points = line.waypoints;
      points.forEach((w, i) => {
        const h = el("rect", { x: w.x - 5, y: w.y - 5, width: 10, height: 10, class: "dwdm-waypoint" }, overlay);
        el("title", {}, h).textContent = "Waypoint: drag to move, double-click to remove";
        h.dataset.waypoint = i;
      });
      // A dot in the middle of each run between the ends and the waypoints adds one there.
      const ends = [line.points[0], ...points, line.points[line.points.length - 1]];
      for (let i = 0; i + 1 < ends.length; i++) {
        const m = el("circle", { cx: (ends[i].x + ends[i + 1].x) / 2, cy: (ends[i].y + ends[i + 1].y) / 2, r: 4, class: "dwdm-add-waypoint" }, overlay);
        el("title", {}, m).textContent = "Drag to add a waypoint";
        m.dataset.insert = i;
      }
    }

    /* A line's waypoints as people's own, to change them: the automatic ones to start from. */
    function ownRoute(key) {
      if (!arrangement.lines[key]) {
        const line = g.lines.find((l) => l.key === key);
        arrangement.lines[key] = line ? line.waypoints.map((p) => ({ ...p })) : [];
      }
      return arrangement.lines[key];
    }

    function select(key) {
      selected = key;
      picked = new Set();
      showSelection();
      showButtons();
    }

    /*
     * Several blocks picked with Shift-, Ctrl- or ⌘-click: aligned, spread evenly, or dragged
     * together.
     */
    function pick(key) {
      const set = new Set(picked.size ? picked : selected && selected.startsWith("block:") ? [selected] : []);
      if (set.has(key)) set.delete(key);
      else set.add(key);
      if (set.size < 2) return select(set.size ? [...set][0] : null);
      selected = null;
      picked = set;
      showSelection();
      showButtons();
    }

    function arrangePicked(how) {
      const boxes = g.blocks.filter((b) => picked.has(b.key)).map((b) => ({ key: b.key, x: b.x, y: b.y, w: b.w, h: b.h }));
      if (boxes.length < 2) return;
      remember();
      for (const b of arrange(boxes, how, BLOCK_GAP)) arrangement.items[b.key] = { x: Math.max(0, b.x), y: Math.max(0, b.y) };
      changed();
    }
    if (aligns) aligns.querySelectorAll("[data-dwdm-align]").forEach((button) => button.addEventListener("click", () => arrangePicked(button.dataset.dwdmAlign)));
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && (picked.size || selected)) select(null);
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && event.key.toLowerCase() === "z" && !event.target.closest("input, textarea, select, [contenteditable]")) {
        if (!history.length) return;
        event.preventDefault();
        undo();
      }
    });

    /*
     * Pointer gestures. Down on something movable starts moving it; down on an arrow starts a
     * connection; down on a waypoint handle moves or adds a waypoint. A press that does not move
     * selects.
     */
    let drag = null;
    let justDragged = false; // the click that ends a drag is not a selection
    const point = (event) => view.point(event);
    const at = (event) => document.elementFromPoint(event.clientX, event.clientY);

    container.addEventListener("pointerdown", (event) => {
      if (!g || !view.cam) return;
      // The middle button, or Space held, always moves the view; so does a press on the background.
      if (view.pans(event)) return view.pan(event);
      if (event.button !== 0) return;
      const node = event.target.closest("[data-connect], [data-waypoint], [data-insert], [data-key]");
      if (!node) return view.pan(event);
      const here = point(event);
      const lineKey = selected && selected.startsWith("line:") ? selected.slice(5) : null;
      if (node.dataset.connect) {
        drag = { connect: g.pins.get(Number(node.dataset.connect)), start: here, line: null };
      } else if (node.dataset.waypoint !== undefined && lineKey) {
        drag = { waypoint: Number(node.dataset.waypoint), lineKey, start: here, moved: false };
      } else if (node.dataset.insert !== undefined && lineKey) {
        drag = { insert: Number(node.dataset.insert), lineKey, start: here, moved: false };
      } else {
        const key = node.dataset.key;
        const pad = g.elements.find((e) => e.key === key);
        if (key.startsWith("pin:")) {
          const pin = g.pins.get(pinId(key.slice(4)));
          drag = { key, pin: pin && pin.blockBox ? pin : null, start: here, moved: false };
        } else if (key.startsWith("line:")) {
          drag = { key, start: here, moved: false };
        } else if (pad) {
          const standing = upright(pad.padSide);
          drag = { key, pad, standing, grab: standing ? here.y - pad.y : here.x - pad.x, start: here, moved: false };
        } else {
          const item = g.blocks.find((b) => b.key === key);
          // A picked block moves with the others picked.
          const group = picked.has(key) ? g.blocks.filter((b) => picked.has(b.key)).map((b) => ({ key: b.key, dx: here.x - b.x, dy: here.y - b.y })) : null;
          drag = { key, item, group, dx: here.x - item.x, dy: here.y - item.y, start: here, moved: false };
        }
      }
      event.preventDefault();
    });

    window.addEventListener("pointermove", (event) => {
      if (!drag || !svg || !g) return;
      const here = point(event);
      const far = Math.hypot(here.x - drag.start.x, here.y - drag.start.y) >= 4;
      if (!far && !drag.moved && !drag.line) return;
      if (drag.connect) {
        drag.line ||= el("path", { class: "dwdm-drag" }, svg);
        const from = drag.connect;
        drag.line.setAttribute("d", `M${from.x},${from.y} L${here.x},${here.y}`);
        return;
      }
      // A gesture that changes the arrangement is one step to undo.
      if (!drag.moved && (drag.waypoint !== undefined || drag.insert !== undefined || drag.pin || drag.pad || drag.group || drag.item)) remember();
      drag.moved = true;
      // Everything moved snaps to the grid: a block's corner, a pad's start, a pin, a waypoint.
      const snapped = { x: Math.max(0, onGrid(here.x)), y: Math.max(0, onGrid(here.y)) };
      if (drag.waypoint !== undefined) {
        ownRoute(drag.lineKey)[drag.waypoint] = snapped;
      } else if (drag.insert !== undefined) {
        const list = ownRoute(drag.lineKey);
        list.splice(drag.insert, 0, snapped);
        drag.waypoint = drag.insert;
        delete drag.insert;
      } else if (drag.pin) {
        // On the side nearest the pointer, at the grid's line across it.
        const box = drag.pin.blockBox;
        const { side } = nearestSide(box, here);
        const along = upright(side) ? (onGrid(here.y) - box.y) / box.h : (onGrid(here.x) - box.x) / box.w;
        arrangement.pins[drag.pin.id] = { side, fraction: Math.round(Math.min(0.95, Math.max(0.05, along)) * 10000) / 10000 };
        selected = drag.key;
      } else if (drag.pad) {
        // Along the border, onto whichever side is nearest.
        const { side } = nearestSide(g.cell, here);
        const standing = upright(side);
        const grab = standing === drag.standing ? drag.grab : padLength(drag.pad, side) / 2;
        arrangement.pads[drag.key] = { side, at: Math.max(0, onGrid((standing ? here.y : here.x) - grab)) };
        selected = drag.key;
      } else if (drag.group) {
        // The block held snaps its corner to the grid; the others picked move as much.
        const x = onGrid(here.x - drag.dx), y = onGrid(here.y - drag.dy);
        for (const b of drag.group) arrangement.items[b.key] = { x: Math.max(0, Math.round(x + drag.dx - b.dx)), y: Math.max(0, Math.round(y + drag.dy - b.dy)) };
      } else if (drag.item) {
        arrangement.items[drag.key] = { x: Math.max(0, onGrid(here.x - drag.dx)), y: Math.max(0, onGrid(here.y - drag.dy)) };
        selected = drag.key;
      } else {
        return;
      }
      changed();
    });

    window.addEventListener("pointerup", (event) => {
      if (!drag) return;
      const current = drag;
      drag = null;
      if (current.connect) {
        if (!current.line) return;
        current.line.remove();
        const node = at(event);
        const target = node && node.closest("[data-key], [data-slot]");
        if (!target) return;
        if (target.dataset.slot && !(target.dataset.key && target.dataset.key.startsWith("pin:"))) return putOnSlot(current.connect, g.slots.get(target.dataset.slot));
        if (target.dataset.key && target.dataset.key.startsWith("pin:")) {
          const to = g.pins.get(pinId(target.dataset.key.slice(4)));
          if (to && to !== current.connect) createLink(current.connect, to);
        }
        return;
      }
      if (current.moved) {
        justDragged = true;
        setTimeout(() => (justDragged = false));
      } else if (current.item && (event.shiftKey || event.ctrlKey || event.metaKey)) {
        pick(current.key);
      } else if (current.key) {
        select(current.key);
      }
    });

    container.addEventListener("dblclick", (event) => {
      const node = event.target.closest("[data-waypoint], [data-key]");
      if (!node || !g) return;
      if (node.dataset.waypoint !== undefined && selected && selected.startsWith("line:")) {
        remember();
        ownRoute(selected.slice(5)).splice(Number(node.dataset.waypoint), 1);
        changed();
        return;
      }
      const url = urlOf(node.dataset.key);
      if (url) window.location.href = url;
    });

    // A click on empty space clears the selection.
    container.addEventListener("click", (event) => {
      if (justDragged) return;
      if (!event.target.closest("[data-key], [data-waypoint], [data-insert], [data-connect], a")) select(null);
    });

    async function send(url, method, body, what) {
      errorBox.classList.add("d-none");
      try {
        await common.send(url, method, body);
        window.location.reload();
      } catch (error) {
        showError(`${what}: ${error.message}`);
      }
    }

    function createLink(a, b) {
      if (a.fixed || b.fixed) return showError("An ODU block's ports are its interfaces and module bays: edit the block.");
      if (!data.links_api) return showError("You may not add internal links.");
      // Light flows from the pin that sends into links; the API explains any other refusal.
      const [source, target] = !a.digital && !a.sends && b.sends ? [b, a] : [a, b];
      send(data.links_api, "POST", { source_pin: source.id, target_pin: target.id }, `${source.name} → ${target.name}`);
    }

    function putOnSlot(pin, slot) {
      if (!slot) return;
      const what = `${pin.name} on ${slot.element.name} ${slot.label}`;
      if (!data.pins_api) return showError("You may not change pins.");
      if (slot.pin) return showError(`${what}: it already holds ${slot.pin.name}.`);
      if (!slot.element.field) return showError(`${what}: a bay connector is where its pins say; edit the pin instead.`);
      const lane = pin.digital ? "digital" : pin.direction;
      // A BiDi pin takes a free position's Rx or Tx slot: the position becomes a single fibre.
      if (lane !== slot.lane && !(lane === "bidi" && slot.lane !== "digital")) return showError(`${what}: it takes ${slot.lane === "digital" ? "a digital" : `an ${slot.lane}`} pin, and ${pin.name} is ${lane}.`);
      // One surface at a time: the others are cleared. A digital pin only moves between interfaces
      // and keeps its bay connector (a pluggable's host side).
      const body = pin.digital ? {} : { front_port_template: null, rear_port_template: null, interface_template: null, module_bay_template: null, connector: "", port_position: null };
      body[slot.element.field] = slot.element.id;
      if (slot.element.kind !== "dcim.interface") body.port_position = slot.position;
      send(`${data.pins_api}${pin.id}/`, "PATCH", body, what);
    }

    /* Saving: everything where it is shown. */
    function saveLayout() {
      const positions = toSaved(g);
      const what = "Layout not saved";
      if (data.layout) return send(`${data.layout_api}${data.layout.id}/`, "PATCH", { positions }, what);
      return send(data.layout_api, "POST", { [data.hardware_type.field]: data.hardware_type.id, positions }, what);
    }

    const on = (name, handler) => buttons[name] && buttons[name].addEventListener("click", handler);
    on("save", saveLayout);
    on("undo", undo);
    on("auto", () => {
      remember();
      arrangement = copy(EMPTY);
      defaults = auto;
      selected = null;
      changed();
    });
    on("inside", () => {
      // The pads stay where they are; the blocks, their pins and the routes are laid out again.
      const pads = Object.fromEntries(g.elements.map((e) => [e.key, { side: e.padSide, at: Math.round(e.at) }]));
      const items = Object.fromEntries(g.blocks.map((b) => [b.key, { x: b.x, y: b.y }]));
      autoLayout(data, elk, { pads, items, cell: g.inner })
        .then((result) => {
          remember();
          arrangement = { items: {}, pins: {}, pads, lines: {} };
          defaults = result;
          selected = null;
          changed();
        })
        .catch((error) => showError(`The automatic layout failed: ${error.message || error}`));
    });
    on("discard", () => {
      arrangement = copy(saved);
      defaults = settle(auto, saved, data);
      dirty = false;
      history.length = 0;
      draw();
      showButtons();
    });
    on("reset", () => {
      if (window.confirm("Forget the saved layout, for everyone, and go back to the automatic one?")) {
        send(`${data.layout_api}${data.layout.id}/`, "DELETE", undefined, "Layout not reset");
      }
    });
    on("reset-route", () => {
      if (selected && selected.startsWith("line:")) {
        remember();
        delete arrangement.lines[selected.slice(5)];
        changed();
      }
    });

    showButtons();
    if (!data.blocks.length && !data.elements.length) {
      draw();
      return;
    }
    text(el("svg", { width: 300, height: 30 }, container), MARGIN, 20, "Laying out…", "dwdm-empty");
    autoLayout(data, elk)
      .then((result) => {
        auto = result;
        defaults = settle(auto, saved, data);
        draw();
        showButtons();
      })
      .catch((error) => showError(`The automatic layout failed: ${error.message || error}`));
  }

  function init() {
    document.querySelectorAll("[data-dwdm-diagram]").forEach(start);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})(typeof window !== "undefined" ? window : globalThis);

/*
 * The site diagram: every installed unit of a site, location, rack or virtual chassis as a box,
 * modules nested in the units that hold them, and the cabling between them.
 *
 * Everything is laid out from the data on each load; nothing about the drawing is stored. The
 * URL holds the whole view (scope, filters, expanded boxes, selection), so a link reproduces it.
 *
 * Boxes are grouped physically (site → location → rack or virtual chassis). Inside a group,
 * devices are placed in columns that follow the cabling, so cabled devices sit side by side;
 * rack units and virtual chassis positions break ties.
 *
 * Each unit is drawn the way its type's Optical Internals tab draws it (optical-diagram.js):
 * its components are pads on the border of its box, on the same sides and in the same order.
 * A closed unit is as small as its pads, name and modules allow, its pads in their order on the tab; a closed device also shows its
 * first-level modules. An open unit is its type's cell, arranged as on the tab (blocks, pins,
 * internal links), with the modules in its bays inside it, each by the bay connector it plugs
 * into. Components the type does not describe (console and power ports, or ports added by
 * hand) are pads after the others.
 *
 * A cable ends on its component's pad when the unit is drawn, else on the nearest box that is.
 * Cables between the same two boxes are drawn as one line with their count. A cable whose far
 * end is outside the scope ends on a label level with its pad, just out of its device the way the
 * pad faces.
 *
 * Clicking selects: the panel on the right shows the object, and the trace (what is reachable through
 * cables, port mappings, backplanes, internal links and blocks) is highlighted.
 *
 * The layout code is plain functions over data, so it also runs outside a browser.
 */
(function (root) {
  "use strict";

  const node = typeof module !== "undefined" && module.exports;
  const common = node ? require("./diagram-common.js") : root.DwdmDiagram;
  const optical = node ? require("./optical-diagram.js") : root.DwdmOptical;
  const { el, text, link, crossings, pathOf } = common;
  const { upright, slotAlong } = optical;

  // The diagram's own text (box names and types, bays, groups, cable ends, counts) is TEXT times
  // the 12px of the pads, which are drawn as on the Optical Internals tab (site-diagram.css: 24px).
  const TEXT = 2;
  const HEADER = 34 * TEXT;
  const ROW = 18;
  const PAD = 10;
  const GAP = 24; // between boxes
  const COLUMN_GAP = 90; // between columns of devices: room for the cables
  const GROUP_HEADER = 24 * TEXT;
  const GROUP_PAD = 14;
  const STUB = 14;
  const CHAR = 6.6 * TEXT; // approximate width of a character of the diagram's own text
  const EXTERNAL_GAP = 200; // from the outermost box to an external end, or more: room for the cable's label
  const CABLE_CHAR = 9.9; // approximate width of a character of a cable's label (18px)
  const { GRID } = common; // the dots behind the diagram; a box dragged snaps its corner to them
  const CORNER = 12; // keeps a closed box's pads off its corners
  const PAD_GAP = 6; // between the pads of a closed box
  const HEADER_BAND = 36; // a block's header on its type's tab: name and type
  // A unit is drawn as its type's Optical Internals tab draws it, at half the size: its cell
  // (blocks, pins, lines, pads) and a pluggable's pad.
  const CELL_SCALE = 0.5;
  const PAD_SCALE = CELL_SCALE;
  const STRIP = 16; // a pluggable's type, above or below its pad, in the pads' text
  const SMALL_CHAR = 6.1; // approximate width of a character of that text (11px)
  const CAGE_RIM = 6; // round a pluggable in its cage on a closed box (none on the border side)
  const BAY_HEIGHT = 24; // an empty bay, out of a cage: its name in the pads' text

  const KINDS = {
    "dcim.frontport": "Front",
    "dcim.rearport": "Rear",
    "dcim.interface": "If",
    "dcim.consoleport": "Con",
    "dcim.consoleserverport": "CS",
    "dcim.powerport": "Pwr",
    "dcim.poweroutlet": "Out",
  };
  const KIND_ORDER = Object.keys(KINDS);
  const KIND_LABELS = {
    "dcim.frontport": "Front port", "dcim.rearport": "Rear port", "dcim.interface": "Interface", "dcim.consoleport": "Console port",
    "dcim.consoleserverport": "Console server port", "dcim.powerport": "Power port", "dcim.poweroutlet": "Power outlet",
  };
  const PORTS = ["dcim.frontport", "dcim.rearport", "dcim.interface"];
  // The URL parameters that name a service to light up (see the page's form).
  const SERVICES = ["opticalspectrumservice", "opticaltransportsignal", "opticaldigitalservice"];

  /*
   * Each device type and module type its own background: a hue from its id, a golden angle
   * (137.5°) apart from the next id's, so types numbered close together look different.
   */
  function hueOf(typeKey) {
    const match = /^(device|module)_type:(\d+)$/.exec(typeKey || "");
    if (!match) return null;
    return Math.round(((2 * Number(match[2]) + (match[1] === "module" ? 1 : 0)) * 137.508) % 360);
  }

  const natural = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
  const textWidth = (s) => String(s || "").length * CHAR;

  /*
   * Each hardware type's arrangement, as on its Optical Internals tab: the saved one on top of
   * the automatic one (ELK). Worked out once per type and kept in `cache` between loads.
   */
  async function prepareTypes(data, elk, cache) {
    const types = new Map();
    for (const td of data.types || []) {
      const id = JSON.stringify(td);
      if (!cache.has(id)) {
        const saved = optical.fromSaved(td.layout && td.layout.positions);
        const auto = td.blocks.length || td.elements.length ? await optical.autoLayout(td, elk) : null;
        const defaults = optical.settle(auto, saved, td);
        const g = optical.layout(td, saved, defaults);
        // Each pad's side, and the middle of its run along it, on the type's cell.
        const order = new Map(g.elements.map((e) => {
          const mid = e.at + optical.padLength(e, e.padSide) / 2;
          const c = g.cell;
          const centre = { left: { x: c.x, y: mid }, right: { x: c.x + c.w, y: mid }, top: { x: mid, y: c.y }, bottom: { x: mid, y: c.y + c.h } }[e.padSide];
          return [e.key, { side: e.padSide, centre }];
        }));
        cache.set(id, { td, saved, defaults, order, cell: g.cell });
      }
      types.set(td.key, cache.get(id));
    }
    return types;
  }

  /*
   * What a unit draws: its type's diagram, with each element named after the component made
   * from it on this unit (and those not made left out), and a pad for each component the type
   * does not describe.
   */
  function unitDiagram(u, info) {
    const td = info ? info.td : { blocks: [], pins: [], links: [], elements: [], layout: null };
    const made = new Map(u.components.filter((c) => c.element).map((c) => [c.element, c]));
    const elements = [];
    const componentOf = new Map(); // element key -> component
    for (const e of td.elements) {
      if (e.kind === "connector") {
        elements.push(e);
        continue;
      }
      const c = made.get(e.key);
      if (!c) continue;
      elements.push({ ...e, name: c.name });
      componentOf.set(e.key, c);
    }
    for (const c of u.components) {
      if ([...componentOf.values()].includes(c)) continue;
      const key = `comp:${c.key}`;
      elements.push({
        key, kind: c.kind, kind_label: KIND_LABELS[c.kind] || c.kind, name: c.name,
        positions: PORTS.includes(c.kind) ? c.positions || 1 : 1,
        side: ["dcim.rearport", "dcim.powerport"].includes(c.kind) ? "rear" : "front",
        ...(PORTS.includes(c.kind) ? {} : { lanes: [] }),
      });
      componentOf.set(key, c);
    }
    const elementOf = new Map([...componentOf].map(([e, c]) => [c.key, e]));
    return { data: { ...td, elements, padScale: PAD_SCALE }, componentOf, elementOf };
  }

  /*
   * Model: the data indexed, and what is drawn given the expanded boxes.
   */

  /*
   * What the filters leave: a unit passes when it matches them and so does the unit it is in (a
   * device type filter leaves out the device's modules with it). The others are not drawn at
   * all, nor their components, bays or hardware; a cable to them is left out with them.
   */
  function shown(data) {
    if (!data.filtered) return data;
    const byKey = new Map(data.units.map((u) => [u.key, u]));
    const passes = (u) => Boolean(u && u.match && (!u.parent || passes(byKey.get(u.parent))));
    const keep = new Set(data.units.filter(passes).map((u) => u.key));
    return {
      ...data,
      units: data.units.filter((u) => keep.has(u.key)),
      components: data.components.filter((c) => keep.has(c.unit)),
      bays: data.bays.filter((b) => keep.has(b.unit)),
      hardware: (data.hardware || []).filter((h) => keep.has(h.unit)),
    };
  }

  function buildModel(data, expanded, types) {
    data = shown(data);
    const units = new Map(data.units.map((u) => [u.key, { ...u, children: [], components: [], bays: [] }]));
    for (const u of units.values()) {
      const parent = u.parent && units.get(u.parent);
      if (parent) parent.children.push(u);
    }
    const components = new Map();
    for (const c of data.components) {
      const unit = units.get(c.unit);
      if (!unit) continue;
      const component = { ...c };
      components.set(c.key, component);
      unit.components.push(component);
    }
    for (const b of data.bays) {
      const unit = units.get(b.unit);
      if (unit) unit.bays.push({ ...b });
    }
    for (const u of units.values()) {
      u.components.sort((a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind) || natural(a.name, b.name));
      u.children.sort((a, b) => natural(a.bay_position || a.name, b.bay_position || b.name));
      u.bays.sort((a, b) => natural(a.position || a.name, b.position || b.name));
      u.info = types ? types.get(u.hardware_type) : null;
      u.diagram = unitDiagram(u, u.info);
      // A pluggable: a module of one transceiver and nothing else, drawn as its pad and its type.
      const d = u.diagram.data;
      u.compact = u.kind === "module" && !u.bays.length && !d.blocks.length && d.elements.length === 1 && Boolean(d.elements[0].transceiver);
    }
    // A box's header names a module by its bay: its type is on the line below.
    for (const u of units.values()) {
      const parent = u.kind === "module" && units.get(u.parent);
      const bay = parent && parent.bays.find((b) => b.key === u.bay);
      u.title = bay ? bay.name : u.name;
      // In a cage: drawn in it whenever its parent is, open or closed.
      u.inCage = Boolean(bay) && bayPad(parent, bay.template).cage;
    }
    const hardware = new Map((data.hardware || []).map((h) => [h.unit, h]));
    const external = new Map((data.external || []).map((x) => [x.key, x]));
    const groups = new Map((data.groups || []).map((g) => [g.key, { ...g, children: [], devices: [] }]));
    for (const g of groups.values()) if (g.parent && groups.has(g.parent)) groups.get(g.parent).children.push(g);
    for (const u of units.values()) if (u.kind === "device" && groups.has(u.group)) groups.get(u.group).devices.push(u);

    const isExpanded = () => true; // every unit is drawn open, as its type's cell
    // A device is always drawn; a module when its parent is a device, an expanded module, or
    // the module whose cage it is in.
    const drawn = (u) => {
      if (!u) return false;
      if (u.kind === "device") return true;
      const parent = units.get(u.parent);
      if (!parent || !drawn(parent)) return false;
      return parent.kind === "device" || isExpanded(parent.key) || u.inCage;
    };
    const nearestDrawn = (key) => {
      let u = units.get(key);
      while (u && !drawn(u)) u = units.get(u.parent);
      return u || null;
    };
    const ancestors = (key) => {
      const out = [];
      for (let u = units.get(key); u; u = units.get(u.parent)) out.push(u.key);
      return out;
    };
    const topDevice = (key) => {
      const chain = ancestors(key);
      return chain.length ? chain[chain.length - 1] : null;
    };
    return { data, units, components, hardware, external, groups, expanded, isExpanded, drawn, nearestDrawn, ancestors, topDevice };
  }

  /*
   * Layout: sizes bottom-up, then positions top-down.
   */

  /*
   * Turning and mirroring a unit: mirrored left to right first, then turned clockwise in steps of
   * 90°, about a centre. Text stays upright: what turns is where things are.
   */
  const TURN = { left: "top", top: "right", right: "bottom", bottom: "left" };
  const MIRROR = { left: "right", right: "left", top: "top", bottom: "bottom" };

  function transform(t, centre) {
    const turns = ((t.r || 0) / 90) % 4;
    const point = (p) => {
      let x = t.m ? 2 * centre.x - p.x : p.x, y = p.y;
      for (let k = 0; k < turns; k++) [x, y] = [centre.x - (y - centre.y), centre.y + (x - centre.x)];
      return { x, y };
    };
    const side = (s) => {
      let out = t.m ? MIRROR[s] : s;
      for (let k = 0; k < turns; k++) out = TURN[out];
      return out;
    };
    // A place on a box's side ({side, fraction}), turned with the box.
    const place = ({ side: s, fraction: f }) => {
      let [u, v] = { left: [0, f], right: [1, f], top: [f, 0], bottom: [f, 1] }[s];
      if (t.m) u = 1 - u;
      for (let k = 0; k < turns; k++) [u, v] = [1 - v, u];
      const to = u === 0 ? "left" : u === 1 ? "right" : v === 0 ? "top" : "bottom";
      return { side: to, fraction: upright(to) ? v : u };
    };
    return { point, side, place, identity: !turns && !t.m };
  }

  /*
   * Turns as transforms (mirrored first, then turned clockwise by r): `compose(a, b)` is b, then
   * a; a module's own turn is relative to its parent's, so it goes round with it.
   */
  const IDENTITY = { r: 0, m: false };
  const compose = (a, b) => ({ r: (((a.r || 0) + (a.m ? -(b.r || 0) : b.r || 0)) % 360 + 360) % 360, m: Boolean(a.m) !== Boolean(b.m) });
  const inverse = (t) => (t.m ? { r: t.r || 0, m: true } : { r: (360 - (t.r || 0)) % 360, m: false });
  const quarterOf = (t) => ((t.r || 0) / 90) % 2 === 1;

  /* A rect in a w × h frame, the frame turned as one piece: the rect in the turned frame. */
  function turnRect(t, w, h, r) {
    const spin = transform(t, { x: w / 2, y: h / 2 });
    const a = spin.point({ x: r.x, y: r.y }), b = spin.point({ x: r.x + r.w, y: r.y + r.h });
    const o = spin.point({ x: 0, y: 0 }), e = spin.point({ x: w, y: h });
    return { x: Math.min(a.x, b.x) - Math.min(o.x, e.x), y: Math.min(a.y, b.y) - Math.min(o.y, e.y), w: Math.abs(b.x - a.x), h: Math.abs(b.y - a.y) };
  }

  /*
   * Where a module people put sits in its parent, as the view keeps it: from the corner of the
   * parent not turned (so it goes round with the parent); `frame` is the parent's (`u.frame`).
   */
  function toOwn(frame, r) {
    if (!frame) return r;
    const at = turnRect(inverse(frame.t), frame.w, frame.h, { ...r, x: r.x - frame.drawn.x, y: r.y - frame.drawn.y });
    return { ...at, x: at.x + frame.own.x, y: at.y + frame.own.y };
  }

  /* Whether people put a unit somewhere (not only turned it). */
  const moved = (view, key) => Boolean(view.get(key) && view.get(key).x !== undefined);

  /*
   * Units apart, as a chip's legalizer does: each, in order, at the free place nearest to where
   * it wants to be, none left of `min.x` or above `min.y` when given; on the grid, when `step` is
   * given and they want to be on it; clear of the `fixed` boxes.
   */
  function apart(items, gap, min = { x: -Infinity, y: -Infinity }, step = 0, fixed = []) {
    const snap = (v, up) => (step ? (up ? Math.ceil(v / step) : Math.floor(v / step)) * step : v);
    const taken = [...fixed];
    const free = (x, y, it) => taken.every((p) => x >= p.x + p.w + gap || x + it.w + gap <= p.x || y >= p.y + p.h + gap || y + it.h + gap <= p.y);
    for (const it of items) {
      const xs = [it.x], ys = [it.y];
      for (const p of taken) {
        xs.push(snap(p.x - it.w - gap, false), snap(p.x + p.w + gap, true));
        ys.push(snap(p.y - it.h - gap, false), snap(p.y + p.h + gap, true));
      }
      let best = null;
      for (const x of xs) {
        for (const y of ys) {
          const d = (x - it.x) ** 2 + (y - it.y) ** 2;
          if ((!best || d < best.d) && x >= min.x && y >= min.y && free(x, y, it)) best = { d, x, y };
        }
      }
      Object.assign(it, { x: best.x, y: best.y });
      taken.push(it);
    }
    return items;
  }

  /*
   * A closed unit: its pads on the sides the tab puts them (turned and mirrored with the unit),
   * in their order, packed, where the tab puts them in proportion when there is room; and (for a
   * device) its first-level modules inside, where people put them or in a row. It is as small as
   * its pads, name and modules allow; the name runs across or up, whichever makes the smaller box.
   */
  function sizeClosed(u, items, t, view) {
    const m = optical.measure(u.diagram.data);
    for (const e of m.elements) closedPad(e);
    const order = u.info ? u.info.order : new Map();
    const cell = u.info ? u.info.cell : { x: 0, y: 0, w: 0, h: 0 };
    const turn = transform(t, { x: cell.x + cell.w / 2, y: cell.y + cell.h / 2 });
    // The cell turned with the unit, and each pad's middle along its side from the cell's corner.
    const corners = [turn.point({ x: cell.x, y: cell.y }), turn.point({ x: cell.x + cell.w, y: cell.y + cell.h })];
    const turned = { x: Math.min(...corners.map((p) => p.x)), y: Math.min(...corners.map((p) => p.y)), w: Math.abs(corners[0].x - corners[1].x), h: Math.abs(corners[0].y - corners[1].y) };
    const sides = { left: [], right: [], top: [], bottom: [] };
    m.elements.forEach((e, i) => {
      const place = order.get(e.key);
      if (place) {
        const side = turn.side(place.side), p = turn.point(place.centre);
        sides[side].push({ e, mid: upright(side) ? p.y - turned.y : p.x - turned.x, i });
      } else sides[turn.side(e.side === "front" ? "left" : "right")].push({ e, mid: null, i }); // not on the type: after the others
    });
    for (const list of Object.values(sides)) list.sort((a, b) => (a.mid ?? Infinity) - (b.mid ?? Infinity) || a.i - b.i);
    // A module (or an empty bay) in a cage: the cage's pad grows round it, flush with the border.
    const padOf = new Map(Object.values(sides).flat().map((p) => [p.e.key, p.e]));
    const caged = items.filter((it) => {
      const bay = it.unit ? u.bays.find((b) => b.key === it.unit.bay) : it.bay;
      const e = (it.unit ? it.unit.caged : it.bay.small) && padOf.get(bayPad(u, bay && bay.template).pad);
      if (!e) return false;
      Object.assign(e, { holds: it, vw: it.w + CAGE_RIM, vh: it.h + 2 * CAGE_RIM, hw: it.w + 2 * CAGE_RIM, hh: it.h + CAGE_RIM });
      it.inPad = e;
      return true;
    });
    const loose = items.filter((it) => !caged.includes(it));
    const length = (side) => sides[side].reduce((sum, p) => sum + optical.padLength(p.e, side) + PAD_GAP, -PAD_GAP);
    const depth = (side) => Math.max(0, ...sides[side].map((p) => (upright(side) ? p.e.vw : p.e.hh)));
    const plainDepth = (side) => Math.max(0, ...sides[side].filter((p) => !p.e.holds).map((p) => (upright(side) ? p.e.vw : p.e.hh)));

    // The pads stand inside the border, all of a side as deep as its deepest.
    const deep = { left: depth("left"), right: depth("right"), top: depth("top"), bottom: depth("bottom") };
    if (u.compact) return sizeCompact(u, sides, deep);
    const names = Math.max(textWidth(u.title), textWidth(u.type ? u.type.name : "")) + 2 * PAD + 22 * TEXT;
    const placed = loose.filter((it) => it.unit && moved(view, it.unit.key));
    const rest = loose.filter((it) => !placed.includes(it));
    /*
     * Along one axis: the pads of each side in their order on the tab, between `lead` and `trail`
     * (clear of the pads across the corners). The axis
     * is as long as what the box holds, or as its pads packed, whichever is longer; each pad goes
     * where the tab puts it in proportion, as near as the others let it. Each pad gets its
     * offset from the box's corner; those not on the type follow the last one.
     */
    const fit = (names, cellLength, content, lead, trail) => {
      let total = content;
      for (const side of names) if (sides[side].length) total = Math.max(total, lead + trail + 2 * CORNER + length(side));
      for (const side of names) {
        const list = sides[side];
        const a = lead + CORNER, b = total - trail - CORNER;
        let end = a - PAD_GAP;
        for (const p of list) {
          const len = optical.padLength(p.e, side);
          const want = p.mid !== null && cellLength > 0 ? a + (p.mid / cellLength) * (b - a) - len / 2 : -Infinity;
          p.off = Math.max(want, end + PAD_GAP);
          end = p.off + len;
        }
        let start = b + PAD_GAP;
        for (const p of [...list].reverse()) {
          p.off = Math.min(p.off, start - PAD_GAP - optical.padLength(p.e, side));
          start = p.off;
        }
      }
      return Math.round(total);
    };
    /*
     * What the box holds, laid out as if the unit were not turned (where its sides went, by its
     * pads): its header (toggle, name, type) across the top, or (`up`) running up the left; the
     * modules people put where they put them (from the corner of the box not turned), the others
     * in rows along the header (columns when it runs up), none on another. Each module's own size
     * there is its drawing turned back. Then turned and mirrored with the unit as one piece, so
     * the header may end up on any side.
     */
    const quarter = quarterOf(t);
    const deepOwn = Object.fromEntries(Object.keys(deep).map((side) => [side, deep[turn.side(side)]]));
    const lengthOf = (side) => length(turn.side(side));
    const content = (up) => {
      const x0 = up ? HEADER + PAD : PAD, y0 = up ? PAD : HEADER + PAD;
      let w = up ? HEADER + 4 : names, h = up ? names : HEADER + 4;
      const at = new Map(loose.map((it) => [it, { it, w: quarter ? it.h : it.w, h: quarter ? it.w : it.h }]));
      const auto = rest.map((it) => at.get(it));
      if (auto.length) {
        // Rows as wide as the name, the pads or 520; a column (running up) goes on to half again
        // its longest module, so short ones go below a tall one rather than beside it.
        const limit = up
          ? Math.max(names - 2 * PAD, 520, lengthOf("left"), lengthOf("right"), 1.5 * Math.max(...auto.map((p) => p.h)))
          : Math.max(names - 2 * PAD, 520, lengthOf("top"), lengthOf("bottom"));
        let along = 0, across = 0, band = 0;
        for (const p of auto) {
          const [a, b] = up ? [p.h, p.w] : [p.w, p.h];
          if (along > 0 && along + a > limit) {
            along = 0;
            across += band + GAP;
            band = 0;
          }
          Object.assign(p, up ? { x: x0 + across, y: y0 + along } : { x: x0 + along, y: y0 + across });
          along += a + GAP;
          band = Math.max(band, b);
        }
      }
      if (placed.length) {
        for (const it of placed) Object.assign(at.get(it), { x: view.get(it.unit.key).x - deepOwn.left, y: view.get(it.unit.key).y - deepOwn.top });
        const boxes = [...placed, ...rest].map((it) => at.get(it)).map((p) => ({ p, x: Math.max(x0, p.x), y: Math.max(y0, p.y), w: p.w, h: p.h }));
        for (const b of apart(boxes, GAP, { x: x0, y: y0 })) Object.assign(b.p, { x: b.x, y: b.y });
      }
      for (const p of at.values()) {
        w = Math.max(w, p.x + p.w + PAD);
        h = Math.max(h, p.y + p.h + PAD);
      }
      return { up, w, h, at: [...at.values()] };
    };
    // The header across or up, whichever makes the smaller box with the pads round it (across
    // when even), judged on the box not turned, so turning the unit does not change it.
    const area = (c) => Math.max(deepOwn.left + c.w + deepOwn.right, lengthOf("top") + 2 * CORNER, lengthOf("bottom") + 2 * CORNER)
      * Math.max(deepOwn.top + c.h + deepOwn.bottom, lengthOf("left") + 2 * CORNER, lengthOf("right") + 2 * CORNER);
    const flat = content(false), standing = content(true);
    const c = area(standing) < area(flat) ? standing : flat;
    // Turned with the unit, inside the pads, the header too: it moves no pad.
    const cw = quarter ? c.h : c.w, ch = quarter ? c.w : c.h;
    for (const p of c.at) {
      const r = turnRect(t, c.w, c.h, p);
      Object.assign(p.it, { rx: deep.left + r.x, ry: deep.top + r.y });
    }
    const side = turn.side(c.up ? "left" : "top");
    const head = {
      top: { side, x: deep.left, y: deep.top }, left: { side, x: deep.left, y: deep.top },
      bottom: { side, x: deep.left, y: deep.top + ch - HEADER }, right: { side, x: deep.left + cw - HEADER, y: deep.top },
    }[side];
    const box = {
      w: fit(["top", "bottom"], turned.w, deep.left + cw + deep.right, deep.left, deep.right),
      h: fit(["left", "right"], turned.h, deep.top + ch + deep.bottom, deep.top, deep.bottom),
      rx: 0, ry: 0, up: c.up, head,
    };
    u.frame = { t, w: cw, h: ch, drawn: { x: deep.left, y: deep.top }, own: { x: deepOwn.left, y: deepOwn.top } };
    const plain = { left: plainDepth("left"), right: plainDepth("right"), top: plainDepth("top"), bottom: plainDepth("bottom") };
    u.closed = { sides, box, deep, plain, up: box.up, head: box.head };
    u.items = items;
    u.w = box.w;
    u.h = box.h;
  }

  /*
   * A pad of a closed box, seen from outside: each slot labelled by its lane alone (the pin's name
   * is in its title), and a port with several positions as one of them, its positions counted
   * (`1–16 Rx`): the cables end on the pad, and the open box shows each position.
   */
  function closedPad(e) {
    const first = e.slots.filter((s) => s.position === 1);
    for (const s of e.slots) {
      const lane = s.label.replace(/^\d+ /, "");
      if (e.positions > 1) {
        s.index = first.findIndex((f) => f.lane === s.lane);
        s.text = s.position === 1 ? `1–${e.positions} ${lane}` : "";
      } else s.text = lane;
    }
    optical.sizePad(e);
  }

  /*
   * A pluggable, closed: its one pad, and its type on a strip as long as the pad (below a pad on
   * the top border, above it otherwise), longer only when the type's name needs it.
   */
  function sizeCompact(u, sides, deep) {
    const side = Object.keys(sides).find((k) => sides[k].length);
    const p = sides[side][0], e = p.e;
    const label = String(u.type ? u.type.name : "").length * SMALL_CHAR + 8;
    const box = upright(side)
      ? { w: Math.max(e.vw, label), h: STRIP + e.vh, rx: 0, ry: 0 }
      : { w: Math.max(e.hw, label), h: STRIP + e.hh, rx: 0, ry: 0 };
    p.off = upright(side) ? STRIP : (box.w - e.hw) / 2;
    u.closed = { sides, box, deep, plain: deep, up: false, head: { side: "top", x: 0, y: deep.top } };
    u.frame = null;
    u.items = [];
    u.w = box.w;
    u.h = box.h;
  }

  /*
   * The pad of a bay on a unit, by the bay's template: its cage (the bay itself, an ODU block's
   * port), which the module goes in, or else a connector of it, which the module goes next to.
   */
  function bayPad(u, template) {
    if (template == null) return { pad: null, cage: false };
    const elements = u.diagram.data.elements;
    const cage = elements.find((x) => x.kind === "connector" && x.key === `connector:${template}:`);
    if (cage) return { pad: cage.key, cage: true };
    const e = elements.find((x) => x.kind === "connector" && x.key.startsWith(`connector:${template}:`));
    return { pad: e ? e.key : null, cage: false };
  }

  /*
   * How a module in a cage turns: its ports (the side most of them are on, on its type's tab)
   * facing out of the unit, the way a pluggable's do. Null when nothing says (the module is not
   * in a cage, or has no ports on its type's tab).
   */
  function facingOut(u, child) {
    if (!u.diagram || !child.info) return null;
    const bay = u.bays.find((b) => b.key === child.bay);
    const { pad, cage } = bayPad(u, bay && bay.template);
    const place = cage && u.info && u.info.order.get(pad);
    if (!place) return null;
    const out = transform(u.turn, { x: 0, y: 0 }).side(place.side);
    const count = {};
    for (const e of child.diagram.data.elements) {
      const at = PORTS.includes(e.kind) && child.info.order.get(e.key);
      if (at) count[at.side] = (count[at.side] || 0) + 1;
    }
    const face = Object.keys(count).sort((a, b) => count[b] - count[a])[0];
    if (!face) return null;
    const turns = [{ r: 0, m: false }, { r: 0, m: true }, { r: 90, m: false }, { r: 270, m: false }, { r: 180, m: false }];
    return turns.find((t) => transform(t, { x: 0, y: 0 }).side(face) === out);
  }

  /*
   * The arrangement of a laid-out cell, turned and mirrored (`turn`) as one piece:
   * blocks (each turned whole: its width and height swap on a quarter turn, its pins stay on the
   * same points of its turned border), pins, pads, waypoints and docked boxes. Laying it out
   * again draws the same cell, turned. Each block also says where its header went (`head`:
   * the side its top turned to) and how far it was from the top (`top0`), for its text.
   */
  const HEADS = { 0: "top", 90: "right", 180: "bottom", 270: "left" };

  function turnCell(g, data, t, docked, turn) {
    const c = g.cell;
    const pins = {};
    for (const b of g.blocks) for (const p of [...b.ins, ...b.outs, ...b.digital]) pins[p.id] = turn.place(p.place);
    const quarter = ((t.r || 0) / 90) % 2 === 1;
    const items = {}, sizes = {};
    for (const was of g.blocks) {
      const w = quarter ? was.h : was.w, h = quarter ? was.w : was.h;
      const mid = turn.point({ x: was.x + was.w / 2, y: was.y + was.h / 2 });
      items[was.key] = { x: Math.round(mid.x - w / 2), y: Math.round(mid.y - h / 2) };
      sizes[was.key] = { w, h, head: HEADS[(t.r || 0) % 360], top0: was.top0 ?? was.top };
    }
    const pads = {};
    for (const e of g.elements) {
      const mid = e.at + optical.padLength(e, e.padSide) / 2;
      const on = { left: { x: c.x, y: mid }, right: { x: c.x + c.w, y: mid }, top: { x: mid, y: c.y }, bottom: { x: mid, y: c.y + c.h } }[e.padSide];
      const side = turn.side(e.padSide), p = turn.point(on);
      // An arrangement gives pads at full size; laying it out keeps their middles.
      pads[e.key] = { side, at: Math.round((upright(side) ? p.y : p.x) - optical.fullLength(e, side) / 2) };
    }
    const lines = {};
    for (const l of g.lines) if (l.waypoints.length) lines[l.key] = l.waypoints.map(turn.point);
    // A module in a cage goes with it; the others where the turn takes them.
    // Each at its drawing's size (`tw`, `th`) when it has one.
    const fixed = docked.map((d) => {
      const w = d.tw ?? d.w, h = d.th ?? d.h;
      if (d.cage) return { ...d, w, h };
      const box = g.docked[d.key];
      const mid = turn.point({ x: box.x + box.w / 2, y: box.y + box.h / 2 });
      return { ...d, w, h, fixed: { x: mid.x - w / 2, y: mid.y - h / 2 } };
    });
    return { arrangement: { items, pins, pads, lines, sizes }, docked: fixed };
  }

  /*
   * A laid-out cell made `k` times its size, about the origin: every place and size, each object
   * once (pins and slots are shared). Pads draw themselves at full size and scale down (`scale`);
   * blocks are drawn so too (see the drawing), their header offsets (`top`) staying the tab's.
   */
  function scaleCell(g, k) {
    const done = new Set();
    const rect = (r) => {
      if (!r || done.has(r)) return;
      done.add(r);
      for (const f of ["x", "y", "w", "h"]) if (typeof r[f] === "number") r[f] *= k;
    };
    rect(g.cell);
    rect(g.inner);
    for (const side of Object.keys(g.depth || {})) g.depth[side] *= k;
    for (const e of g.elements) {
      rect(e);
      if (typeof e.at === "number") e.at *= k;
      e.scale = (e.scale || 1) * k;
      e.slots.forEach(rect);
    }
    for (const b of g.blocks) {
      rect(b);
      b.k = k;
      [...b.ins, ...b.outs, ...b.digital].forEach(rect);
    }
    for (const p of g.pins.values()) rect(p);
    for (const s of g.slots.values()) rect(s);
    for (const l of g.lines) {
      l.points.forEach(rect);
      (l.waypoints || []).forEach(rect);
      if (l.jumps) l.jumps = l.jumps.map((xs) => xs.map((x) => x * k));
    }
    Object.values(g.docked).forEach(rect);
  }

  /* The box round two. */
  function around(a, b) {
    const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y);
    return { x, y, w: Math.max(a.x + a.w, b.x + b.w) - x, h: Math.max(a.y + a.h, b.y + b.h) - y };
  }

  /*
   * An open unit: its type's cell, arranged as on the tab (turned and mirrored with the unit),
   * with the modules in its bays (and its empty bays) docked inside by their bay connectors, or
   * where people put them.
   */
  function sizeOpen(u, items, t, view) {
    // Laid out as if not turned first, each module there as its drawing turned back (`tw`, `th`
    // its drawing); then the cell is turned as one piece.
    // In the tab's units (the cell is drawn at CELL_SCALE): the header and the modules at the
    // diagram's own size, so scaled up as much.
    const S = CELL_SCALE;
    const quarter = quarterOf(t);
    const docked = items.map((item) => {
      const bay = item.unit ? u.bays.find((b) => b.key === item.unit.bay) : item.bay;
      const own = { w: (quarter ? item.h : item.w) / S, h: (quarter ? item.w : item.h) / S };
      return { key: item.unit ? item.unit.key : item.bay.key, ...bayPad(u, bay && bay.template), ...own, tw: item.w / S, th: item.h / S };
    });
    const options = { header: HEADER / S, minWidth: (Math.max(textWidth(u.title), textWidth(u.type ? u.type.name : "")) + 2 * PAD + 4 * TEXT) / S, quick: quickCells };
    const data = { ...u.diagram.data, padScale: 1 }, info = u.info;
    const saved = info ? info.saved : null;
    let defaults = info ? info.defaults : null;
    // With every module docked: the cell the modules' places are kept from (`ref`), and the
    // most the cell may be; what the filters leave out counts too (`sizeWhole`).
    const all = optical.layout(data, saved, defaults, { ...options, docked });
    const ref = u.room ? u.room.ref : { ...all.cell }, turn = transform(t, { x: ref.x + ref.w / 2, y: ref.y + ref.h / 2 });
    // Turned, the cell is laid out again, turned as one piece about its middle.
    let arrangement = saved, g = all, turned = docked;
    if (!turn.identity) {
      ({ arrangement, docked: turned } = turnCell(all, data, t, docked, turn));
      defaults = null;
      g = optical.layout(data, arrangement, defaults, { ...options, docked: turned });
    }
    const inner = u.room ? u.room.inner : { ...g.inner };
    // Modules people moved: kept from the corner of the cell not turned (not out of a cage), so
    // they go round with it; drawn inside the most the cell may be, at the free place nearest
    // to where they were put: the unit holds all its modules, and moving them apart never
    // makes it bigger. The others close up, docked without them, and the cell shrinks round
    // what is in it.
    const out = docked.filter((d) => !d.cage && moved(view, d.key));
    if (out.length) {
      const rest = optical.layout(data, saved, info ? info.defaults : null, { ...options, docked: docked.filter((d) => !out.includes(d)) });
      const place = (box, d) => {
        const mid = turn.point({ x: box.x + box.w / 2, y: box.y + box.h / 2 });
        return { x: mid.x - d.tw / 2, y: mid.y - d.th / 2 };
      };
      const ownBox = (d) => ({ x: ref.x + view.get(d.key).x / S, y: ref.y + view.get(d.key).y / S, w: d.w, h: d.h });
      const final = docked.map((d) => {
        const drawing = { ...d, w: d.tw, h: d.th };
        if (d.cage) return drawing;
        return { ...drawing, fixed: place(out.includes(d) ? ownBox(d) : rest.docked[d.key], d), moved: out.includes(d) };
      });
      // Those people moved last: they make way for the others.
      final.sort((a, b) => Boolean(a.moved) - Boolean(b.moved));
      g = optical.layout(data, arrangement, defaults, { ...options, docked: final, inner });
    }
    // Drawn with all it holds, the others may have pushed a module past that.
    u.whole = { ref, inner: around(inner, g.inner) };
    // The frame the modules' places turn in: the cell not turned, turned about its middle.
    const fw = quarter ? ref.h : ref.w, fh = quarter ? ref.w : ref.h;
    const frame = { x: ref.x + ref.w / 2 - fw / 2, y: ref.y + ref.h / 2 - fh / 2 };
    scaleCell(g, S);
    u.frame = { t, w: fw * S, h: fh * S, drawn: { x: frame.x * S - g.cell.x, y: frame.y * S - g.cell.y }, own: { x: 0, y: 0 } };
    const corners = [{ x: g.cell.x, y: g.cell.y }, { x: g.cell.x + g.cell.w, y: g.cell.y + g.cell.h }]
      .concat(g.elements.flatMap((e) => [{ x: e.x, y: e.y }, { x: e.x + e.w, y: e.y + e.h }]), g.lines.flatMap((l) => l.points));
    const x0 = Math.min(...corners.map((p) => p.x)), y0 = Math.min(...corners.map((p) => p.y));
    u.geo = g;
    u.origin = { x: x0, y: y0 };
    // Where that frame's corner is in the drawing: it stays put while people move a module (the
    // cell shrinks round what is in it).
    u.anchor = { x: frame.x * S - x0, y: frame.y * S - y0 };
    u.items = items;
    for (const item of items) {
      const box = g.docked[item.unit ? item.unit.key : item.bay.key];
      Object.assign(item, { rx: box.x - x0, ry: box.y - y0 });
    }
    u.w = Math.ceil(Math.max(...corners.map((p) => p.x)) - x0);
    u.h = Math.ceil(Math.max(...corners.map((p) => p.y)) - y0);
  }

  /* The size of a unit's drawing, pads included, and where its parts sit inside it. */
  // While the service viewer tries ways to turn its boxes: their cells' lines drawn straight.
  let quickCells = false;

  function sizeUnit(model, u, view, outer = IDENTITY) {
    u.open = !u.compact; // a pluggable has nothing more to show
    const showChildren = u.kind === "device" || u.open;
    u.shownChildren = showChildren ? u.children : u.children.filter((c) => c.inCage);
    u.emptyBays = showChildren && !model.hideEmptyBays ? u.bays.filter((b) => !b.installed) : [];
    // A module in a cage is held by it: facing out of it, wherever people put or turned it.
    const placed = view.get(u.key) || {};
    // Any other turns with its parent, as one piece, and as people turned it in there.
    u.own = { r: placed.r || 0, m: Boolean(placed.m) };
    u.turn = u.caged ? u.facing || IDENTITY : compose(outer, u.own);
    for (const child of u.shownChildren) {
      const bay = u.bays.find((b) => b.key === child.bay);
      child.caged = child.inCage;
      child.facing = child.caged ? facingOut(u, child) : null;
      sizeUnit(model, child, view, u.turn);
    }
    // An empty bay: a small dashed box with its name, in its cage when it has one (where a
    // pluggable would be, as tall as one).
    for (const b of u.emptyBays) b.small = bayPad(u, b.template).cage;
    const items = [
      ...u.shownChildren.map((c) => ({ unit: c, w: c.w, h: c.h })),
      ...u.emptyBays.map((b) => ({ bay: b, w: String(b.name).length * SMALL_CHAR + 16, h: b.small ? 2 * STRIP : BAY_HEIGHT })),
    ];
    u.geo = null;
    u.closed = null;
    if (u.open) sizeOpen(u, items, u.turn, view);
    else sizeClosed(u, items, u.turn, view);
  }

  /*
   * The units drawn, sized first with all they hold (`model.whole`), the modules and empty bays the
   * filters leave out too: people placed the rest among them, so leaving them out moves nothing.
   * Done again only when it may change (`fresh`: always, to compare where the devices' corners are).
   */
  function sizeWhole(model, view, fresh) {
    const whole = model.whole;
    if (!whole) return;
    const key = JSON.stringify([...whole.units.values()].map((u) => {
      const at = view.get(u.key) || {}, parent = whole.units.get(u.parent);
      return [at.r || 0, Boolean(at.m), parent && parent.kind === "module" ? [at.x, at.y] : 0];
    }));
    if (whole.sizedFor === key && !fresh) return;
    whole.sizedFor = key;
    const was = quickCells;
    quickCells = !fresh;
    try {
      for (const d of whole.units.values()) if (d.kind === "device" && model.units.has(d.key)) sizeUnit(whole, d, view);
    } finally {
      quickCells = was;
    }
    for (const u of model.units.values()) u.room = whole.units.get(u.key).whole;
  }

  /*
   * How far the corner of each device's drawing is from where it would be with all it holds: a
   * saved view keeps the latter, whatever its filters.
   */
  function cornerShifts(model, view) {
    const shifts = new Map();
    if (!model.whole) return shifts;
    sizeWhole(model, view, true);
    for (const d of model.units.values()) {
      if (d.kind !== "device") continue;
      if (!d.anchor) sizeUnit(model, d, view); // drawn already, it is as it was sized
      const all = model.whole.units.get(d.key).anchor;
      if (all && d.anchor) shifts.set(d.key, { x: Math.round(all.x - d.anchor.x), y: Math.round(all.y - d.anchor.y) });
    }
    return shifts;
  }

  /* Where everything of a unit is, its drawing's corner at (x, y). */
  function placeUnit(u, x, y) {
    Object.assign(u, { x, y });
    u.pads = [];
    if (u.geo) {
      const g = u.geo, dx = x - u.origin.x, dy = y - u.origin.y;
      const move = (p) => Object.assign(p, { x: p.x + dx, y: p.y + dy });
      move(g.cell);
      move(g.inner);
      for (const e of g.elements) {
        move(e);
        for (const s of e.slots) move(s);
        u.pads.push(e);
      }
      for (const b of g.blocks) move(b);
      for (const p of g.pins.values()) if (p.x !== undefined && p.blockBox) move(p);
      for (const s of g.slots.values()) if (s.pin && !s.pin.block) Object.assign(s.pin, { x: s.x, y: s.y });
      for (const l of g.lines) {
        l.points.forEach(move);
        // Where it hops over the lines it crosses: x along its horizontal runs.
        if (l.jumps) l.jumps = l.jumps.map((xs) => xs.map((jx) => jx + dx));
      }
      u.box = { x: g.cell.x, y: g.cell.y, w: g.cell.w, h: g.cell.h };
      u.origin = { x, y }; // placed again, it moves from here
    } else {
      const { sides, box, deep, plain } = u.closed;
      const bx = x + box.rx, by = y + box.ry;
      u.box = { x: bx, y: by, w: box.w, h: box.h };
      // The pads inside the border, their slots on the border (where the cables come in): a
      // closed box is drawn from outside, the reverse of its type's tab (`outward`).
      // A cage holding a module is as deep as its side; the other pads keep their own depth.
      for (const [side, list] of Object.entries(sides)) {
        for (const { e, off } of list) {
          const along = (upright(side) ? by : bx) + off;
          const standing = upright(side);
          const depth = e.holds ? deep[side] : plain[side];
          e.padSide = side;
          e.outward = true;
          e.at = along;
          e.w = standing ? depth : e.hw;
          e.h = standing ? e.vh : depth;
          if (side === "left") Object.assign(e, { x: bx, y: along });
          else if (side === "right") Object.assign(e, { x: bx + box.w - e.w, y: along });
          else if (side === "top") Object.assign(e, { x: along, y: by });
          else Object.assign(e, { x: along, y: by + box.h - e.h });
          // The module in it, flush with the border: its ports are where the cables come in.
          const it = e.holds;
          if (it) {
            const at = {
              left: { x: e.x, y: e.y + CAGE_RIM }, right: { x: e.x + e.w - it.w, y: e.y + CAGE_RIM },
              top: { x: e.x + CAGE_RIM, y: e.y }, bottom: { x: e.x + CAGE_RIM, y: e.y + e.h - it.h },
            }[side];
            Object.assign(it, { rx: at.x - bx, ry: at.y - by });
          }
          for (const s of e.slots) {
            const a = along + slotAlong(side, s.index, e.scale);
            Object.assign(s, {
              left: { x: bx, y: a, nx: -1, ny: 0 }, right: { x: bx + box.w, y: a, nx: 1, ny: 0 },
              top: { x: a, y: by, nx: 0, ny: -1 }, bottom: { x: a, y: by + box.h, nx: 0, ny: 1 },
            }[side]);
          }
          u.pads.push(e);
        }
      }
    }
    u.padOf = new Map(u.pads.map((e) => [e.key, e]));
    // Modules and empty bays: docked in the cell, or in the closed box's row.
    const ox = u.geo ? x : u.box.x, oy = u.geo ? y : u.box.y;
    for (const item of u.items) {
      if (item.unit) placeUnit(item.unit, ox + item.rx, oy + item.ry);
      else Object.assign(item.bay, { x: ox + item.rx, y: oy + item.ry, w: item.w, h: item.h });
    }
  }

  /* The ends of each cable, pairing terminations the way the trace does. */
  function cablePairs(cable) {
    const pairs = [];
    if (cable.a.length === cable.b.length) cable.a.forEach((a, i) => pairs.push([a.key, cable.b[i].key]));
    else for (const a of cable.a) for (const b of cable.b) pairs.push([a.key, b.key]);
    return pairs;
  }

  const roots = (model) => [...model.groups.values()].filter((g) => !g.parent || !model.groups.has(g.parent));

  /*
   * The automatic places of the devices: ELK's layered algorithm over the groups (site,
   * location, rack, virtual chassis) as nested boxes, each device a node with its cabled pads as
   * ports, in the direction the light goes where the plugin knows it. Run on each load, with the
   * units sized as they are drawn.
   */
  async function autoPlace(model, view, elk) {
    for (const g of roots(model)) sizeGroup(model, g, view);
    const portOf = new Map(); // component key -> [device key, port]
    const node = (d) => {
      placeUnit(d, 0, 0);
      const ports = [];
      const visit = (u) => {
        for (const e of u.pads) {
          const c = u.diagram.componentOf.get(e.key);
          if (!c || !c.cable) continue;
          const mid = { x: e.x + e.w / 2, y: e.y + e.h / 2 };
          const side = e.padSide;
          const at = { left: { x: 0, y: mid.y }, right: { x: d.w, y: mid.y }, top: { x: mid.x, y: 0 }, bottom: { x: mid.x, y: d.h } }[side];
          const port = { id: `port:${c.key}`, width: 0, height: 0, x: at.x, y: at.y, layoutOptions: { "elk.port.side": { left: "WEST", right: "EAST", top: "NORTH", bottom: "SOUTH" }[side] } };
          ports.push(port);
          portOf.set(c.key, d.key);
        }
        for (const item of u.items) if (item.unit) visit(item.unit);
      };
      visit(d);
      return { id: d.key, width: d.w, height: d.h, layoutOptions: { "elk.portConstraints": "FIXED_POS" }, ports };
    };
    const group = (g) => ({
      id: g.key,
      layoutOptions: { "elk.padding": `[top=${GROUP_HEADER + GROUP_PAD},left=${GROUP_PAD},bottom=${GROUP_PAD},right=${GROUP_PAD}]` },
      children: [...g.children.map(group), ...g.devices.map(node)],
    });
    const children = roots(model).map(group);
    const edges = new Map();
    for (const cable of model.data.cables) {
      for (const [a, b] of cablePairs(cable)) {
        const ca = model.components.get(a), cb = model.components.get(b);
        if (!ca || !cb || !portOf.has(a) || !portOf.has(b) || portOf.get(a) === portOf.get(b)) continue;
        const [s, t] = ca.flow === "in" || cb.flow === "out" ? [b, a] : [a, b];
        edges.set(`${s}|${t}`, { id: `e${edges.size}`, sources: [`port:${s}`], targets: [`port:${t}`] });
      }
    }
    const result = await elk.layout({
      id: "root",
      layoutOptions: {
        "elk.algorithm": "layered", "elk.direction": "RIGHT", "elk.hierarchyHandling": "INCLUDE_CHILDREN",
        "elk.edgeRouting": "ORTHOGONAL", "elk.spacing.nodeNode": String(GAP), "elk.layered.spacing.nodeNodeBetweenLayers": String(COLUMN_GAP),
        "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES", "elk.padding": "[top=16,left=16,bottom=16,right=16]",
      },
      children,
      edges: [...edges.values()],
    });
    const places = new Map();
    const walk = (n, ox, oy) => {
      for (const c of n.children || []) {
        // On the grid, as a box people drag.
        if (model.units.has(c.id)) places.set(c.id, { x: Math.round((ox + c.x) / GRID) * GRID, y: Math.round((oy + c.y) / GRID) * GRID });
        walk(c, ox + c.x, oy + c.y);
      }
    };
    walk(result, 0, 0);
    return places;
  }

  /*
   * The places of a service's devices (the service viewer): one under the other, in the order its
   * way goes through them (`chain`), lined up on the left, on the grid. Each box people have not
   * turned or mirrored is turned and mirrored the way that makes its device's lines (inside it,
   * and its cables to the devices before and after it) shortest, as routed: so the signal comes
   * in from above and goes on below. A device first, then its modules out of cages, outer ones
   * first, down the chain; the way chosen goes into `view`, as if people had made it.
   */
  const ORIENTATIONS = [0, 90, 180, 270].flatMap((r) => [{ r, m: false }, { r, m: true }]);

  function chainPlace(model, view, chain) {
    const devices = chain.map((key) => model.units.get(key)).filter(Boolean);
    quickCells = true; // trying ways: their cells' lines straight
    try {
      orient(model, view, devices);
    } finally {
      quickCells = false;
    }
    for (const d of devices) sizeUnit(model, d, view);
    return column(devices);
  }

  /* The devices one under the other, their left sides lined up, each placed there; their places. */
  function column(devices) {
    const onGrid = (v) => Math.ceil(v / GRID) * GRID;
    const places = new Map();
    let y = 0;
    for (const d of devices) {
      const at = { x: 0, y };
      places.set(d.key, at);
      placeUnit(d, at.x, at.y);
      y = onGrid(y + d.h + COLUMN_GAP);
    }
    return places;
  }

  function orient(model, view, devices) {
    const inside = (u) => (u.shownChildren || []).filter((c) => !c.caged && !c.compact).flatMap((c) => [c, ...inside(c)]);
    for (const d of devices) sizeUnit(model, d, view);
    const free = new Set(devices.flatMap((d) => [d, ...inside(d)]).filter((u) => !view.has(u.key)).map((u) => u.key));
    // How long a device's lines are, routed as they are drawn.
    const length = (d) => {
      const touches = (anchor) => Boolean(anchor && anchor.unit) && model.topDevice(anchor.unit.key) === d.key;
      const edges = buildEdges(model).filter((e) => touches(e.a) || touches(e.b));
      placeExternals(model, edges);
      routeAll(edges, model);
      let sum = 0;
      for (const e of edges) {
        for (let i = 1; i < (e.points || []).length; i++) {
          sum += Math.abs(e.points[i].x - e.points[i - 1].x) + Math.abs(e.points[i].y - e.points[i - 1].y);
        }
      }
      return sum;
    };
    column(devices);
    for (const d of devices) {
      for (const u of [d, ...inside(d)]) {
        if (!free.has(u.key)) continue;
        let best = null;
        for (const way of ORIENTATIONS) {
          view.set(u.key, way);
          sizeUnit(model, d, view);
          column(devices);
          const now = length(d);
          if (!best || now < best.length - 1) best = { way, length: now }; // as it is, unless shorter
        }
        if (best.way.r || best.way.m) view.set(u.key, best.way);
        else view.delete(u.key);
        sizeUnit(model, d, view);
        column(devices);
      }
    }
  }

  function sizeGroup(model, g, view) {
    for (const child of g.children) sizeGroup(model, child, view);
    for (const d of g.devices) sizeUnit(model, d, view);
  }

  /* A group's frame: round its devices and the groups inside it. */
  function frameGroup(g) {
    const boxes = [...g.children.map(frameGroup).filter(Boolean), ...g.devices.map((d) => ({ x: d.x, y: d.y, w: d.w, h: d.h }))];
    if (!boxes.length) return null;
    const x0 = Math.min(...boxes.map((b) => b.x)) - GROUP_PAD, y0 = Math.min(...boxes.map((b) => b.y)) - GROUP_PAD - GROUP_HEADER;
    const x1 = Math.max(...boxes.map((b) => b.x + b.w)) + GROUP_PAD, y1 = Math.max(...boxes.map((b) => b.y + b.h)) + GROUP_PAD;
    Object.assign(g, { x: x0, y: y0, w: Math.max(x1 - x0, textWidth(g.name) + 2 * GROUP_PAD + 40), h: y1 - y0 });
    return g;
  }

  /*
   * Where everything is: each unit sized (turned and mirrored as people set it), each device
   * where people put it or else where ELK did (`auto`), none on another, and the groups round
   * them. `view` maps a unit's key to {x, y, r, m}. `hold` maps a device's key to where its
   * anchor stays (while one of its modules is dragged).
   */
  function layout(model, view, auto, hold) {
    view = view || new Map();
    const devices = [...model.units.values()].filter((u) => u.kind === "device");
    sizeWhole(model, view);
    for (const d of devices) sizeUnit(model, d, view);
    let below = 16;
    const items = [];
    for (const d of devices) {
      const held = hold && hold.get(d.key);
      if (held) {
        items.push({ d, x: held.x - (d.anchor ? d.anchor.x : 0), y: held.y - (d.anchor ? d.anchor.y : 0), w: d.w, h: d.h, people: true });
        continue;
      }
      const at = (moved(view, d.key) && view.get(d.key)) || (auto && auto.get(d.key));
      if (at) items.push({ d, x: at.x, y: at.y, w: d.w, h: d.h, people: moved(view, d.key) });
    }
    for (const d of devices) {
      if (items.some((it) => it.d === d)) continue;
      items.push({ d, x: 16, y: below, w: d.w, h: d.h, people: false });
      below += d.h + GAP;
    }
    // What people placed first, then the rest, nearest to where each wants to be.
    items.sort((a, b) => b.people - a.people);
    apart(items, GAP, undefined, GRID);
    for (const it of items) placeUnit(it.d, it.x, it.y);
    const frames = roots(model).map(frameGroup).filter(Boolean);
    const all = [...frames, ...items];
    const x0 = Math.min(0, ...all.map((b) => b.x)) - 16, y0 = Math.min(0, ...all.map((b) => b.y)) - 16;
    return {
      roots: roots(model), x: x0, y: y0,
      width: Math.max(...all.map((b) => b.x + b.w), 300) + 16, height: Math.max(...all.map((b) => b.y + b.h), 60) + 32,
    };
  }

  /*
   * What a key is drawn as: its own shape when it is drawn, else the nearest box that is.
   */

  function anchorOf(model, key) {
    const component = model.components.get(key);
    if (component) {
      const unit = model.units.get(component.unit);
      if (unit && model.drawn(unit) && unit.padOf) {
        const pad = unit.padOf.get(unit.diagram.elementOf.get(key));
        if (pad) return { kind: "pad", key, pad, unit };
      }
      const box = model.nearestDrawn(component.unit);
      return box ? { kind: "box", key: box.key, unit: box } : null;
    }
    if (model.external.has(key)) return { kind: "external", key, external: model.external.get(key) };
    return null;
  }

  /* A pin of a unit: itself when the unit is open, the pad it is on when closed, else the nearest box. */
  function pinAnchor(model, unitKey, pinId) {
    const unit = model.units.get(unitKey);
    if (unit && model.drawn(unit)) {
      if (unit.geo) {
        const pin = unit.geo.pins.get(pinId);
        if (pin && pin.x !== undefined) return { kind: "pin", key: `pin:${unitKey}:${pinId}`, pin, unit };
      }
      const described = unit.diagram.data.pins.find((p) => p.id === pinId);
      const pad = described && described.element && unit.padOf && unit.padOf.get(described.element);
      if (pad) return { kind: "pad", key: `pin:${unitKey}:${pinId}`, pad, unit };
    }
    const box = model.nearestDrawn(unitKey);
    return box ? { kind: "box", key: box.key, unit: box } : null;
  }

  /* The box keys an anchor is inside, itself included. */
  function anchorUnits(model, anchor) {
    return anchor && anchor.unit ? model.ancestors(anchor.unit.key) : [];
  }

  /* Whether two anchors are one inside the other, so a line between them says nothing. */
  function nested(model, a, b) {
    if (a.kind === "box" && anchorUnits(model, b).includes(a.key)) return true;
    if (b.kind === "box" && anchorUnits(model, a).includes(b.key)) return true;
    return a.key === b.key;
  }

  /*
   * Edges: cables (aggregated between boxes), port mappings and cross-connects inside open
   * units, and backplane joins. Internal links are part of each open unit's drawing.
   */

  function buildEdges(model) {
    const edges = new Map();
    const add = (kind, a, b, member, cls) => {
      if (!a || !b || nested(model, a, b)) return;
      const aggregate = kind === "cable" && (a.kind === "box" || b.kind === "box");
      const id = aggregate ? `${kind}:${[a.key, b.key].sort().join("|")}` : `${kind}:${member}:${a.key}|${b.key}`;
      if (!edges.has(id)) edges.set(id, { id, kind, a, b, members: [], cls: cls || "" });
      const e = edges.get(id);
      if (!e.members.includes(member)) e.members.push(member);
    };
    for (const cable of model.data.cables) {
      for (const [ka, kb] of cablePairs(cable)) add("cable", anchorOf(model, ka), anchorOf(model, kb), `cable:${cable.id}`);
    }
    // Front-to-rear mappings inside an open unit, between the two pads, across the cell.
    for (const m of model.data.mappings) {
      const a = anchorOf(model, m.front), b = anchorOf(model, m.rear);
      if (a && b && a.kind === "pad" && b.kind === "pad" && a.unit === b.unit && a.unit.geo) {
        add("mapping", { ...a, inner: true }, { ...b, inner: true }, `mapping:${m.id}`, " dwdm-mapping");
        edges.get(`mapping:mapping:${m.id}:${a.key}|${b.key}`).inside = a.unit;
      }
    }
    for (const u of model.units.values()) {
      if (!u.geo || !model.drawn(u)) continue;
      const h = model.hardware.get(u.key);
      if (!h) continue;
      const pinOf = (id) => {
        const pin = u.geo.pins.get(id);
        return pin && pin.x !== undefined ? { kind: "pin", key: `pin:${u.key}:${id}`, pin, unit: u } : null;
      };
      for (const xc of h.cross_connects || []) {
        const a = pinOf(xc.source), b = pinOf(xc.target);
        if (a && b) {
          add("xc", a, b, xc.key, xc.kind === "digital" ? " dwdm-digital" : "");
          edges.get(`xc:${xc.key}:${a.key}|${b.key}`).inside = u;
        }
      }
      for (const j of h.joins || []) {
        const a = pinAnchor(model, j.a[0], j.a[1]), b = pinAnchor(model, j.b[0], j.b[1]);
        add("join", a, b, `join:${j.a.join(":")}:${j.b.join(":")}`, " dwdm-join");
        const e = a && b && edges.get(`join:join:${j.a.join(":")}:${j.b.join(":")}:${a.key}|${b.key}`);
        if (e && j.a[0] === u.key) e.inside = u;
      }
    }
    return [...edges.values()];
  }

  /* How far down a unit's box its header is: below the pads on its top border. */
  const headTop = (u) => (u.geo ? u.geo.depth.top : u.closed ? u.closed.deep.top : 0);

  /* Where a line leaves an anchor, toward a point: out of a pad, or into the cell for a mapping. */
  function endpoint(anchor, toward) {
    switch (anchor.kind) {
      case "pad": {
        const e = anchor.pad, side = e.padSide;
        const out = optical.SIDES[side], sign = anchor.inner ? -1 : 1;
        const outer = { left: { x: e.x, y: e.y + e.h / 2 }, right: { x: e.x + e.w, y: e.y + e.h / 2 }, top: { x: e.x + e.w / 2, y: e.y }, bottom: { x: e.x + e.w / 2, y: e.y + e.h } }[side];
        const inner = { left: { x: e.x + e.w, y: e.y + e.h / 2 }, right: { x: e.x, y: e.y + e.h / 2 }, top: { x: e.x + e.w / 2, y: e.y + e.h }, bottom: { x: e.x + e.w / 2, y: e.y } }[side];
        return { ...(anchor.inner ? inner : outer), nx: out.nx * sign, ny: out.ny * sign };
      }
      case "pin":
        return { x: anchor.pin.x, y: anchor.pin.y, nx: anchor.pin.nx, ny: anchor.pin.ny };
      case "box": {
        const b = anchor.unit.box, cy = b.y + Math.min(b.h / 2, headTop(anchor.unit) + HEADER / 2 + 6);
        return toward.x >= b.x + b.w / 2 ? { x: b.x + b.w, y: cy, nx: 1, ny: 0 } : { x: b.x, y: cy, nx: -1, ny: 0 };
      }
      case "bay":
        return { x: anchor.bay.x + anchor.bay.w / 2, y: anchor.bay.y, nx: 0, ny: -1 };
      case "external":
        return { x: anchor.x, y: anchor.y, nx: -anchor.nx, ny: -anchor.ny };
      default:
        return { x: 0, y: 0, nx: 1, ny: 0 };
    }
  }

  const centre = (anchor) => {
    switch (anchor.kind) {
      case "pad": return { x: anchor.pad.x + anchor.pad.w / 2, y: anchor.pad.y + anchor.pad.h / 2 };
      case "pin": return { x: anchor.pin.x, y: anchor.pin.y };
      case "box": return { x: anchor.unit.box.x + anchor.unit.box.w / 2, y: anchor.unit.box.y + anchor.unit.box.h / 2 };
      case "bay": return { x: anchor.bay.x + anchor.bay.w / 2, y: anchor.bay.y };
      case "external": return { x: anchor.x, y: anchor.y };
      default: return { x: 0, y: 0 };
    }
  };

  /*
   * An external end sits just out of what it is cabled to, the way that faces: level with its
   * pad, past the border of the outermost box the pad is in; a box's at its right. Its label
   * runs on that way (up or down the page across a top or bottom border), at the free place
   * nearest to there, clear of the devices and of the other labels. A cable's own label lies on the
   * middle of its line, so a line across the page is long enough for it. Returns the labels' extent.
   */
  function placeExternals(model, edges) {
    const half = (ROW * TEXT) / 2;
    const labels = [];
    for (const e of edges) {
      for (const [mine, other] of [[e.a, e.b], [e.b, e.a]]) {
        if (mine.kind !== "external" || mine.y !== undefined) continue;
        const from = endpoint(other, { x: Infinity, y: centre(other).y });
        const { nx, ny } = from;
        const out = anchorUnits(model, other).map((k) => model.units.get(k).box).filter(Boolean).reduce((far, b) => {
          const edge = nx > 0 ? b.x + b.w : nx < 0 ? b.x : ny > 0 ? b.y + b.h : b.y;
          return (nx || ny) * (edge - far) > 0 ? edge : far;
        }, nx ? from.x : from.y);
        // The end, then the label from 6·TEXT past it: its box, from the end on.
        const length = 6 * TEXT + textWidth(externalLabel(mine.external));
        const reach = nx ? Math.max(EXTERNAL_GAP, cableLabelWidth(cablesOf(model, e)) + 4 * GAP) : EXTERNAL_GAP;
        const x = nx ? out + nx * reach : from.x, y = nx ? from.y : out + ny * reach;
        const box = nx
          ? { x: nx > 0 ? x : x - length, y: y - half, w: length, h: 2 * half }
          : { x: x - half, y: ny > 0 ? y : y - length, w: 2 * half, h: length };
        labels.push({ ...box, anchor: mine, nx, ny });
      }
    }
    if (!labels.length) return null;
    const devices = [...model.units.values()].filter((u) => u.kind === "device" && u.box && model.drawn(u)).map((u) => u.box);
    // As apart() would place them all, but only those not free where they want to be (it is slow).
    const placed = [], gap = 4;
    const clear = (l) => [...devices, ...placed].every((p) => l.x >= p.x + p.w + gap || l.x + l.w + gap <= p.x || l.y >= p.y + p.h + gap || l.y + l.h + gap <= p.y);
    for (const l of labels) {
      if (!clear(l)) apart([l], gap, undefined, 0, [...devices, ...placed]);
      placed.push(l);
    }
    for (const l of labels) {
      const { nx, ny } = l;
      const x = nx > 0 ? l.x : nx < 0 ? l.x + l.w : l.x + l.w / 2;
      const y = ny > 0 ? l.y : ny < 0 ? l.y + l.h : l.y + l.h / 2;
      Object.assign(l.anchor, { x, y, nx, ny });
    }
    return {
      x0: Math.min(...labels.map((l) => l.x)), y0: Math.min(...labels.map((l) => l.y)),
      x1: Math.max(...labels.map((l) => l.x + l.w)), y1: Math.max(...labels.map((l) => l.y + l.h)),
    };
  }

  /* The cables a line is drawn for. */
  const cablesOf = (model, e) => e.members.filter((m) => m.startsWith("cable:")).map((m) => model.data.cables.find((c) => `cable:${c.id}` === m)).filter(Boolean);

  /* What a cable's label says: the types and the profiles of the cables on its line. */
  function cableTexts(cables) {
    const names = (values, missing) => [...new Set(values.map((v) => v || missing))].join(", ");
    return { type: names(cables.map((c) => c.type), "no type"), profile: names(cables.map((c) => c.profile), "no profile") };
  }

  function cableLabelWidth(cables) {
    if (!cables.length) return 0;
    const { type, profile } = cableTexts(cables);
    return `${type} · ${profile}`.length * CABLE_CHAR + 16;
  }

  function externalLabel(x) {
    if (!x.device) return "Outside the scope (restricted)";
    const where = [x.site && x.site.name, x.rack && x.rack.name].filter(Boolean).join(" / ");
    return `${x.device.name} · ${x.name}${where ? ` (${where})` : ""}`;
  }

  /*
   * What lines go round: the boxes of closed units with no modules drawn in them, the blocks
   * and modules of open ones (an open unit without modules is one box), and empty bays.
   */
  function obstaclesOf(model) {
    const boxes = [];
    const visit = (u) => {
      const inside = u.items.filter((it) => it.unit && !it.inPad);
      if (!inside.length) boxes.push(u.box);
      else {
        // A box with modules inside lets lines in; its blocks and its pads still keep them out.
        if (u.geo) boxes.push(...u.geo.blocks);
        boxes.push(...u.pads);
      }
      for (const it of u.items) {
        if (it.unit) visit(it.unit);
        else boxes.push({ x: it.bay.x, y: it.bay.y, w: it.bay.w, h: it.bay.h });
      }
    };
    for (const u of model.units.values()) if (u.kind === "device") visit(u);
    return boxes;
  }

  /*
   * Every line's route: orthogonal, round the boxes in the way, out of each pad square; a
   * cross-connect, a mapping or a backplane join inside its unit's cell. Lines that would run
   * along the same track run side by side. A cable people moved (`view`, by `cable:<id>`) passes
   * through the point they put it at, its label there.
   */
  function routeAll(edges, model, view = new Map()) {
    const obstacles = obstaclesOf(model);
    const used = new Map(); // a bucket of x (or y) -> how many runs share it
    for (const e of edges) {
      const ca = centre(e.a), cb = centre(e.b);
      const s = endpoint(e.a, cb), t = endpoint(e.b, ca);
      const bucket = `${Math.round((s.x + t.x) / 80)}:${s.ny || t.ny ? "h" : "v"}`;
      const n = used.get(bucket) || 0;
      used.set(bucket, n + 1);
      const offset = ((n % 9) - 4) * 6;
      const u = e.inside;
      const at = e.kind === "cable" ? e.members.map((m) => view.get(m)).find(Boolean) : null;
      e.waypoints = at ? [{ x: at.x, y: at.y }] : [];
      const block = e.kind === "xc" && e.a.kind === "pin" && e.b.kind === "pin" && e.a.pin.blockBox === e.b.pin.blockBox ? e.a.pin.blockBox : null;
      if (block) {
        // A cross-connect is set inside its switching block: from pin to pin through the block,
        // its border the wall.
        const n = (used.get(block) || 0) + 1;
        used.set(block, n);
        const inward = (p) => ({ ...p, nx: -p.nx, ny: -p.ny });
        e.points = optical.route(inward(s), inward(t), (((n - 1) % 5) - 2) * 6, [], { boxes: [], cell: block });
        continue;
      }
      const scene = u ? { boxes: [...u.geo.blocks, ...Object.values(u.geo.docked)], cell: u.geo.inner } : { boxes: obstacles };
      e.points = optical.route(s, t, offset, e.waypoints, scene);
    }
    optical.separate(edges.filter((e) => !e.inside), obstacles, null);
    crossings(edges);
  }

  /*
   * Trace: which drawn keys a trace result lights up.
   */

  function traceKeys(model, result) {
    const keys = new Set();
    const lightUnit = (unitKey) => model.ancestors(unitKey).forEach((k) => keys.add(k));
    for (const [unit, pin] of result.pins || []) {
      keys.add(`pin:${unit}:${pin}`);
      lightUnit(unit);
    }
    for (const [unit, block] of result.blocks || []) keys.add(`block:${unit}:${block}`);
    for (const [unit, block] of result.odu_blocks || []) keys.add(`block:${unit}:odu-${block}`);
    for (const [unit, linkId] of result.links || []) keys.add(`link:${unit}:${linkId}`);
    for (const [kind, id] of result.lanes || []) {
      const key = `${kind}:${id}`;
      keys.add(key);
      const c = model.components.get(key);
      if (c) lightUnit(c.unit);
    }
    for (const id of result.cables || []) keys.add(`cable:${id}`);
    for (const id of result.mappings || []) keys.add(`mapping:${id}`);
    for (const [kind, id] of result.cross_connects || []) keys.add(`xc:${kind}:${id}`);
    return keys;
  }

  const api = { prepareTypes, buildModel, hueOf, autoPlace, chainPlace, layout, buildEdges, placeExternals, routeAll, traceKeys, externalLabel, anchorOf };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
    return;
  }

  /*
   * The page.
   */

  function readState() {
    const params = new URLSearchParams(window.location.search);
    // Without boxes named in the URL, the saved view says which are open.
    const expanded = params.getAll("expand");
    return { params, expanded: new Set(expanded), expandGiven: expanded.length > 0, selected: params.get("select") };
  }

  function writeState(state) {
    const params = new URLSearchParams(window.location.search);
    params.delete("expand");
    for (const k of [...state.expanded].sort(natural)) params.append("expand", k);
    if (state.selected) params.set("select", state.selected);
    else params.delete("select");
    window.history.replaceState(null, "", `${window.location.pathname}?${params}`);
  }

  function dataQuery(state) {
    const params = new URLSearchParams(window.location.search);
    params.delete("select");
    params.delete("expand");
    for (const k of state.expanded) params.append("expand", k);
    if (state.expandGiven) params.set("expand_set", "1");
    return params.toString();
  }

  /* A saved view's places, as {x, y, r, m} by unit. */
  function viewFrom(saved) {
    return new Map(Object.entries((saved && saved.positions) || {}).map(([k, [x, y, r, m]]) => [k, k.startsWith("cable:") ? { x, y } : { x, y, r, m }]));
  }

  function start(container) {
    const config = JSON.parse(document.getElementById(container.dataset.dwdmSiteDiagram).textContent);
    const panel = document.getElementById("dwdm-site-panel");
    const status = document.getElementById("dwdm-site-status");
    const state = readState();
    let model = null;
    let svg = null;
    let elementsByKey = new Map();
    let pinNodes = new Map(); // circle -> { unit, pin, key }
    let padNodes = new Map(); // a component's pad -> { component, pad, unit }
    let dragged = false;
    let picked = new Set(); // boxes picked together (two or more), to align or move at once
    const history = []; // the view before each change, for Undo
    const elk = root.ELK ? new root.ELK() : null;
    const typeCache = new Map(); // each hardware type's arrangement, worked out once
    let auto = null; // ELK's places for the devices
    let geo = null; // the drawing's extent
    let extent = null; // the drawing's extent, the externals and lines included
    let farNames = []; // the units' names drawn for when the view is zoomed out
    let shownScale = null; // the scale they are sized for
    // The view: where people put units and how they turned them, by unit key ({x, y, r, m}), and
    // the point each cable they moved passes through, by cable key ({x, y}).
    state.view = new Map();
    let saved = null; // the saved view the page opens, as the data gave it
    let everyUnit = new Set(); // the units of the scope, those the filters leave out too
    let viewLoaded = false;
    let dirty = false;
    const buttons = {};
    for (const name of ["undo", "save", "save-as", "discard", "auto", "reset"]) buttons[name] = document.querySelector(`[data-dwdm-view=${name}]`);

    async function load() {
      status.textContent = "Loading…";
      const response = await fetch(`${config.data_url}?${dataQuery(state)}`, { credentials: "same-origin", headers: { Accept: "application/json" } });
      if (!response.ok) {
        status.textContent = `Could not load the diagram: ${response.statusText}`;
        return;
      }
      const data = await response.json();
      if (!data.scope) {
        status.textContent = config.choose || "Choose a site, location, rack or virtual chassis.";
        container.replaceChildren();
        return;
      }
      status.textContent = data.units.length
        ? `${data.units.length} units, ${data.cables.length} cables.`
        : "No devices you may view in this scope.";
      let types;
      try {
        types = await prepareTypes(data, elk, typeCache);
      } catch (error) {
        status.textContent = `Could not lay out the hardware types: ${error.message || error}`;
        return;
      }
      if (!state.expandGiven) {
        state.expanded = new Set(data.expanded || []);
        state.expandGiven = true;
        writeState(state);
      }
      saved = data.view;
      everyUnit = new Set(data.units.map((u) => u.key));
      model = buildModel(data, state.expanded, types);
      // The service viewer draws only what its service goes through.
      model.hideEmptyBays = ["True", "true", "1"].includes(state.params.get("hide_empty_bays")) || Boolean(data.chain);
      if (!data.chain && (data.filtered || model.hideEmptyBays)) model.whole = buildModel({ ...data, filtered: false }, state.expanded, types);
      if (!viewLoaded) {
        state.view = viewFrom(saved);
        for (const [key, by] of cornerShifts(model, state.view)) {
          const at = state.view.get(key);
          if (moved(state.view, key)) state.view.set(key, { ...at, x: at.x + by.x, y: at.y + by.y });
        }
        viewLoaded = true;
      }
      try {
        if (data.chain) auto = chainPlace(model, state.view, data.chain);
        else auto = elk ? await autoPlace(model, state.view, elk) : null;
      } catch (error) {
        auto = null;
        status.textContent = `Automatic layout failed: ${error.message || error}`;
      }
      const first = !view.cam;
      draw();
      showButtons();
      if (state.selected) select(state.selected, false);
      else if (serviceParam()) lightUpService(serviceParam());
      if (first && state.selected) focusOn(state.selected);
    }

    function register(node, ...keys) {
      node.dataset.keys = keys.join(" ");
      for (const k of keys) {
        if (!elementsByKey.has(k)) elementsByKey.set(k, []);
        elementsByKey.get(k).push(node);
      }
    }

    function draw() {
      container.replaceChildren();
      elementsByKey = new Map();
      geo = layout(model, state.view, auto, drag && drag.hold);
      // A device held still while one of its modules is dragged: kept where it went.
      for (const [key, held] of (drag && drag.hold) || []) {
        const d = model.units.get(key);
        if (Math.round(d.x) !== Math.round(held.from.x) || Math.round(d.y) !== Math.round(held.from.y)) {
          state.view.set(key, { ...(state.view.get(key) || {}), x: Math.round(d.x), y: Math.round(d.y) });
        }
      }
      const edges = buildEdges(model);
      const labels = placeExternals(model, edges);
      routeAll(edges, model, state.view);
      const points = edges.flatMap((e) => e.points);
      const x0 = Math.min(geo.x, ...points.map((p) => p.x - 30), labels ? labels.x0 - 16 : Infinity);
      const y0 = Math.min(geo.y, ...points.map((p) => p.y - 30), labels ? labels.y0 - 16 : Infinity);
      const x1 = Math.max(geo.width, ...points.map((p) => p.x + 30), labels ? labels.x1 + 16 : -Infinity);
      const y1 = Math.max(geo.height, ...points.map((p) => p.y + 30), labels ? labels.y1 + 16 : -Infinity);
      extent = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
      svg = el("svg", { width: "100%", height: "100%" }, container);
      farNames = [];
      shownScale = null;

      const groupLayer = el("g", {}, svg), boxLayer = el("g", {}, svg), edgeLayer = el("g", {}, svg), pinLayer = el("g", {}, svg);
      const farLayer = el("g", { class: "dwdm-far-names" }, svg);
      const drawGroup = (g) => {
        const node = el("g", { class: `dwdm-group dwdm-group-${g.kind}` }, groupLayer);
        el("rect", { x: g.x, y: g.y, width: g.w, height: g.h, rx: 8, class: "dwdm-group-box" }, node);
        const a = link(node, g.url, g.name);
        text(a, g.x + GROUP_PAD, g.y + GROUP_HEADER / 2 + 2, `${{ site: "Site", location: "Location", rack: "Rack", vc: "Virtual chassis" }[g.kind]}: ${g.name}`, "dwdm-group-name");
        for (const child of g.children) if (child.w !== undefined) drawGroup(child);
        for (const d of g.devices) drawUnit(d);
      };
      const drawUnit = (u) => {
        const hue = hueOf(u.hardware_type);
        const node = el("g", { class: `dwdm-unit dwdm-${u.kind}${u.geo ? " dwdm-open" : ""}${hue === null ? "" : " dwdm-typed"}` }, boxLayer);
        if (hue !== null) node.style.setProperty("--dwdm-hue", hue);
        register(node, u.key);
        const b = u.box;
        const box = el("rect", { x: b.x, y: b.y, width: b.w, height: b.h, rx: 6, class: "dwdm-unit-box" }, node);
        box.dataset.unit = u.key;
        el("title", {}, box).textContent = `${u.name}: click to select, drag to move`;
        box.addEventListener("click", (event) => clickUnit(event, u.key));
        if (u.compact) {
          // A pluggable: its type on the strip by its pad, and no header.
          const label = text(node, b.x + b.w / 2, b.y + headTop(u) + STRIP / 2, u.type ? u.type.name : u.title, "dwdm-unit-small", "middle");
          label.dataset.unit = u.key;
          label.addEventListener("click", (event) => clickUnit(event, u.key));
        } else {
          // The header (name, type) below the pads on the top border.
          const head = u.closed ? u.closed.head : { side: "top", x: 0, y: headTop(u) };
          const up = head.side === "left" || head.side === "right";
          const hx = b.x + head.x, hy = b.y + head.y;
          const typeLine = [u.type && u.type.name, u.kind === "device" && u.position != null ? `U${u.position}` : ""].filter(Boolean).join(" · ");
          const line = (k, content, cls) => {
            if (!up) return text(node, hx + 6 * TEXT, hy + k * TEXT, content, cls);
            const x = hx + k * TEXT, y = hy + 6 * TEXT;
            const label = text(node, x, y, content, cls, "end");
            label.setAttribute("transform", `rotate(-90 ${x} ${y})`);
            return label;
          };
          const title = line(12, u.title, "dwdm-unit-name");
          title.dataset.unit = u.key;
          title.addEventListener("click", (event) => clickUnit(event, u.key));
          line(26, typeLine, "dwdm-unit-type");
          // Zoomed out, its name in a size the screen can show (see `onView`), where the
          // header is: across the top, or up the left.
          const far = text(farLayer, hx + 6, hy + 6, u.title, "dwdm-far-name", up ? "end" : "start");
          far.setAttribute("dominant-baseline", "hanging");
          if (up) far.setAttribute("transform", `rotate(-90 ${hx + 6} ${hy + 6})`);
          far.dataset.unit = u.key;
          far.dataset.fit = String(Math.max(0, (up ? b.h : b.w) - 12) / (String(u.title).length * 0.62));
          far.addEventListener("click", (event) => clickUnit(event, u.key));
          farNames.push(far);
        }

        // Its pads: a component's selects it, and a cable can be dragged from one to another.
        for (const e of u.pads) {
          const component = u.diagram.componentOf.get(e.key);
          const what = component ? `${KIND_LABELS[component.kind] || ""} ${component.name}` : `${e.kind_label} ${e.name}`;
          const pad = optical.drawPad(node, e, component && can.add_cable ? `${what}: click to select, drag to another port to cable them` : what);
          pad.classList.add("dwdm-pad");
          if (component) {
            register(pad, component.key);
            padNodes.set(pad, { component, pad: e, unit: u });
            pad.addEventListener("click", (event) => (event.stopPropagation(), dragged ? null : select(component.key)));
          }
          for (const slot of e.slots) {
            if (e.holds && e.outward) continue; // a closed box's cage: the module in it shows its ports
            const own = slot.pin && !slot.pin.block;
            const glyph = optical.glyph(node, slot, `dwdm-slot dwdm-slot-${slot.lane}${slot.pin ? "" : " dwdm-free"}${own ? " dwdm-own" : ""}`);
            el("title", {}, glyph).textContent = slot.pin ? `${e.name} ${slot.label}: ${slot.pin.name}` : `${e.name} ${slot.label}`;
            if (own) register(glyph, `pin:${u.key}:${slot.pin.id}`);
          }
        }

        // An open unit: its blocks and internal links, as on its type's tab.
        if (u.geo) {
          for (const blk of u.geo.blocks) {
            const g = el("g", { class: "dwdm-block" }, node);
            register(g, `block:${u.key}:${blk.id}`);
            // Drawn at the tab's size about its corner, then scaled down with the cell.
            const k = blk.k || 1;
            const full = (p) => ({ ...p, x: blk.x + (p.x - blk.x) / k, y: blk.y + (p.y - blk.y) / k });
            const big = { ...blk, w: blk.w / k, h: blk.h / k, ins: blk.ins.map(full), outs: blk.outs.map(full), digital: blk.digital.map(full) };
            const inner = el("g", k === 1 ? {} : { transform: `matrix(${k} 0 0 ${k} ${blk.x * (1 - k)} ${blk.y * (1 - k)})` }, g);
            el("rect", { x: big.x, y: big.y, width: big.w, height: big.h, rx: 6, class: "dwdm-block-box" }, inner);
            blockText(inner, big);
            g.addEventListener("click", (event) => (event.stopPropagation(), select(`block:${u.key}:${blk.id}`)));
          }
          for (const c of u.geo.lines) {
            const g = el("g", { class: "dwdm-edge dwdm-edge-link" }, node);
            // A link lights up with the trace; the line from a pin to its port with the pin.
            register(g, c.key.startsWith("link:") ? `link:${u.key}:${c.key.slice(5)}` : `pin:${u.key}:${c.key.slice(5)}`);
            const d = pathOf(c.points, c.jumps);
            el("path", { d, class: "dwdm-link-hit" }, g);
            el("path", { d, class: "dwdm-link" + c.cls }, g);
            el("title", {}, g).textContent = c.title;
            g.addEventListener("click", (event) => (event.stopPropagation(), select(c.key.startsWith("link:") ? `link:${u.key}:${c.key.slice(5)}` : `pin:${u.key}:${c.key.slice(5)}`)));
          }
          for (const blk of u.geo.blocks) {
            for (const p of [...blk.ins, ...blk.outs, ...blk.digital]) {
              const key = `pin:${u.key}:${p.id}`;
              const c = el("circle", { cx: p.x, cy: p.y, r: 5 * (blk.k || 1), class: "dwdm-pin" + (p.digital ? " dwdm-digital" : "") }, pinLayer);
              el("title", {}, c).textContent = p.name;
              register(c, key);
              pinNodes.set(c, { unit: u, pin: p, key });
              c.addEventListener("click", (event) => (event.stopPropagation(), dragged ? null : select(key)));
            }
          }
        }
        for (const item of u.items) {
          if (item.unit) drawUnit(item.unit);
          else {
            const bay = item.bay;
            const g = el("g", { class: "dwdm-bay" }, node);
            register(g, bay.key);
            el("rect", { x: bay.x, y: bay.y, width: bay.w, height: bay.h, rx: 4, class: "dwdm-bay-box" }, g);
            text(g, bay.x + bay.w / 2, bay.y + bay.h / 2, bay.name, "dwdm-unit-small", "middle");
            el("title", {}, g).textContent = `${bay.name}: empty bay${can.add_module ? ", click to install a module" : ""}`;
            g.addEventListener("click", (event) => (event.stopPropagation(), select(bay.key)));
          }
        }
      };
      pinNodes = new Map();
      padNodes = new Map();
      for (const g of geo.roots) if (g.w !== undefined) drawGroup(g);
      // A device in no group drawn (the service viewer's).
      for (const d of model.units.values()) if (d.kind === "device" && !model.groups.has(d.group)) drawUnit(d);
      enableDrag();

      closeCableMenu();
      const labelled = new Set(); // the cables with their label drawn: one each
      const labelLayer = el("g", {}, svg); // over the lines
      for (const e of edges) {
        const g = el("g", { class: `dwdm-edge dwdm-edge-${e.kind}` }, edgeLayer);
        // A backplane join lights up with the pins it joins.
        register(g, ...e.members, e.id, ...(e.kind === "join" ? [e.a.key, e.b.key] : []));
        const d = pathOf(e.points, e.jumps);
        el("path", { d, class: "dwdm-link-hit" }, g);
        el("path", { d, class: "dwdm-link dwdm-" + e.kind + e.cls }, g);
        if (e.members.length > 1) {
          const mid = e.points[Math.floor(e.points.length / 2)];
          text(g, mid.x + 4 * TEXT, mid.y - 7 * TEXT, `×${e.members.length}`, "dwdm-count");
        }
        el("title", {}, g).textContent = edgeTitle(e);
        g.addEventListener("click", (event) => (event.stopPropagation(), select(e.members.length === 1 ? e.members[0] : e.id, e)));
        if (e.kind === "cable") drawCableLabel(labelLayer, e, labelled);
        for (const end of [e.a, e.b]) {
          if (end.kind !== "external" || end.drawn) continue;
          end.drawn = true;
          const x = end.external;
          const label = externalLabel(x);
          const node = x.url ? link(edgeLayer, x.url, label) : el("g", {}, edgeLayer);
          const lx = end.x + end.nx * 6 * TEXT, ly = end.y + end.ny * 6 * TEXT;
          const t = text(node, lx, ly, label, "dwdm-external", end.nx < 0 || end.ny > 0 ? "end" : "start");
          if (end.ny) t.setAttribute("transform", `rotate(-90 ${lx} ${ly})`);
          register(node, x.key);
        }
      }
      svg.addEventListener("click", () => select(null));
      svg.addEventListener("dblclick", (event) => {
        const key = event.target.dataset && event.target.dataset.unit;
        const u = key && model.units.get(key);
        if (!u) return;
        focusOn(key);
      });
      if (state.selected) for (const n of elementsByKey.get(state.selected) || []) n.classList.add("dwdm-selected");
      markPicked();
      if (!view.cam) view.fit();
      drawMinimap(); // and the view
    }

    /*
     * A block's name, type and pin names. A block turned with its unit has its header where its
     * top went; on a quarter turn the text runs up the page (as on a turned schematic symbol), so
     * pins a row apart keep their names apart.
     */
    function blockText(g, blk) {
      const up = (x, y, s, cls, anchor) => text(g, x, y, s, cls, anchor).setAttribute("transform", `rotate(-90 ${x} ${y})`);
      const top = blk.top0 ?? blk.top;
      const head = blk.head || "top";
      if (head === "top" || head === "bottom") {
        const y = head === "top" ? blk.y + top : blk.y + blk.h - top - HEADER_BAND;
        text(g, blk.x + 10, y + 13, blk.name, "dwdm-block-name");
        text(g, blk.x + 10, y + 27, blk.type, "dwdm-block-type");
      } else {
        // Glyphs sit left of a turned baseline: name 4–13 and type 18–27 from the header's outer edge.
        const x = head === "right" ? (k) => blk.x + blk.w - top - k + 9 : (k) => blk.x + top + k;
        up(x(13), blk.y + blk.h - 10, blk.name, "dwdm-block-name", "start");
        up(x(27), blk.y + blk.h - 10, blk.type, "dwdm-block-type", "start");
      }
      const quarter = head === "left" || head === "right";
      for (const p of [...blk.ins, ...blk.outs, ...blk.digital]) {
        if (!quarter) optical.pinLabel(g, p);
        else if (p.side === "top") up(p.x + 4, p.y + 10, p.name, "dwdm-pin-name", "end");
        else if (p.side === "bottom") up(p.x + 4, p.y - 10, p.name, "dwdm-pin-name", "start");
        else if (p.side === "left") up(p.x + 20, p.y, p.name, "dwdm-pin-name", "middle");
        else up(p.x - 12, p.y, p.name, "dwdm-pin-name", "middle");
      }
    }

    /*
     * Dragging from one pin of a switching block to another sets a cross-connect on that unit,
     * through the REST API, so the plugin's rules check it and their message is shown.
     */
    let drag = null;
    const can = config.can || {};
    const canDrag = Boolean(config.optical_cross_connects_api || config.digital_cross_connects_api || can.add_cable);
    // What a drag starts from or ends on: a pin (for a cross-connect) or a component's pad (for a cable).
    const dragTarget = (node) => {
      if (!node) return null;
      if (pinNodes.has(node)) return { pin: pinNodes.get(node) };
      const pad = node.closest && node.closest(".dwdm-pad");
      return pad && padNodes.has(pad) ? { row: padNodes.get(pad) } : null;
    };
    const dragPoint = (from) => (from.pin ? from.pin.pin : { x: from.row.pad.x + from.row.pad.w / 2, y: from.row.pad.y + from.row.pad.h / 2 });
    const point = (event) => view.point(event);

    /*
     * Where a unit is drawn: a device on the page, a module from its parent's box corner. The
     * view keeps a module's place from the corner of its parent not turned (`toOwn`): `keep`.
     */
    const parentOf = (u) => u.kind === "module" && model.units.get(u.parent);
    function drawnPlace(u) {
      const parent = parentOf(u);
      return parent ? { x: u.x - parent.box.x, y: u.y - parent.box.y } : { x: u.x, y: u.y };
    }
    // `frame`: the parent's as it was when the drag began, which `at` is from.
    function keep(u, at, frame = parentOf(u) && parentOf(u).frame) {
      const own = frame ? toOwn(frame, { x: at.x, y: at.y, w: u.w, h: u.h }) : at;
      return { x: Math.round(own.x), y: Math.round(own.y) };
    }
    const placeOf = (u) => keep(u, drawnPlace(u));

    function changed() {
      dirty = true;
      draw();
      showButtons();
    }
    // A box dragged: drawn once a frame, where the pointer is by then, however many moves came.
    let frame = null;
    function changedSoon() {
      frame ||= requestAnimationFrame(() => {
        frame = null;
        changed();
      });
    }

    /*
     * Called on each drawing. A drag from a pin of a switch to another sets a cross-connect; from a
     * port's pad to another, a cable; a unit's box or name moves the unit.
     */
    function enableDrag() {
      svg.addEventListener("pointerdown", (event) => {
        // The middle button, or Space held, always moves the view.
        if (view.pans(event)) return startPan(event);
        if (event.button !== 0) return;
        const from = dragTarget(event.target);
        if (from && canDrag && !(from.row && !can.add_cable)) {
          drag = { from, start: point(event), line: null };
        } else if (event.target.dataset && event.target.dataset.unit) {
          const unit = model.units.get(event.target.dataset.unit);
          // A picked box moves with the others picked.
          const keys = picked.has(unit.key) ? [...picked] : [unit.key];
          const group = keys.map((k) => model.units.get(k)).filter((u) => u && model.drawn(u) && u.x !== undefined && !u.caged).map((u) => ({ u, origin: drawnPlace(u), corner: { x: u.box.x, y: u.box.y }, frame: parentOf(u) && parentOf(u).frame }));
          // The devices whose modules move stay still: their cells shrink round what is in them.
          const hold = new Map();
          for (const { u } of group) {
            let top = u;
            while (top.kind === "module" && model.units.get(top.parent)) top = model.units.get(top.parent);
            if (top !== u && !group.some((it) => it.u === top) && top.anchor) {
              hold.set(top.key, { x: top.x + top.anchor.x, y: top.y + top.anchor.y, from: { x: top.x, y: top.y } });
            }
          }
          drag = { unit, group, hold, start: point(event), moved: false };
        } else return startPan(event); // anything else: the view moves, a click still selects
        dragged = false;
        event.preventDefault();
      });
    }

    function startPan(event) {
      dragged = false;
      view.pan(event);
    }

    // Once for the page, on the window, so a click on a pin still reaches the pin.
    window.addEventListener("pointermove", (event) => {
      if (!drag || !svg) return;
      const here = point(event);
      const far = Math.hypot(here.x - drag.start.x, here.y - drag.start.y) >= 5;
      if (drag.unit) {
        if (!far && !drag.moved) return;
        if (!drag.moved) remember();
        drag.moved = true;
        // The box held snaps its corner to the grid; the others picked move as much.
        const lead = drag.group.find((it) => it.u === drag.unit) || drag.group[0];
        let dx = here.x - drag.start.x, dy = here.y - drag.start.y;
        if (lead) {
          dx = Math.round((lead.corner.x + dx) / GRID) * GRID - lead.corner.x;
          dy = Math.round((lead.corner.y + dy) / GRID) * GRID - lead.corner.y;
        }
        for (const { u, origin, frame } of drag.group) {
          const was = state.view.get(u.key) || {};
          state.view.set(u.key, { ...was, ...keep(u, { x: origin.x + dx, y: origin.y + dy }, frame) });
        }
        changedSoon();
        return;
      }
      if (drag.cables) {
        // A cable's label held: the line passes through where it is, on the grid.
        if (!far && !drag.moved) return;
        if (!drag.moved) (remember(), closeCableMenu());
        drag.moved = true;
        const at = { x: Math.round(here.x / GRID) * GRID, y: Math.round(here.y / GRID) * GRID };
        for (const k of drag.cables) state.view.set(k, at);
        changedSoon();
        return;
      }
      if (!drag.line && !far) return;
      drag.line ||= el("path", { class: "dwdm-drag" }, svg);
      const start = dragPoint(drag.from);
      drag.line.setAttribute("d", `M${start.x},${start.y} L${here.x},${here.y}`);
    });
    window.addEventListener("pointerup", (event) => {
      if (!drag) return;
      // The last move drawn while its devices are still held.
      if ((drag.unit || drag.cables) && frame) {
        cancelAnimationFrame(frame);
        frame = null;
        changed();
      }
      const current = drag;
      drag = null;
      if (current.cables) {
        if (current.moved) {
          dragged = true;
          setTimeout(() => (dragged = false));
        }
        return;
      }
      if (current.unit) {
        if (current.moved) {
          dragged = true;
          setTimeout(() => (dragged = false));
          // The modules moved in those parents kept where they are drawn (a module dropped
          // where it does not fit went where it does), so picking one up again moves nothing.
          const parents = new Set(current.group.map(({ u }) => u.parent).filter(Boolean));
          for (const u of model.units.values()) {
            if (parents.has(u.parent) && moved(state.view, u.key) && model.drawn(u)) state.view.set(u.key, { ...state.view.get(u.key), ...placeOf(u) });
          }
        }
        return;
      }
      const { from, line } = current;
      if (!line) return;
      line.remove();
      dragged = true;
      setTimeout(() => (dragged = false));
      const to = dragTarget(document.elementFromPoint(event.clientX, event.clientY));
      if (!to) return;
      if (from.pin && to.pin && to.pin !== from.pin) createCrossConnect(from.pin, to.pin);
      else if (from.row && to.row && to.row.component !== from.row.component) createCable(from.row.component, to.row.component);
      else status.textContent = "Drag from a pin to a pin of the same switch, or from a port to a port.";
    });

    /*
     * Several boxes picked with Shift-, Ctrl- or ⌘-click, all in the same place (on the page, or
     * in the same parent): aligned left, centred or right, spread evenly, or dragged together.
     */
    const frameOf = (u) => (u.kind === "module" ? u.parent : "");

    function clickUnit(event, key) {
      event.stopPropagation();
      if (dragged) return;
      if (event.shiftKey || event.ctrlKey || event.metaKey) pick(key);
      else select(key);
    }

    function pick(key) {
      const u = model.units.get(key);
      const set = new Set(picked.size ? picked : state.selected && model.units.has(state.selected) ? [state.selected] : []);
      const first = set.size ? model.units.get([...set][0]) : null;
      if (first && frameOf(first) !== frameOf(u)) {
        set.clear();
        status.textContent = "Boxes are picked together with others in the same place: on the page, or in the same parent.";
      }
      if (set.has(key)) set.delete(key);
      else set.add(key);
      if (set.size < 2) {
        select(set.size ? [...set][0] : null);
        return;
      }
      select(null);
      picked = set;
      markPicked();
      showPicked();
    }

    function markPicked() {
      if (!svg) return;
      svg.querySelectorAll(".dwdm-picked").forEach((n) => n.classList.remove("dwdm-picked"));
      for (const key of picked) for (const n of elementsByKey.get(key) || []) n.classList.add("dwdm-picked");
    }

    function showPicked() {
      const units = [...picked].map((k) => model.units.get(k)).filter(Boolean);
      const body = Object.assign(document.createElement("div"), { className: "card-body" });
      const head = Object.assign(document.createElement("h5"), { className: "card-title", textContent: `${units.length} boxes picked` });
      const names = Object.assign(document.createElement("div"), { className: "small text-secondary", textContent: units.map((u) => u.name).sort(natural).join(", ") });
      body.append(head, names);
      for (const [how, label] of [["left", "⇤ Align left"], ["center", "↔ Center"], ["right", "⇥ Align right"], ["top", "⤒ Align top"], ["middle", "↕ Middle"], ["bottom", "⤓ Align bottom"], ["vertical", "Distribute vertically"], ["horizontal", "Distribute horizontally"]]) {
        body.append(button(label, "btn-outline-secondary", () => arrange(how)));
      }
      body.append(Object.assign(document.createElement("div"), {
        className: "small text-secondary mt-2", textContent: "Shift-click a box to add or remove it; drag one to move them all; Esc or a click elsewhere lets them go.",
      }));
      panel.classList.remove("d-none");
      panel.replaceChildren(body);
    }

    /*
     * Aligning the picked boxes within their bounding box (left edges, centres or right edges;
     * top edges, middles or bottom edges) by the boxes themselves, pads aside; or spreading them
     * evenly between the first and the last, pads included, at least GAP apart.
     */
    function arrange(how) {
      const boxes = [...picked].map((k) => model.units.get(k)).filter((u) => u && model.drawn(u) && u.x !== undefined && !u.caged).map((u) => ({
        u, ...drawnPlace(u), w: u.w, h: u.h, // the drawing, pads included
        dx: u.box.x - u.x, dy: u.box.y - u.y, bw: u.box.w, bh: u.box.h, // the box in it
      }));
      if (boxes.length < 2) return;
      remember();
      // Lined up by the boxes themselves; spread by their drawings, pads included.
      const spread = optical.SPREADS.includes(how);
      const shapes = boxes.map((b) => (spread ? { b, x: b.x, y: b.y, w: b.w, h: b.h } : { b, x: b.x + b.dx, y: b.y + b.dy, w: b.bw, h: b.bh }));
      for (const s of optical.arrange(shapes, how, GAP)) Object.assign(s.b, { x: s.x - (spread ? 0 : s.b.dx), y: s.y - (spread ? 0 : s.b.dy) });
      for (const b of boxes) {
        const was = state.view.get(b.u.key) || {};
        state.view.set(b.u.key, { ...was, ...keep(b.u, b) });
      }
      changed();
    }


    /*
     * Turning and mirroring a unit, from the panel on the right, as one rigid piece: a quarter
     * turn on the screen, or a mirror about its own upright axis; it keeps its corner. Its modules
     * go round with it: the view keeps their places and turns within it.
     */
    function turnUnit(u, how) {
      remember();
      const was = state.view.get(u.key) || {};
      const at = moved(state.view, u.key) ? { x: was.x, y: was.y } : placeOf(u);
      const screen = how === "mirror" ? compose(compose(u.turn, { r: 0, m: true }), inverse(u.turn)) : { r: how === "left" ? 270 : 90, m: false };
      const parent = u.kind === "module" && model.units.get(u.parent);
      const own = compose(inverse(parent ? parent.turn : IDENTITY), compose(screen, u.turn));
      state.view.set(u.key, { ...at, r: own.r, m: own.m });
      changed();
    }

    /*
     * The view, for everyone: saved with every unit drawn where it is and the open boxes; Discard
     * goes back to the saved one; Auto layout forgets where units were put; Reset deletes it.
     */
    /*
     * Undo: the view (where units are, how they are turned, which are open) is kept before each
     * change and put back one step at a time.
     */
    function remember() {
      history.push({ view: new Map([...state.view].map(([k, v]) => [k, { ...v }])), expanded: new Set(state.expanded), dirty, auto });
      if (history.length > 100) history.shift();
    }

    function undo() {
      const last = history.pop();
      if (!last) return;
      const reopen = last.expanded.size !== state.expanded.size || [...last.expanded].some((k) => !state.expanded.has(k));
      state.view = last.view;
      state.expanded = last.expanded;
      dirty = last.dirty;
      auto = last.auto;
      if (reopen) {
        writeState(state);
        load();
      } else {
        draw();
        showButtons();
      }
    }

    document.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && event.key.toLowerCase() === "z" && !event.target.closest("input, textarea, select, [contenteditable]")) {
        if (!history.length) return;
        event.preventDefault();
        undo();
      }
    });

    function showButtons() {
      const toggle = (name, show) => buttons[name] && buttons[name].classList.toggle("d-none", !show);
      toggle("undo", history.length > 0);
      // A view not saved yet can be saved as it is (the automatic arrangement of these filters).
      // One whose filters were changed can be saved with them, or as another view.
      const refiltered = Boolean(saved && saved.refiltered);
      toggle("save", Boolean(model) && (saved ? (dirty || refiltered) && can.change_layout : can.add_layout));
      toggle("save-as", Boolean(model) && refiltered && can.add_layout);
      toggle("discard", (dirty || refiltered) && Boolean(config.layouts_api));
      toggle("auto", Boolean(model));
      toggle("reset", !dirty && !refiltered && Boolean(saved) && can.delete_layout);
    }

    async function saveView(asNew) {
      const positions = {};
      // The units the filters leave out stay where the view has them.
      for (const [key, at] of state.view) {
        if (everyUnit.has(key) && !model.units.has(key) && moved(state.view, key)) positions[key] = [at.x, at.y, at.r || 0, Boolean(at.m)];
      }
      for (const u of model.units.values()) {
        // A module in a cage is where its cage is.
        if (!model.drawn(u) || u.x === undefined || u.caged) continue;
        const at = placeOf(u);
        positions[u.key] = [at.x, at.y, u.own.r, u.own.m]; // a module's turn within its parent
      }
      for (const [key, by] of cornerShifts(model, state.view)) {
        if (!positions[key]) continue;
        positions[key][0] -= by.x;
        positions[key][1] -= by.y;
      }
      // The cables people moved, of those this view draws.
      for (const c of model.data.cables) {
        const at = state.view.get(`cable:${c.id}`);
        if (at) positions[`cable:${c.id}`] = [Math.round(at.x), Math.round(at.y)];
      }
      const body = { positions, expanded: [...state.expanded].sort(natural) };
      try {
        if (saved && !asNew) {
          await common.send(`${config.layouts_api}${saved.id}/`, "PATCH", { ...body, filters: model.data.view_filters || {} });
          dirty = false;
          viewLoaded = false;
          load();
          return;
        }
        // A new view: this scope and these filters, under a name people pick it by.
        const filtered = Object.keys(model.data.view_filters || {}).length > 0;
        const name = window.prompt("Name of the view (it keeps the scope, the filters and the arrangement)",
          `${model.data.scope.name}${filtered ? " (filtered)" : ""}`);
        if (!name || !name.trim()) return;
        const view = await common.send(config.layouts_api, "POST", {
          ...body, name: name.trim(), [model.data.scope.kind]: model.data.scope.id, filters: model.data.view_filters || {},
        });
        dirty = false;
        const params = new URLSearchParams(window.location.search);
        params.set("view", view.id);
        window.location.search = params.toString(); // the page's picker lists it, chosen
      } catch (error) {
        status.textContent = `View not saved: ${error.message}`;
      }
    }

    // The saved views: choosing one opens its scope and filters. The form's Show sends it with the
    // filters, which then apply to it.
    const picker = document.getElementById("id_view");
    if (picker) {
      const current = picker.value;
      picker.addEventListener("change", async () => {
        if (!picker.value || picker.value === current) return;
        try {
          const view = await common.send(`${config.layouts_api}${picker.value}/`, "GET");
          window.location.href = view.display_url;
        } catch (error) {
          status.textContent = `Could not open the view: ${error.message}`;
        }
      });
    }

    const on = (name, handler) => buttons[name] && buttons[name].addEventListener("click", handler);
    on("save", () => saveView(false));
    on("save-as", () => saveView(true));
    on("undo", undo);
    on("discard", () => {
      if (saved && saved.refiltered) {
        window.location.href = saved.url;
        return;
      }
      history.length = 0;
      dirty = false;
      viewLoaded = false;
      if (saved) state.expanded = new Set(saved.expanded);
      writeState(state);
      load();
    });
    on("auto", () => {
      remember();
      state.view = new Map();
      dirty = true;
      load();
    });
    on("reset", async () => {
      if (!window.confirm(`Delete the saved view “${saved.name}”, for everyone, and go back to the automatic one?`)) return;
      try {
        await common.send(`${config.layouts_api}${saved.id}/`, "DELETE");
        dirty = false;
        window.location.reload(); // the page's picker no longer lists it
      } catch (error) {
        status.textContent = `View not reset: ${error.message}`;
      }
    });

    /* The block a pin is on, as the unit's hardware describes it (with its type). */
    function blockOf(end) {
      const h = model.hardware.get(end.unit.key);
      return h && h.blocks.find((b) => b.id === end.pin.block);
    }

    async function createCrossConnect(a, b) {
      const block = blockOf(a);
      const unitField = a.unit.kind === "device" ? { device: a.unit.id } : { module: a.unit.id };
      const fail = (message) => (status.textContent = message);
      if (!block || a.unit !== b.unit || blockOf(b) !== block) return fail("A cross-connect joins two pins of the same switch.");
      let url, body;
      if (block.type === "wss" || block.type === "oxc") {
        // An optical cross-connect belongs to the spectrum services that use it: it is created with them.
        if (!config.optical_cross_connects_api) return fail("An optical cross-connect comes with its spectrum service: add it from the service.");
        const [source, target] = a.pin.direction === "in" ? [a.pin, b.pin] : [b.pin, a.pin];
        body = { ...unitField, source_pin: source.id, target_pin: target.id };
        if (block.type === "wss") {
          const answer = window.prompt(`Frequency slot from ${source.name} to ${target.name}, in THz: start-end`, "193.075-193.125");
          if (!answer) return;
          // People type THz; the API takes whole MHz.
          const [start, end] = answer.split("-").map((v) => Math.round(parseFloat(v.trim()) * 1e6));
          Object.assign(body, { frequency_start: start, frequency_end: end });
        }
        url = config.optical_cross_connects_api;
      } else if (block.type === "odu-switch") {
        // Between two ports of the switch: the interfaces of the transceivers on them.
        if (!config.digital_cross_connects_api) return fail("You may not add digital cross-connects.");
        const [ia, iz] = [a.pin.interfaces || [], b.pin.interfaces || []];
        if (ia.length !== 1 || iz.length !== 1) return fail("Each port needs one transceiver installed (a pluggable in its bay).");
        const answer = window.prompt(
          `Tributary slots of 1.25G on ${a.pin.name} → on ${b.pin.name}: empty for a client's whole signal, for example "→ 1-80" (a 100GE)`, "→ 1-80",
        );
        if (answer === null) return;
        const [mine, theirs] = answer.split(/→|->/).map((part) => (part && part.trim() ? parseSlots(part) : []));
        body = { a_interface: ia[0], a_tributary_slots: mine, z_interface: iz[0], z_tributary_slots: theirs || [] };
        url = config.digital_cross_connects_api;
      } else {
        return fail("Cross-connects are set on a WSS, an OXC or an ODU switch.");
      }
      try {
        await common.send(url, "POST", body);
        load();
      } catch (error) {
        fail(`Not added: ${error.message}`);
      }
    }

    /* A cable between two components, through NetBox's API: its rules apply, its message is shown. */
    async function createCable(a, b) {
      const end = (c) => [{ object_type: c.kind, object_id: c.id }];
      try {
        await common.send(config.cables_api, "POST", { a_terminations: end(a), b_terminations: end(b), status: "connected" });
        load();
      } catch (error) {
        status.textContent = `Cable not added: ${error.message}`;
      }
    }

    async function remove(url, what) {
      if (!window.confirm(`Delete ${what}?`)) return;
      try {
        await common.send(url, "DELETE");
        select(null);
        load();
      } catch (error) {
        status.textContent = `Not deleted: ${error.message}`;
      }
    }

    function button(label, cls, onClick) {
      const b = Object.assign(document.createElement("button"), { type: "button", className: `btn btn-sm ${cls} mt-2 ms-1`, textContent: label });
      b.addEventListener("click", onClick);
      return b;
    }

    function linkButton(label, href) {
      return Object.assign(document.createElement("a"), { href, className: "btn btn-sm btn-outline-secondary mt-2 ms-1", textContent: label });
    }

    const here = () => `${window.location.pathname}${window.location.search}`;
    const withReturn = (url, params = {}) => `${url}?${new URLSearchParams({ ...params, return_url: here() })}`;

    function parseSlots(text) {
      const slots = [];
      for (const part of String(text || "").split(",")) {
        const [lo, hi] = part.split("-").map((v) => parseInt(v.trim(), 10));
        if (Number.isFinite(lo)) for (let n = lo; n <= (Number.isFinite(hi) ? hi : lo); n++) slots.push(n);
      }
      return slots;
    }

    /*
     * A cable's type and profile, on a label at the middle of its line (one label a cable, however
     * many lines it is drawn as). Click it to change them: through NetBox's API, so its rules
     * apply, and the page is drawn again, the light following a new profile. Taking a profile away
     * is NetBox's form's (its API does not take a blank profile).
     */
    function drawCableLabel(layer, e, labelled) {
      const cables = cablesOf(model, e);
      if (!cables.length || cables.every((c) => labelled.has(c.id))) return;
      cables.forEach((c) => labelled.add(c.id));
      const editable = cables.length === 1 && can.change_cable && Boolean(config.cable_profiles);
      const node = el("g", { class: `dwdm-cable-label${editable ? " dwdm-cable-label-editable" : ""}` }, layer);
      register(node, ...e.members);
      const keys = cables.map((c) => `cable:${c.id}`);
      const mid = e.waypoints.length ? e.waypoints[0] : midpoint(e.points);
      const pill = el("rect", { class: "dwdm-cable-pill" }, node);
      const label = text(node, mid.x, mid.y, "", "dwdm-cable-text", "middle");
      label.setAttribute("dominant-baseline", "central");
      const { type, profile } = cableTexts(cables);
      const part = (what, given) => (el("tspan", { class: given ? "" : "dwdm-cable-missing" }, label).textContent = what);
      part(type, cables.some((c) => c.type));
      el("tspan", { class: "dwdm-cable-dot" }, label).textContent = " · ";
      part(profile, cables.some((c) => c.profile));
      const box = label.getBBox();
      const h = box.height + 4;
      for (const [k, v] of Object.entries({ x: box.x - 8, y: box.y - 2, width: box.width + 16, height: h, rx: h / 2 })) pill.setAttribute(k, v);
      const move = e.waypoints.length ? "Drag it to move the line, double-click it to put the line back." : "Drag it to move the line.";
      el("title", {}, node).textContent = editable
        ? `Cable ${cables[0].label}: ${type}, ${profile}. Click to change its type or profile. ${move}`
        : `${cables.length} cables: ${type}, ${profile}. ${move}`;
      node.addEventListener("pointerdown", (event) => {
        event.stopPropagation();
        if (view.pans(event) || event.button !== 0) return;
        // Held and dragged, the line follows the label; let go without moving, it is a click.
        drag = { cables: keys, start: point(event), moved: false };
        dragged = false;
        event.preventDefault();
      });
      node.addEventListener("dblclick", (event) => {
        event.stopPropagation();
        closeCableMenu();
        if (!keys.some((k) => state.view.has(k))) return;
        // The line back on its automatic route.
        remember();
        for (const k of keys) state.view.delete(k);
        changed();
      });
      node.addEventListener("click", (event) => {
        event.stopPropagation();
        if (dragged || event.detail > 1) return;
        if (editable) openCableMenu(event, cables[0]);
        else select(e.id, e);
      });
    }

    /* The point halfway along a line. */
    function midpoint(points) {
      const step = (i) => Math.abs(points[i].x - points[i - 1].x) + Math.abs(points[i].y - points[i - 1].y);
      let left = 0;
      for (let i = 1; i < points.length; i++) left += step(i);
      left /= 2;
      for (let i = 1; i < points.length; i++) {
        const d = step(i);
        if (d >= left && d > 0) {
          const k = left / d;
          return { x: points[i - 1].x + (points[i].x - points[i - 1].x) * k, y: points[i - 1].y + (points[i].y - points[i - 1].y) * k };
        }
        left -= d;
      }
      return points[0];
    }

    /* The types and profiles to choose from, side by side, by the label clicked, over the canvas. */
    let cableMenu = null;
    function closeCableMenu() {
      if (cableMenu) cableMenu.remove();
      cableMenu = null;
    }
    function openCableMenu(event, cable) {
      closeCableMenu();
      const canvas = container.parentElement;
      const menu = Object.assign(document.createElement("div"), { className: "dropdown-menu show dwdm-cable-menu" });
      const column = (title, current, groups, none) => {
        const list = Object.assign(document.createElement("div"), { className: "dwdm-cable-menu-column" });
        const header = (textContent, cls = "") => list.append(Object.assign(document.createElement("h6"), { className: `dropdown-header ${cls}`, textContent }));
        const item = (value, label, action) => {
          const button = Object.assign(document.createElement("button"), {
            type: "button", className: `dropdown-item${value === current ? " active" : ""}`, textContent: label,
          });
          button.addEventListener("click", action);
          list.append(button);
        };
        header(title, "dwdm-cable-menu-title");
        item("", none.label, none.action);
        for (const group of groups) {
          header(group.group);
          for (const [value, label] of group.choices) item(value, label, () => setCable(cable, title.toLowerCase(), value, label));
        }
        menu.append(list);
      };
      column("Type", cable.type_value || "", config.cable_types, { label: "No type", action: () => setCable(cable, "type", null, "no type") });
      // NetBox's API takes no blank profile: its form does.
      column("Profile", cable.profile_value || "", config.cable_profiles, { label: "No profile…", action: () => (window.location.href = withReturn(`${cable.url}edit/`)) });
      canvas.append(menu);
      const r = canvas.getBoundingClientRect();
      const x = Math.min(event.clientX - r.left, r.width - menu.offsetWidth - 8);
      const y = Math.min(event.clientY - r.top, r.height - menu.offsetHeight - 8);
      Object.assign(menu.style, { left: `${Math.max(8, x)}px`, top: `${Math.max(8, y)}px` });
      cableMenu = menu;
      for (const active of menu.querySelectorAll(".active")) active.scrollIntoView({ block: "nearest" });
    }
    async function setCable(cable, field, value, label) {
      closeCableMenu();
      if ((value || "") === (cable[`${field}_value`] || "")) return;
      status.textContent = `Setting the ${field} of cable ${cable.label}…`;
      try {
        await common.send(`${config.cables_api}${cable.id}/`, "PATCH", { [field]: value });
      } catch (error) {
        status.textContent = `Cable ${cable.label} not changed: ${error.message}`;
        return;
      }
      await load();
      status.textContent = `Cable ${cable.label}: ${field} ${label}.`;
    }
    document.addEventListener("pointerdown", (event) => cableMenu && !cableMenu.contains(event.target) && closeCableMenu(), true);
    document.addEventListener("keydown", (event) => event.key === "Escape" && closeCableMenu());
    container.addEventListener("wheel", closeCableMenu, { passive: true });


    function edgeTitle(e) {
      const cables = e.members.filter((m) => m.startsWith("cable:"));
      if (e.kind === "cable") {
        const labels = cables.map((m) => model.data.cables.find((c) => `cable:${c.id}` === m)).filter(Boolean).map((c) => c.label);
        return `${cables.length > 1 ? `${cables.length} cables` : "Cable"}: ${labels.join(", ")}`;
      }
      if (e.kind === "xc") {
        const xc = crossConnect(e.members[0]);
        return xc ? `Cross-connect ${xc.label}` : "Cross-connect";
      }
      return { mapping: "Front ⇄ rear port mapping", surface: "Where the pin surfaces", link: "Internal link", join: "Bay connector" }[e.kind] || e.kind;
    }

    function crossConnect(key) {
      for (const h of model.data.hardware || []) for (const xc of h.cross_connects || []) if (xc.key === key) return xc;
      return null;
    }

    /*
     * The camera (`common.camera`): as on a whiteboard. Zoomed out, the text too small to read is
     * left out (`dwdm-far`), and each unit's name is drawn again at a size the screen can show.
     */
    const FAR = 0.6; // below it, the pads' text is too small to read
    const view = common.camera(container, {
      svg: () => svg,
      extent: () => extent,
      focus: () => state.selected && boundsOf(state.selected),
      onView(cam) {
        svg.classList.toggle("dwdm-far", cam.s < FAR);
        svg.classList.toggle("dwdm-very-far", cam.s < 0.25);
        if (shownScale === cam.s) return;
        // Each name about 13px on the screen, no wider than its box nor taller than its header;
        // left out where that would be too small to read.
        shownScale = cam.s;
        for (const far of farNames) {
          const size = Math.min(13 / cam.s, 0.7 * HEADER, Number(far.dataset.fit));
          far.style.fontSize = `${size}px`;
          far.style.display = size * cam.s < 7 ? "none" : "";
        }
      },
    });

    // Where a key is drawn: a unit's box, or what its nodes cover.
    function boundsOf(key) {
      const u = model && model.units.get(key);
      if (u && u.box && model.drawn(u)) return u.box;
      const boxes = (elementsByKey.get(key) || []).map((n) => n.getBBox()).filter((b) => b.width || b.height);
      if (!boxes.length) return null;
      const x = Math.min(...boxes.map((b) => b.x)), y = Math.min(...boxes.map((b) => b.y));
      return { x, y, w: Math.max(...boxes.map((b) => b.x + b.width)) - x, h: Math.max(...boxes.map((b) => b.y + b.height)) - y };
    }
    function focusOn(key) {
      const box = key && boundsOf(key);
      if (box) view.show(box, 1.5, 0.8);
    }

    // A click that ends a drag of a box does not select (nor follow a link).
    container.addEventListener("click", (event) => {
      if (!dragged) return;
      event.stopPropagation();
      event.preventDefault();
    }, true);

    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || (event.target.closest && event.target.closest("input, textarea, select, [contenteditable]"))) return;
      if (svg && (state.selected || picked.size)) select(null);
    });

    /* The map of the whole: the groups and devices. */
    function drawMinimap() {
      view.minimap((mini) => {
        const frames = (g) => {
          if (g.w === undefined) return;
          el("rect", { x: g.x, y: g.y, width: g.w, height: g.h, class: "dwdm-mini-group" }, mini);
          g.children.forEach(frames);
        };
        geo.roots.forEach(frames);
        for (const u of model.units.values()) {
          if (u.kind !== "device" || !u.box || !model.drawn(u)) continue;
          const r = el("rect", { x: u.box.x, y: u.box.y, width: u.box.w, height: u.box.h, class: "dwdm-mini-unit" }, mini);
          const hue = hueOf(u.hardware_type);
          if (hue !== null) r.style.setProperty("--dwdm-hue", hue);
        }
      });
    }

    /* The bar above the canvas: the scope and filters fold under it. */
    const filters = document.getElementById("dwdm-site-filters");
    document.querySelectorAll("[data-dwdm-filters]").forEach((button) =>
      button.addEventListener("click", () => {
        const open = filters.classList.toggle("d-none") === false;
        button.setAttribute("aria-expanded", String(open));
      })
    );
    document.querySelectorAll("[data-dwdm-close]").forEach((button) => button.addEventListener("click", () => select(null)));

    /* Selecting: the panel above the diagram, and the trace lit up. */
    const emptyPanel = () => panel.replaceChildren(); // the panel goes with nothing in it
    emptyPanel();
    let traceRequest = 0;
    function select(key, edge) {
      if (picked.size) {
        picked = new Set();
        markPicked();
      }
      state.selected = key;
      writeState(state);
      svg.classList.remove("dwdm-tracing");
      svg.querySelectorAll(".dwdm-on-path, .dwdm-selected").forEach((n) => n.classList.remove("dwdm-on-path", "dwdm-selected"));
      if (!key) {
        emptyPanel();
        return;
      }
      for (const n of elementsByKey.get(key) || []) n.classList.add("dwdm-selected");
      showPanel(key, edge);
      const query = traceQuery(key);
      if (!query) return;
      const request = ++traceRequest;
      fetch(`${config.trace_url}?${query}`, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then((r) => (r.ok ? r.json() : null))
        .then((result) => {
          if (!result || request !== traceRequest) return;
          lightUp(result);
          showStops(result.stops || []);
        });
    }

    /* What the URL asks to light up: a candidate route (signed, from the route finder), or the
       service named by the form, as `model:id`, the first one given. As the trace URL's query. */
    function serviceParam() {
      const params = new URLSearchParams(window.location.search);
      if (params.get("route")) return { route: params.get("route") };
      for (const name of SERVICES) if (params.get(name)) return { service: `${name}:${params.get(name)}` };
      return null;
    }

    function lightUp(result) {
      const keys = traceKeys(model, result);
      svg.classList.add("dwdm-tracing");
      for (const k of keys) for (const n of elementsByKey.get(k) || []) n.classList.add("dwdm-on-path");
      // A line lights up when any cable it stands for is on the path.
      svg.querySelectorAll(".dwdm-edge").forEach((n) => {
        if (n.dataset.keys.split(" ").some((k) => keys.has(k))) n.classList.add("dwdm-on-path");
      });
    }

    async function lightUpService(query) {
      const response = await fetch(`${config.trace_url}?${new URLSearchParams(query)}`, { credentials: "same-origin", headers: { Accept: "application/json" } });
      if (!response.ok) return;
      const result = await response.json();
      lightUp(result);
      const s = result.service;
      panel.classList.remove("d-none");
      const body = Object.assign(document.createElement("div"), { className: "card-body" });
      const head = Object.assign(document.createElement("h5"), { className: "card-title" });
      head.append(s.url ? Object.assign(document.createElement("a"), { href: s.url, textContent: s.name })
                        : Object.assign(document.createElement("span"), { textContent: s.name }));
      const badge = Object.assign(document.createElement("span"), {
        className: `badge ms-2 ${s.state === "complete" ? "text-bg-green" : "text-bg-red"}`, textContent: s.state === "complete" ? "Complete" : "Broken",
      });
      head.append(badge);
      body.append(Object.assign(document.createElement("div"), { className: "text-secondary small", textContent: s.kind }), head);
      if (s.issues.length) {
        const list = document.createElement("ul");
        list.className = "small mb-0";
        for (const issue of s.issues) list.append(Object.assign(document.createElement("li"), { textContent: issue }));
        body.append(list);
      }
      panel.replaceChildren(body);
    }

    function traceQuery(key) {
      if (key.startsWith("pin:")) {
        const [, kind, unitId, pin] = key.split(":");
        return new URLSearchParams({ unit: `${kind}:${unitId}`, pin }).toString();
      }
      if (model.components.has(key)) return new URLSearchParams({ component: key }).toString();
      if (key.startsWith("cable:")) {
        const cable = model.data.cables.find((c) => `cable:${c.id}` === key);
        const end = cable && [...cable.a, ...cable.b].find((t) => model.components.has(t.key));
        return end ? new URLSearchParams({ component: end.key }).toString() : null;
      }
      return null;
    }

    /*
     * What a port or pin carries: the spectrum claims on it (docs/design/spectrum-claims.md), read
     * from the plugin's API when the panel opens, one line per service and direction.
     */
    async function carries(dl, params) {
      if (!config.claims_api) return;
      const placeholder = Object.assign(document.createElement("dd"), { className: "col-7 text-secondary", textContent: "…" });
      dl.append(Object.assign(document.createElement("dt"), { className: "col-5", textContent: "Carries" }), placeholder);
      try {
        const response = await fetch(`${config.claims_api}?${new URLSearchParams({ ...params, brief: "false", limit: "100" })}`, {
          headers: { Accept: "application/json" }, credentials: "same-origin",
        });
        const data = await response.json();
        const thz = (mhz) => (mhz / 1e6).toFixed(6).replace(/0+$/, "").replace(/\.$/, "");
        const lines = (data.results || []).map((c) => `${c.spectrum_service.display} ${c.from_a ? "A→Z" : "Z→A"} ${thz(c.frequency_start)}–${thz(c.frequency_end)} THz`);
        placeholder.textContent = lines.length ? [...new Set(lines)].join("\n") : "No light";
        placeholder.style.whiteSpace = "pre-line";
      } catch (error) {
        placeholder.textContent = "Not read";
      }
    }

    function row(dl, label, value, url) {
      if (value === null || value === undefined || value === "") return;
      dl.append(Object.assign(document.createElement("dt"), { className: "col-5", textContent: label }));
      const dd = Object.assign(document.createElement("dd"), { className: "col-7" });
      if (url) dd.append(Object.assign(document.createElement("a"), { href: url, textContent: value }));
      else dd.textContent = value;
      dl.append(dd);
    }

    function showPanel(key, edge) {
      panel.classList.remove("d-none");
      panel.replaceChildren();
      const head = Object.assign(document.createElement("h5"), { className: "card-title" });
      const dl = Object.assign(document.createElement("dl"), { className: "row mb-0 small" });
      let url = null;
      const unit = model.units.get(key);
      const component = model.components.get(key);
      if (unit) {
        head.textContent = unit.name;
        url = unit.url;
        row(dl, unit.kind === "device" ? "Device type" : "Module type", unit.type && unit.type.name, unit.type && unit.type.url);
        row(dl, "Manufacturer", unit.manufacturer && unit.manufacturer.name);
        row(dl, "Role", unit.role && unit.role.name);
        row(dl, "Status", unit.status && unit.status.label);
        row(dl, "Tenant", unit.tenant && unit.tenant.name);
        row(dl, "Rack", unit.rack && unit.rack.name, unit.rack && unit.rack.url);
        row(dl, "Position", unit.position != null ? `U${unit.position}` : null);
        row(dl, "Virtual chassis", unit.virtual_chassis && `${unit.virtual_chassis.name} (${unit.vc_position ?? "–"})`, unit.virtual_chassis && unit.virtual_chassis.url);
        row(dl, "Serial", unit.serial);
        row(dl, "Tags", (unit.tags || []).join(", "));
        row(dl, "Components", String(unit.components.length));
      } else if (component) {
        const owner = model.units.get(component.unit);
        head.textContent = component.name;
        url = component.url;
        row(dl, "Kind", KINDS[component.kind]);
        row(dl, "Type", component.type);
        row(dl, "On", owner && owner.name, owner && owner.url);
        row(dl, "Positions", component.positions > 1 ? String(component.positions) : null);
        const cable = model.data.cables.find((c) => c.id === component.cable);
        row(dl, "Cable", cable && cable.label, cable && cable.url);
        const filter = { "dcim.frontport": "front_port_id", "dcim.rearport": "rear_port_id", "dcim.interface": "interface_id" }[component.kind];
        if (filter) carries(dl, { [filter]: component.id });
      } else if (key.startsWith("cable:") && !key.includes("|")) {
        const cable = model.data.cables.find((c) => `cable:${c.id}` === key);
        if (cable) {
          head.textContent = `Cable ${cable.label}`;
          url = cable.url;
          row(dl, "Status", cable.status.label);
          row(dl, "Type", cable.type);
          row(dl, "Profile", cable.profile);
          const ends = (list) => list.map((t) => (model.components.get(t.key) || {}).name || externalLabel(model.external.get(t.key) || {})).join(", ");
          row(dl, "A end", ends(cable.a));
          row(dl, "B end", ends(cable.b));
        }
      } else if (edge) {
        head.textContent = edgeTitle(edge);
        const list = document.createElement("ul");
        list.className = "small mb-0";
        for (const m of edge.members) {
          const cable = model.data.cables.find((c) => `cable:${c.id}` === m);
          const li = document.createElement("li");
          if (cable) li.append(Object.assign(document.createElement("a"), { href: cable.url, textContent: cable.label }));
          else li.textContent = m;
          list.append(li);
        }
        dl.append(list);
      } else if (key.startsWith("pin:") || key.startsWith("block:")) {
        const [kind, unitKind, unitId, id] = key.split(":");
        const h = model.hardware.get(`${unitKind}:${unitId}`);
        const item = h && (kind === "pin" ? h.pins : h.blocks).find((x) => String(x.id) === id);
        if (item) {
          head.textContent = item.name;
          url = item.url;
          row(dl, "On", (model.units.get(`${unitKind}:${unitId}`) || {}).name);
          if (kind === "pin") {
            if (item.digital) row(dl, "Port of", "an ODU block: drag to another port of a switch to cross-connect");
            else {
              row(dl, "Direction", item.direction);
              carries(dl, { [`installed_${unitKind}_id`]: unitId, type_pin_id: id });
            }
          } else row(dl, "Type", item.type_label);
        }
      } else if (key.startsWith("bay:")) {
        const bay = [...model.units.values()].flatMap((u) => u.bays).find((b) => b.key === key);
        head.textContent = bay ? `${bay.name} (empty)` : "Empty module bay";
        url = bay && bay.url;
      } else if (key.startsWith("xc:")) {
        const xc = crossConnect(key);
        if (xc) {
          head.textContent = `${xc.kind === "optical" ? "Optical" : "Digital"} cross-connect`;
          url = xc.url;
          row(dl, xc.kind === "optical" ? "Slot" : "Slots", xc.label);
        }
      }
      const body = Object.assign(document.createElement("div"), { className: "card-body" });
      body.append(head, dl);
      if (url) {
        const open = Object.assign(document.createElement("a"), { href: url, className: "btn btn-sm btn-outline-primary mt-2", textContent: "Open" });
        body.append(open);
      }
      if (unit) {
        const turn = document.createElement("span");
        turn.append(
          button("⟲ Turn left", "btn-outline-secondary", () => turnUnit(unit, "left")),
          button("⟳ Turn right", "btn-outline-secondary", () => turnUnit(unit, "right")),
          button("⇋ Mirror", "btn-outline-secondary", () => turnUnit(unit, "mirror")),
        );
        if (state.view.has(unit.key)) {
          turn.append(button("Back to automatic", "btn-outline-secondary", () => {
            remember();
            state.view.delete(unit.key);
            changed();
          }));
        }
        // A module in a cage turns with it, facing out.
        if (!unit.caged) body.append(turn);
        if (unit.kind === "module" && can.delete_module) {
          body.append(button("Remove module", "btn-outline-danger", () => remove(`${config.modules_api}${unit.id}/`, unit.name)));
        }
      }
      const cable = key.startsWith("cable:") && model.data.cables.find((c) => `cable:${c.id}` === key);
      if (cable) {
        if (can.change_cable) body.append(linkButton("Edit", withReturn(`${cable.url}edit/`)));
        if (can.delete_cable) body.append(button("Delete", "btn-outline-danger", () => remove(`${config.cables_api}${cable.id}/`, `cable ${cable.label}`)));
      }
      const bay = key.startsWith("bay:") && [...model.units.values()].flatMap((u) => u.bays).find((b) => b.key === key);
      if (bay && can.add_module) {
        const device = model.topDevice(bay.unit);
        body.append(linkButton("Install a module", withReturn(config.module_add_url, { device: device.split(":")[1], module_bay: bay.id })));
      }
      body.append(Object.assign(document.createElement("div"), { className: "dwdm-trace-stops small mt-2" }));
      panel.append(body);
    }

    function showStops(stops) {
      const box = panel.querySelector(".dwdm-trace-stops");
      if (!box || !stops.length) return;
      const reasons = { switch: "Stops at a switch with no cross-connect", "empty bay": "Stops at an empty bay", "not installed": "A component of the type is missing on the unit" };
      box.replaceChildren(Object.assign(document.createElement("div"), { className: "text-secondary", textContent: "Trace" }));
      const list = document.createElement("ul");
      list.className = "mb-0";
      for (const s of stops) list.append(Object.assign(document.createElement("li"), { textContent: reasons[s.reason] || s.reason }));
      box.append(list);
    }

    load();
  }

  function init() {
    document.querySelectorAll("[data-dwdm-site-diagram]").forEach(start);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})(typeof window !== "undefined" ? window : globalThis);

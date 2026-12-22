"""
Path computation prototype for netbox-dwdm (stress test only, not part of the plugin).

The installed pins and netbox_dwdm_optical_next() are the graph. The only choices are at switching
blocks (WSS, OXC): a new cross-connect from an `in` pin to an `out` pin of the same block. Every
other edge is deterministic, and the light goes everywhere the hardware sends it (splitters
broadcast), so a route is a set of new cross-connects, and what it costs in spectrum is everything
its light reaches.

Search: A* + Yen over the "contracted" graph whose vertices are the switch `in` pins the light
reaches whole (decisions), whose edges are "set a cross-connect here, then follow the light
deterministically until the next decisions". The heuristic is the number of inter-site cables
between a site and the goal's site (a lower bound on the cost). Each candidate is checked by a
full simulation of the light (both ways); the database is the last word.
"""

import heapq
import itertools
import math
from collections import defaultdict, deque
from dataclasses import dataclass, field

from django.db import connection

FLEX_ANCHOR, FLEX_CENTRE, FLEX_WIDTH = 193_100_000, 6_250, 12_500
INF = float("inf")
XC_COST = 1e-3       # per new cross-connect (tie-breaker)
INTRA_COST = 1e-6    # per cable inside a site


# Ranges: (lo, hi), None for unbounded, [lo, hi). EMPTY is None.

def inter(a, b):
    if a is None or b is None:
        return None
    lo = a[0] if b[0] is None else (b[0] if a[0] is None else max(a[0], b[0]))
    hi = a[1] if b[1] is None else (b[1] if a[1] is None else min(a[1], b[1]))
    if lo is not None and hi is not None and lo >= hi:
        return None
    return (lo, hi)


def overlaps(a, b):
    return inter(a, b) is not None


def contains(outer, inner):
    return inter(outer, inner) == inner


def pg_range(r):
    """A psycopg range (or None for SQL NULL) as our range; NULL means unbounded."""
    if r is None:
        return (None, None)
    if r.isempty:
        return None
    return (r.lower, r.upper)


def flex_slot(band):
    """The narrowest ITU-T G.694.1 flex-grid slot containing the band."""
    lo, hi = band
    m = max(1, -(-(hi - lo) // FLEX_WIDTH))
    while True:
        half = m * FLEX_WIDTH // 2
        # centre c with c - half <= lo and c + half >= hi, c = anchor + n * 6.25 GHz
        cmin, cmax = hi - half, lo + half
        n = -(-(cmin - FLEX_ANCHOR) // FLEX_CENTRE)
        c = FLEX_ANCHOR + n * FLEX_CENTRE
        if c <= cmax:
            return (c - half, c + half)
        m += 1


@dataclass(frozen=True)
class Row:
    id: int
    device_id: int | None
    module_id: int | None
    pin_id: int | None
    front_port_id: int | None
    position: int | None
    direction: str
    block_id: int | None
    block_type: str | None
    grid: str | None
    passband: tuple | None
    site_id: int | None
    layer: str | None

    @property
    def unit(self):
        return (self.device_id, self.module_id)

    @property
    def is_switch_in(self):
        return self.block_type in ("wss", "oxc") and self.direction == "in" and self.layer == "optical"


@dataclass(frozen=True)
class NewXC:
    """A cross-connect the route would set."""
    device_id: int | None
    module_id: int | None
    source_pin_id: int
    target_pin_id: int
    slot: tuple | None  # None on an OXC
    in_row: int
    out_row: int
    passes: tuple       # what of the band gets through
    gate: tuple = (None, None)  # what of any light gets through (passbands and slot)

    @property
    def unit(self):
        return (self.device_id, self.module_id)


@dataclass(frozen=True)
class Spec:
    a_port: int
    a_position: int
    z_port: int
    z_position: int
    band: tuple
    z_to_a: tuple | None = None

    @property
    def zband(self):
        return self.z_to_a or self.band


@dataclass
class Claim:
    row: int
    heading: str | None
    rng: tuple
    from_a: bool
    parent: int | None
    via_cable: int | None = None
    via_xc: int | None = None      # an existing cross-connect
    via_new: NewXC | None = None   # one the route sets
    svc: int | None = None         # another service's light (None: the one being routed)


@dataclass
class Light:
    claims: list
    conflict: str | None = None
    arrived: dict = field(default_factory=dict)  # from_a -> claim index
    crossed: set = field(default_factory=set)    # existing cross-connects crossed
    crossed_new: set = field(default_factory=set)
    others: int = 0                              # other services' claims the new cross-connects add
    stopped: set = field(default_factory=set)


class Net:
    """Read-only access to the installed graph, cached for one request."""

    def __init__(self, exclude_service=None):
        self.rows = {}
        self.next_cache = {}
        self.claims_cache = {}
        self.unit_xcs = {}
        self.block_outs = {}
        self.end_rows = {}
        self.cable_sites = None
        self.exclude_service = exclude_service
        self.queries = 0

    # -- loading -------------------------------------------------------------------------------

    def _q(self, sql, params=()):
        self.queries += 1
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()

    def load_rows(self, ids):
        missing = [i for i in set(ids) if i not in self.rows]
        if not missing:
            return
        for r in self._q(
            """
            SELECT r.id, r.device_id, r.module_id, r.pin_id, r.front_port_id, r.position, r.direction,
                   p.optical_block_id, b.block_type, b.grid, p.passband_start, p.passband_end,
                   COALESCE(d.site_id, md.site_id), p.layer
            FROM netbox_dwdm_deviceormoduleopticalpin r
            LEFT JOIN netbox_dwdm_deviceormoduletypeopticalpin p ON p.id = r.pin_id
            LEFT JOIN netbox_dwdm_opticalblock b ON b.id = p.optical_block_id
            LEFT JOIN dcim_device d ON d.id = r.device_id
            LEFT JOIN dcim_module m ON m.id = r.module_id
            LEFT JOIN dcim_device md ON md.id = m.device_id
            WHERE r.id = ANY(%s)
            """,
            [missing],
        ):
            pb = (r[10], r[11]) if r[10] is not None else (None, None)
            self.rows[r[0]] = Row(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], pb, r[12], r[13])
        missing = [i for i in missing if i not in self.claims_cache]
        for i in missing:
            self.claims_cache[i] = []
        for pin, lo, hi, svc, from_a, heading in self._q(
            "SELECT pin_id, frequency_start, frequency_end, spectrum_service_id, from_a, heading "
            "FROM netbox_dwdm_spectrumclaim WHERE pin_id = ANY(%s)", [missing]
        ):
            if svc != self.exclude_service:
                self.claims_cache[pin].append(((lo, hi), svc, from_a, heading or None))

    def row(self, i):
        if i not in self.rows:
            self.load_rows([i])
        return self.rows[i]

    def prefetch_next(self, keys):
        keys = [k for k in set(keys) if k not in self.next_cache]
        if not keys:
            return
        for k in keys:
            self.next_cache[k] = []
        result = self._q(
            """
            SELECT s.row_id, s.heading, n.next_row, n.next_heading, n.pass, n.via_cable, n.via_cross_connect
            FROM unnest(%s::bigint[], %s::text[]) AS s(row_id, heading),
                 LATERAL netbox_dwdm_optical_next(s.row_id, s.heading) AS n
            """,
            [[k[0] for k in keys], [k[1] for k in keys]],
        )
        for row_id, heading, nxt, nh, pss, cable, xc in result:
            self.next_cache[(row_id, heading)].append((nxt, nh, pg_range(pss), cable, xc))
        self.load_rows([r[2] for r in result])

    def nexts(self, row, heading):
        key = (row, heading)
        if key not in self.next_cache:
            self.prefetch_next([key])
        return self.next_cache[key]

    def xcs_of(self, unit):
        if unit not in self.unit_xcs:
            dev, mod = unit
            self.unit_xcs[unit] = [
                (i, s, t, (lo, hi) if lo is not None else (None, None), bt)
                for i, s, t, lo, hi, bt in self._q(
                    """
                    SELECT x.id, x.source_pin_id, x.target_pin_id, x.frequency_start, x.frequency_end, b.block_type
                    FROM netbox_dwdm_opticalcrossconnect x
                    JOIN netbox_dwdm_deviceormoduletypeopticalpin p ON p.id = x.source_pin_id
                    JOIN netbox_dwdm_opticalblock b ON b.id = p.optical_block_id
                    WHERE x.device_id IS NOT DISTINCT FROM %s AND x.module_id IS NOT DISTINCT FROM %s
                    """,
                    [dev, mod],
                )
            ]
        return self.unit_xcs[unit]

    def xc_kind(self, xc):
        if not hasattr(self, "_kinds"):
            self._kinds = {}
        if xc not in self._kinds:
            self._kinds[xc] = self._q(
                "SELECT b.block_type FROM netbox_dwdm_opticalcrossconnect x JOIN netbox_dwdm_deviceormoduletypeopticalpin p "
                "ON p.id = x.source_pin_id JOIN netbox_dwdm_opticalblock b ON b.id = p.optical_block_id WHERE x.id = %s", [xc]
            )[0][0]
        return self._kinds[xc]

    def outs_of(self, row):
        key = (row.unit, row.block_id)
        if key not in self.block_outs:
            dev, mod = row.unit
            result = self._q(
                """
                SELECT r.id FROM netbox_dwdm_deviceormoduleopticalpin r
                JOIN netbox_dwdm_deviceormoduletypeopticalpin p ON p.id = r.pin_id
                WHERE p.optical_block_id = %s AND p.direction = 'out' AND p.layer = 'optical'
                  AND r.device_id IS NOT DISTINCT FROM %s AND r.module_id IS NOT DISTINCT FROM %s
                ORDER BY r.id
                """,
                [row.block_id, dev, mod],
            )
            self.load_rows([r[0] for r in result])
            self.block_outs[key] = [self.rows[r[0]] for r in result]
        return self.block_outs[key]

    def end_row(self, port, position, kind):
        """The row where light enters at a service end (kind 'in') or leaves at the far end ('out')."""
        key = (port, position, kind)
        if key not in self.end_rows:
            result = self._q(
                "SELECT id FROM netbox_dwdm_deviceormoduleopticalpin WHERE front_port_id = %s AND position = %s "
                "AND direction IN (%s, 'bidi')",
                [port, position, kind],
            )
            self.end_rows[key] = result[0][0] if result else None
            if result:
                self.load_rows([result[0][0]])
        return self.end_rows[key]

    def port_site(self, port):
        return self._q("SELECT site_id FROM dcim_frontport fp JOIN dcim_device d ON d.id = fp.device_id "
                       "WHERE fp.id = %s", [port])[0][0]

    def site_graph(self):
        """Sites joined by cables: {site: {site}}. One query over NetBox's cached termination sites."""
        if self.cable_sites is None:
            self.cable_sites = defaultdict(set)
            for a, b in self._q(
                """
                SELECT DISTINCT a._site_id, b._site_id FROM dcim_cabletermination a
                JOIN dcim_cabletermination b ON b.cable_id = a.cable_id AND b.cable_end <> a.cable_end
                WHERE a._site_id IS NOT NULL AND b._site_id IS NOT NULL AND a._site_id <> b._site_id
                """
            ):
                self.cable_sites[a].add(b)
        return self.cable_sites

    def site_distance(self, goal_site):
        graph = self.site_graph()
        dist = {goal_site: 0}
        queue = deque([goal_site])
        while queue:
            s = queue.popleft()
            for t in graph.get(s, ()):
                if t not in dist:
                    dist[t] = dist[s] + 1
                    queue.append(t)
        return dist

    # -- what a switch can do ------------------------------------------------------------------

    def options(self, row, band):
        """The new cross-connects possible at a switch `in` row for this band (light arriving whole)."""
        if not row.is_switch_in:
            return []
        oxc = row.block_type == "oxc"
        slot = None if oxc else (band if row.grid != "itu-flex" else flex_slot(band))
        need = (None, None) if oxc else slot
        existing = self.xcs_of(row.unit)
        if any(s == row.pin_id and overlaps(r, need) for _, s, _, r, _ in existing):
            return []
        found = []
        for out in self.outs_of(row):
            if any(t == out.pin_id and overlaps(r, need) for _, _, t, r, _ in existing):
                continue
            if not oxc and not (contains(row.passband, slot) and contains(out.passband, slot)):
                continue
            passes = inter(inter(inter(band, row.passband), need), out.passband)
            if passes is None:
                continue
            gate = inter(inter(row.passband, need), out.passband)
            found.append(NewXC(row.device_id, row.module_id, row.pin_id, out.pin_id, slot, row.id, out.id, passes, gate))
        return found

    # -- the light -----------------------------------------------------------------------------

    def propagate(self, starts, new_xcs, spec, max_claims=200_000):
        """
        Follow light from `starts` (Claims, already placed) as the database would: through every
        edge, along existing cross-connects and the new ones, stopping at the far end's out row.
        Any overlap (with other services' claims or this light's own) is a conflict.
        """
        extra = defaultdict(list)
        for x in new_xcs:
            extra[x.in_row].append(x)
        def stop_of(c):
            if c.svc is None:
                return (spec.z_port, spec.z_position) if c.from_a else (spec.a_port, spec.a_position)
            ends = self.service_ends(c.svc)
            return ends[1] if c.from_a else ends[0]

        light = Light(claims=[])
        mine = defaultdict(list)

        def place(c):
            row = self.row(c.row)
            for rng, *_ in self.claims_cache.get(c.row, []):
                if overlaps(rng, c.rng):
                    light.conflict = f"other service on row {c.row} {rng}"
                    return False
            for rng in mine[c.row]:
                if overlaps(rng, c.rng):
                    light.conflict = f"own light twice on row {c.row}"
                    return False
            mine[c.row].append(c.rng)
            light.claims.append(c)
            if c.svc is not None:
                light.others += 1
            if (row.front_port_id, row.position) == stop_of(c) and (
                row.direction == "out" or (row.direction == "bidi" and c.heading == "out")
            ):
                if c.svc is None:
                    light.arrived.setdefault(c.from_a, []).append(len(light.claims) - 1)
                else:
                    light.stopped.add(len(light.claims) - 1)
            return True

        frontier = []
        self.load_rows([c.row for c in starts])
        for c in starts:
            if not place(c):
                return light
            frontier.append(len(light.claims) - 1)
        while frontier:
            if len(light.claims) > max_claims:
                light.conflict = "too much light"
                return light
            keys = []
            for i in frontier:
                c = light.claims[i]
                keys.append((c.row, c.heading if self.row(c.row).direction == "bidi" else None))
            self.prefetch_next(keys)
            new_frontier = []
            for i in frontier:
                c = light.claims[i]
                row = self.row(c.row)
                if (c.svc is None and i in light.arrived.get(c.from_a, ())) or i in light.stopped:
                    continue  # the light leaves at the far end
                heading = c.heading if row.direction == "bidi" else None
                steps = [(n, nh, pss, cable, xc, None) for n, nh, pss, cable, xc in self.nexts(c.row, heading)]
                if heading in (None, "in") and row.direction != "out":
                    steps += [(x.out_row, "out", x.gate, None, None, x) for x in extra.get(c.row, ())]
                for n, nh, pss, cable, xc, new in steps:
                    rng = inter(c.rng, pss)
                    if rng is None:
                        continue
                    nrow = self.row(n)
                    if xc is not None and c.svc is None:
                        light.crossed.add(xc)
                    if new is not None and c.svc is None:
                        light.crossed_new.add(new)
                    child = Claim(n, nh if nrow.direction == "bidi" else None, rng, c.from_a, i, cable, xc, new, c.svc)
                    if not place(child):
                        return light
                    new_frontier.append(len(light.claims) - 1)
            frontier = new_frontier
        return light

    def roots(self, spec, ways=(True, False)):
        found = []
        for from_a in ways:
            port, pos, band = (spec.a_port, spec.a_position, spec.band) if from_a else (spec.z_port, spec.z_position, spec.zband)
            row = self.end_row(port, pos, "in")
            if row is None:
                continue
            r = self.row(row)
            found.append(Claim(row, "in" if r.direction == "bidi" else None, band, from_a, None))
        return found

    def service_ends(self, svc):
        if not hasattr(self, "_ends"):
            self._ends = {}
        if svc not in self._ends:
            a, ap, z, zp = self._q("SELECT a_front_port_id, a_position, z_front_port_id, z_position "
                                   "FROM netbox_dwdm_opticalspectrumservice WHERE id = %s", [svc])[0]
            self._ends[svc] = ((a, ap), (z, zp))
        return self._ends[svc]

    def through_new(self, new_xcs):
        """Other services' light on the in pins of the new cross-connects: it goes through them too."""
        starts = []
        self.load_rows([x.in_row for x in new_xcs] + [x.out_row for x in new_xcs])
        for x in new_xcs:
            out = self.row(x.out_row)
            for rng, svc, from_a, heading in self.claims_cache.get(x.in_row, []):
                if heading == "out":
                    continue
                passes = inter(rng, x.gate)
                if passes is not None:
                    starts.append(Claim(x.out_row, "out" if out.direction == "bidi" else None, passes, from_a,
                                        None, via_new=x, svc=svc))
        return starts

    def simulate(self, spec, new_xcs, ways=(True, False)):
        return self.propagate(self.roots(spec, ways) + self.through_new(new_xcs), new_xcs, spec)

    # -- cost ----------------------------------------------------------------------------------

    def chain(self, light, index):
        """The claims from a root to this one."""
        out = []
        while index is not None:
            out.append(light.claims[index])
            index = light.claims[index].parent
        return out[::-1]

    def chain_cost(self, claims):
        cost, cables = 0.0, []
        for prev, c in zip(claims, claims[1:]):
            if c.via_cable is not None:
                if self.row(prev.row).site_id != self.row(c.row).site_id:
                    cost += 1
                    cables.append(c.via_cable)
                else:
                    cost += INTRA_COST
            if c.via_new is not None:
                cost += XC_COST
        return cost, cables


# -- policy: is a simulated light an acceptable service? ---------------------------------------

def verdict(net, spec, new_xcs, light, ways=(True, False), allow_wss_reuse=False):
    """None when the light is a complete service, else why not."""
    if light.conflict:
        return light.conflict
    for from_a in ways:
        band = spec.band if from_a else spec.zband
        arrivals = [i for i in light.arrived.get(from_a, []) if contains(light.claims[i].rng, band)]
        if not arrivals:
            return f"{'A→Z' if from_a else 'Z→A'} does not arrive whole"
    if set(new_xcs) - light.crossed_new:
        return "a new cross-connect is not on the light's way"
    by_source = defaultdict(list)
    for x in new_xcs:
        by_source[(x.unit, x.source_pin_id)].append(x)
    for xs in by_source.values():
        if any(overlaps(a.slot or (None, None), b.slot or (None, None)) for a, b in itertools.combinations(xs, 2)):
            return "two new cross-connects overlap on a source pin"
    by_target = defaultdict(list)
    for x in new_xcs:
        by_target[(x.unit, x.target_pin_id)].append(x)
    for xs in by_target.values():
        if any(overlaps(a.slot or (None, None), b.slot or (None, None)) for a, b in itertools.combinations(xs, 2)):
            return "two new cross-connects overlap on a target pin"
    if not allow_wss_reuse:
        for xc in chain_existing(net, spec, light, ways):
            if net.xc_kind(xc) == "wss":
                return f"the light arrives through another service's WSS slot (cross-connect {xc})"
    return None


def chain_existing(net, spec, light, ways=(True, False)):
    """The existing cross-connects on the chains by which each way arrives whole (to reuse)."""
    used = set()
    for from_a in ways:
        band = spec.band if from_a else spec.zband
        for i in light.arrived.get(from_a, []):
            if contains(light.claims[i].rng, band):
                used |= {c.via_xc for c in net.chain(light, i) if c.via_xc is not None}
    return used


def cost_of(net, spec, new_xcs, light, ways=(True, False)):
    """Inter-site cables of each way's arriving chain (+ intra-site, + per new cross-connect), and its cables."""
    total, cables = 0.0, {}
    for from_a in ways:
        band = spec.band if from_a else spec.zband
        best = None
        for i in light.arrived.get(from_a, []):
            if contains(light.claims[i].rng, band):
                chain = net.chain(light, i)
                c, cab = net.chain_cost(chain)
                c -= XC_COST * sum(1 for x in chain[1:] if x.via_new is not None)
                best = (c, cab) if best is None or c < best[0] else best
        total += best[0]
        cables[from_a] = best[1]
    return total + XC_COST * len(new_xcs), cables


# -- the engine: A* + Yen on the contracted graph ----------------------------------------------

@dataclass(frozen=True)
class Edge:
    head: object          # 'START' or a decision row id
    xc: NewXC | None
    tail: object          # a decision row id or 'GOAL'
    cost: float
    cables: tuple         # inter-site cables on the way


class Direction:
    """One way of a service: the contracted graph, explored lazily."""

    def __init__(self, net, spec, from_a, allow_wss_reuse=False, allowed_cables=None, exclude_sites=frozenset()):
        self.net, self.spec, self.from_a = net, spec, from_a
        self.exclude_sites = exclude_sites
        self.band = spec.band if from_a else spec.zband
        self.allow_wss_reuse = allow_wss_reuse
        self.allowed_cables = allowed_cables
        goal_port = spec.z_port if from_a else spec.a_port
        self.goal_site = net.port_site(goal_port)
        self.dist = net.site_distance(self.goal_site)
        self.edges_cache = {}
        self.expanded = 0

    def h(self, vertex):
        if vertex == "GOAL":
            return 0
        if vertex == "START":
            port = self.spec.a_port if self.from_a else self.spec.z_port
            return self.dist.get(self.net.port_site(port), INF)
        return self.dist.get(self.net.row(vertex).site_id, INF)

    def _segment(self, start_claim, head, xc):
        """Edges out of one choice: follow the light deterministically to the next decisions."""
        spec = self.spec
        light = self.net.propagate([start_claim], [], spec)
        if light.conflict:
            return []
        edges = []
        for i, c in enumerate(light.claims):
            if c.from_a != self.from_a:
                continue
            row = self.net.row(c.row)
            target = None
            if i in light.arrived.get(self.from_a, []) and contains(c.rng, self.band):
                target = "GOAL"
            elif row.is_switch_in and c.rng == self.band and c.heading in (None, "in"):
                if self.net.options(row, self.band):
                    target = c.row
            if target is None:
                continue
            chain = self.net.chain(light, i)
            if not self.allow_wss_reuse and any(
                c.via_xc is not None and self.net.xc_kind(c.via_xc) == "wss" for c in chain
            ):
                continue
            if self.exclude_sites and any(self.net.row(c.row).site_id in self.exclude_sites for c in chain):
                continue
            cost, cables = self.net.chain_cost(chain)
            if self.allowed_cables is not None and not set(cables) <= self.allowed_cables:
                continue
            edges.append(Edge(head, xc, target, cost + (XC_COST if xc else 0), tuple(cables)))
        return edges

    def edges(self, vertex):
        if vertex in self.edges_cache:
            return self.edges_cache[vertex]
        self.expanded += 1
        if vertex == "START":
            roots = self.net.roots(self.spec, ways=(self.from_a,))
            found = self._segment(roots[0], "START", None) if roots else []
        else:
            row = self.net.row(vertex)
            found = []
            for xc in self.net.options(row, self.band):
                out = self.net.row(xc.out_row)
                start = Claim(xc.out_row, "out" if out.direction == "bidi" else None, xc.passes, self.from_a, None,
                              via_new=xc)
                found += self._segment(start, vertex, xc)
        self.edges_cache[vertex] = found
        return found

    def astar(self, start, banned_edges=frozenset(), banned_vertices=frozenset()):
        counter = itertools.count()
        open_ = [(self.h(start), 0, 0.0, next(counter), 0.0, start, ())]
        best = {start: 0.0}
        while open_:
            _f, _depth, _g, _n, g, v, path = heapq.heappop(open_)
            if v == "GOAL":
                return list(path), g
            if g > best.get(v, INF):
                continue
            for e in self.edges(v):
                if e in banned_edges or e.tail in banned_vertices:
                    continue
                if e.tail != "GOAL" and any(p.head == e.tail for p in path):
                    continue
                ng = g + e.cost
                if ng < best.get(e.tail, INF) - 1e-12 or e.tail == "GOAL":
                    best[e.tail] = min(ng, best.get(e.tail, INF))
                    hv = self.h(e.tail)
                    if hv == INF:
                        continue
                    # Ordered by hops (the cost that matters, which h bounds); among equal hops the
                    # deeper first, so plateaus of equal paths are not swept; then the tie-breakers.
                    hops = math.floor(ng + 1e-9)
                    heapq.heappush(open_, (hops + hv, -hops, ng, next(counter), ng, e.tail, path + (e,)))
        return None, INF

    def yen(self, limit=50):
        """Loopless paths in cost order (lazy generator); at most `limit` produced."""
        first, cost = self.astar("START")
        if first is None:
            return
        shown = [first]
        yield first, cost
        candidates, seen = [], {tuple(first)}
        counter = itertools.count()
        while len(shown) < limit:
            last = shown[-1]
            for k in range(len(last)):
                spur = last[k].head
                root = last[:k]
                banned_edges = {p[k] for p in shown if p[:k] == root and len(p) > k}
                banned_vertices = {e.head for e in root}
                spur_path, _ = self.astar(spur, frozenset(banned_edges), frozenset(banned_vertices))
                if spur_path is None:
                    continue
                total = root + spur_path
                key = tuple(total)
                if key not in seen:
                    seen.add(key)
                    heapq.heappush(candidates, (sum(e.cost for e in total), next(counter), total))
            if not candidates:
                return
            c, _n, path = heapq.heappop(candidates)
            shown.append(path)
            yield path, c


@dataclass
class Route:
    new_xcs: list
    reused: set
    cost: float
    cables: dict
    light: Light


def routes(net, spec, k=3, symmetric=True, allow_wss_reuse=False, per_way=40, stats=None, exclude_sites=frozenset()):
    """
    Up to k routes for a spectrum service, best first, each checked by a full simulation of both
    ways. Symmetric: the Z→A way uses exactly the inter-site cables of the A→Z way.

    Lazy: A→Z paths come from Yen in cost order and stop as soon as no later one can beat the k-th
    route found (a pair costs at least its A→Z cost plus the cheapest Z→A).
    """
    found, seen = [], set()
    z_expanded = 0

    def valid_way(path, from_a):
        xs = [e.xc for e in path if e.xc]
        light = net.simulate(spec, xs, ways=(from_a,))
        return xs if verdict(net, spec, xs, light, ways=(from_a,), allow_wss_reuse=allow_wss_reuse) is None else None

    def add(xa, xz):
        new = sorted(set(xa) | set(xz), key=lambda x: (x.in_row, x.out_row))
        key = frozenset(new)
        if key in seen:
            return False
        seen.add(key)
        light = net.simulate(spec, new)
        if verdict(net, spec, new, light, allow_wss_reuse=allow_wss_reuse):
            return False
        cost, cables = cost_of(net, spec, new, light)
        found.append(Route(new, chain_existing(net, spec, light), cost, cables, light))
        found.sort(key=lambda r: r.cost)
        return True

    def kth():
        return found[k - 1].cost if len(found) >= k else INF

    a2z = Direction(net, spec, True, allow_wss_reuse, exclude_sites=exclude_sites)
    z_free = Direction(net, spec, False, allow_wss_reuse, exclude_sites=exclude_sites)
    _p, z_best = z_free.astar("START")          # the cheapest Z→A, a lower bound for every pair
    if z_best == INF:
        return []
    z_list, z_gen = [], (None if symmetric else z_free.yen(per_way))
    a_count = 0
    for path, ca in a2z.yen(per_way):
        a_count += 1
        if ca + z_best >= kth() - 1e-9:
            break  # no later pair can beat the k-th (ties add nothing)
        xa = valid_way(path, True)
        if xa is None:
            continue
        if symmetric:
            cables_a = set(itertools.chain.from_iterable(e.cables for e in path))
            z2a = Direction(net, spec, False, allow_wss_reuse, allowed_cables=cables_a, exclude_sites=exclude_sites)
            for zpath, _cz in z2a.yen(5):
                if set(itertools.chain.from_iterable(e.cables for e in zpath)) != cables_a:
                    continue
                xz = valid_way(zpath, False)
                if xz is not None and add(xa, xz):
                    break
            z_expanded += z2a.expanded
        else:
            # pair with Z→A ways in cost order, drawing more from Yen while they can still help
            m = 0
            while True:
                while len(z_list) <= m:
                    nxt = next(z_gen, None)
                    if nxt is None:
                        break
                    zx = valid_way(nxt[0], False)
                    if zx is not None:
                        z_list.append((nxt[1], zx))
                if m >= len(z_list) or ca + z_list[m][0] > kth() + 1e-9:
                    break
                add(xa, z_list[m][1])
                m += 1
    if stats is not None:
        stats["a2z_expanded"] = a2z.expanded
        stats["z2a_expanded"] = z_expanded + z_free.expanded
        stats["a2z_tried"] = a_count
        stats["queries"] = net.queries
        stats["rows_loaded"] = len(net.rows)
    return found[:k]


# -- the oracle: exhaustive, independent of the contracted graph (small networks only) ---------

def oracle_way(net, spec, from_a, allow_wss_reuse=False, limit=30_000):
    """
    Every valid set of new cross-connects for one way, by exhaustive branching on every switch
    `in` row the light reaches whole: each possible cross-connect there, or none. More
    cross-connects only add light, so a conflict prunes the branch.
    """
    band = spec.band if from_a else spec.zband
    ways = (from_a,)
    solutions, count = [], [0]

    def dfs(chosen, decided):
        count[0] += 1
        if count[0] > limit:
            raise RuntimeError("oracle limit")
        light = net.simulate(spec, chosen, ways=ways)
        if light.conflict:
            return
        if verdict(net, spec, chosen, light, ways=ways, allow_wss_reuse=allow_wss_reuse) is None:
            solutions.append(tuple(chosen))
            return
        for c in light.claims:
            row = net.row(c.row)
            if c.row in decided or not row.is_switch_in or c.rng != band or c.heading not in (None, "in"):
                continue
            opts = net.options(row, band)
            if not opts:
                continue
            for x in opts:
                dfs(chosen + [x], decided | {c.row})
            dfs(chosen, decided | {c.row})
            return

    dfs([], frozenset())
    return solutions, count[0]


def on_chains(net, spec, light):
    """The new cross-connects on the chains by which each way arrives whole."""
    used = set()
    for from_a in (True, False):
        band = spec.band if from_a else spec.zband
        for i in light.arrived.get(from_a, []):
            if contains(light.claims[i].rng, band):
                used |= {c.via_new for c in net.chain(light, i) if c.via_new is not None}
    return used


def oracle(net, spec, allow_wss_reuse=False, symmetric=True, limit=30_000):
    """Valid services from every pair of valid ways, checked together; best first."""
    a, na = oracle_way(net, spec, True, allow_wss_reuse, limit)
    z, nz = oracle_way(net, spec, False, allow_wss_reuse, limit)
    found = {}
    for xa in a:
        for xz in z:
            new = tuple(sorted(set(xa) | set(xz), key=lambda x: (x.in_row, x.out_row)))
            if new in found:
                continue
            light = net.simulate(spec, list(new))
            if verdict(net, spec, list(new), light, allow_wss_reuse=allow_wss_reuse):
                continue
            cost, cables = cost_of(net, spec, list(new), light)
            if symmetric and set(cables[True]) != set(cables[False]):
                continue
            if set(new) != on_chains(net, spec, light):
                continue  # not minimal: a cross-connect off both ways' chains only adds light
            found[new] = (cost, light)
    return sorted(((c, n, l) for n, (c, l) in found.items()), key=lambda s: s[0]), na + nz

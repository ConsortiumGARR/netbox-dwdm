"""
Path computation: routing and spectrum assignment for spectrum services
(docs/design/path-computation.md).

The installed pins are the graph and `netbox_dwdm_optical_next()` its edges, exactly as the claims
see them. The only choices are new cross-connects on switching blocks (WSS, OXC); everything else
is where the hardware sends the light. A route is a set of new cross-connects (and existing OXC
ones to share), and what it costs in spectrum is everything its light reaches.

Nothing here writes: candidates are worked out from what the database holds, checked by following
their light (`Network.light`, one query, `sql/0002_routing.sql`) against the claims, and the
database checks again when one is written (`write_route`).
"""

import heapq
import itertools
import math
from collections import defaultdict, deque
from dataclasses import dataclass, field

from django.conf import settings
from django.db import connection, transaction

from .choices import BlockTypeChoices, DirectionChoices, GridChoices
from .models import FLEX_GRID_ANCHOR, FLEX_GRID_CENTRE_STEP, FLEX_GRID_WIDTH_STEP

INF = float("inf")
XC_COST = 1e-3      # each new cross-connect: a tie-breaker (decision 5)
INTRA_COST = 1e-6   # each cable inside a site: a tie-breaker
DEFAULT_K = 5
WAY_LIMIT = 40      # paths Yen gives one way before giving up
LIGHT_LIMIT = 200_000
SWITCHES = (BlockTypeChoices.TYPE_WSS, BlockTypeChoices.TYPE_OXC)
IN, OUT, BIDI = DirectionChoices.DIRECTION_IN, DirectionChoices.DIRECTION_OUT, DirectionChoices.DIRECTION_BIDI
EVERYTHING = (None, None)


def k_default():
    return settings.PLUGINS_CONFIG.get("netbox_dwdm", {}).get("path_k", DEFAULT_K)


# -- ranges: (lo, hi) in MHz, None unbounded, end excluded; None for nothing -----------------------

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


def flex_slot(band):
    """The narrowest ITU-T G.694.1 flex-grid slot containing the band."""
    lo, hi = band
    m = max(1, -(-(hi - lo) // FLEX_GRID_WIDTH_STEP))
    while True:
        half = m * FLEX_GRID_WIDTH_STEP // 2
        # a centre c = anchor + n × 6.25 GHz with c - half <= lo and c + half >= hi
        n = -(-(hi - half - FLEX_GRID_ANCHOR) // FLEX_GRID_CENTRE_STEP)
        centre = FLEX_GRID_ANCHOR + n * FLEX_GRID_CENTRE_STEP
        if centre <= lo + half:
            return (centre - half, centre + half)
        m += 1


# -- what the engine reads ------------------------------------------------------------------------

@dataclass(frozen=True)
class Row:
    """An installed pin row, with what routing needs of it."""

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
    passband: tuple
    host_device_id: int | None
    site_id: int | None

    @property
    def unit(self):
        return (self.device_id, self.module_id)

    @property
    def switch_in(self):
        return self.block_type in SWITCHES and self.direction == IN


@dataclass(frozen=True)
class CrossConnect:
    """An existing optical cross-connect, as routing sees it."""

    id: int
    source_pin_id: int
    target_pin_id: int
    slot: tuple  # EVERYTHING on an OXC
    block_type: str
    services: frozenset


@dataclass(frozen=True)
class NewCrossConnect:
    """A cross-connect a route would set."""

    device_id: int | None
    module_id: int | None
    source_pin_id: int
    target_pin_id: int
    slot: tuple | None  # None on an OXC
    in_row: int
    out_row: int
    gate: tuple         # what of any light gets through: passbands and slot
    block_type: str

    @property
    def unit(self):
        return (self.device_id, self.module_id)

    @property
    def reserves(self):
        """What it takes on its pins against other cross-connects: its slot, or the whole fibre."""
        return self.slot if self.slot is not None else EVERYTHING


@dataclass(frozen=True)
class Start:
    """Light entering somewhere: a service end, or another service's light through a new cross-connect."""

    row: int
    heading: str | None
    rng: tuple
    from_a: bool
    stop: tuple | None   # (front port, position) where it leaves: its far end
    service: int | None  # another service's light; None: the light being routed
    via_new: NewCrossConnect | None = None


@dataclass
class Node:
    """Where light would be: one row, the range that reaches it, and how it got there."""

    start: int
    row: int
    heading: str | None
    rng: tuple
    parent: int | None
    via_cable: int | None
    via_cross_connect: int | None
    via_new: NewCrossConnect | None
    looped: bool
    stopped: bool
    from_a: bool
    service: int | None
    via_port_mapping: int | None = None
    via_link: int | None = None


@dataclass
class Light:
    nodes: list
    conflicts: list = field(default_factory=list)  # sentences
    arrivals: dict = field(default_factory=dict)  # from_a -> node indexes where the light being routed leaves

    def chain(self, index):
        """The nodes from a start to this one."""
        out = []
        while index is not None:
            out.append(self.nodes[index])
            index = self.nodes[index].parent
        return out[::-1]


class Network:
    """
    Read-only access to the installed graph for one request, with caches. `exclude_service` is a
    service being re-routed: its own light counts against nothing.
    """

    def __init__(self, exclude_service=None):
        self.exclude_service = exclude_service
        self.rows = {}
        self.claims = {}
        self.unit_xcs = {}
        self.xcs = {}
        self.block_outs = {}
        self.end_rows = {}
        self.ends = {}
        self.port_sites = {}
        self._site_graph = None
        self.queries = 0
        self.lights = {}   # the light of the same starts and cross-connects, followed once per request
        self.light_hits = 0

    def _q(self, sql, params=()):
        self.queries += 1
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()

    # -- rows and claims ---------------------------------------------------------------------------

    def load(self, ids):
        missing = [i for i in set(ids) if i is not None and i not in self.rows]
        if not missing:
            return
        for r in self._q("SELECT * FROM netbox_dwdm_rows_for_routing(%s)", [missing]):
            passband = (r[10], r[11]) if r[10] is not None else EVERYTHING
            self.rows[r[0]] = Row(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], passband, r[12], r[13])
        for i in missing:
            self.claims[i] = []
        for pin, lo, hi, service, from_a, heading in self._q(
            "SELECT pin_id, frequency_start, frequency_end, spectrum_service_id, from_a, heading "
            "FROM netbox_dwdm_spectrumclaim WHERE pin_id = ANY(%s)", [missing]
        ):
            if service != self.exclude_service:
                self.claims[pin].append(((lo, hi), service, from_a, heading or None))

    def row(self, i):
        if i not in self.rows:
            self.load([i])
        return self.rows[i]

    # -- cross-connects ----------------------------------------------------------------------------

    _XC_SQL = """
        SELECT x.id, x.source_pin_id, x.target_pin_id, x.frequency_start, x.frequency_end, b.block_type,
               x.device_id, x.module_id,
               COALESCE(array_agg(r.spectrum_service_id) FILTER (WHERE r.spectrum_service_id IS NOT NULL), ARRAY[]::bigint[])
        FROM netbox_dwdm_opticalcrossconnect x
        JOIN netbox_dwdm_deviceormoduletypeopticalpin p ON p.id = x.source_pin_id
        JOIN netbox_dwdm_opticalblock b ON b.id = p.optical_block_id
        LEFT JOIN netbox_dwdm_crossconnectservicerelation r ON r.cross_connect_id = x.id
        WHERE {where}
        GROUP BY x.id, b.block_type
    """

    def _xc(self, r):
        services = frozenset(r[8])
        slot = (r[3], r[4]) if r[3] is not None else EVERYTHING
        xc = CrossConnect(r[0], r[1], r[2], slot, r[5], services)
        self.xcs[xc.id] = xc
        return xc

    def xcs_of(self, unit):
        if unit not in self.unit_xcs:
            dev, mod = unit
            self.unit_xcs[unit] = [
                self._xc(r) for r in self._q(
                    self._XC_SQL.format(where="x.device_id IS NOT DISTINCT FROM %s AND x.module_id IS NOT DISTINCT FROM %s"),
                    [dev, mod],
                )
            ]
        return self.unit_xcs[unit]

    def xc(self, pk):
        if pk not in self.xcs:
            for r in self._q(self._XC_SQL.format(where="x.id = %s"), [pk]):
                self._xc(r)
        return self.xcs[pk]

    def prefetch(self, light):
        """The cross-connects and the switch outputs on the units a light reached: two queries, not one per unit."""
        units = {self.rows[n.row].unit for n in light.nodes if self.rows[n.row].switch_in} - set(self.unit_xcs)
        if units:
            for unit in units:
                self.unit_xcs[unit] = []
            devices = [d for d, m in units if d is not None]
            modules = [m for d, m in units if m is not None]
            for r in self._q(self._XC_SQL.format(where="(x.device_id = ANY(%s) OR x.module_id = ANY(%s))"), [devices, modules]):
                xc = self._xc(r)
                self.unit_xcs[(r[6], r[7])].append(xc)
        blocks = {(self.rows[n.row].unit, self.rows[n.row].block_id) for n in light.nodes if self.rows[n.row].switch_in}
        blocks -= set(self.block_outs)
        if blocks:
            for key in blocks:
                self.block_outs[key] = []
            # The outputs of those switches, with what routing needs of them and their claims: one query.
            for r in self._q(
                "SELECT * FROM netbox_dwdm_switch_outs(%s, %s, %s)",
                [[u[0] for u, _b in blocks if u[0]], [u[1] for u, _b in blocks if u[1]], list({b for _u, b in blocks})],
            ):
                key = ((r[2], r[3]), r[1])
                if key not in blocks:
                    continue
                if r[0] not in self.rows:
                    passband = (r[10], r[11]) if r[10] is not None else EVERYTHING
                    self.rows[r[0]] = Row(r[0], r[2], r[3], r[4], r[5], r[6], r[7], r[1], r[8], r[9], passband,
                                          r[12], r[13])
                    self.claims[r[0]] = [
                        ((lo, hi), svc, from_a, heading or None)
                        for lo, hi, svc, from_a, heading in zip(r[14] or (), r[15] or (), r[16] or (), r[17] or (), r[18] or ())
                        if svc != self.exclude_service
                    ]
                self.block_outs[key].append(self.rows[r[0]])

    def outs_of(self, row):
        key = (row.unit, row.block_id)
        if key not in self.block_outs:
            dev, mod = row.unit
            ids = [r[0] for r in self._q(
                """
                SELECT r.id FROM netbox_dwdm_deviceormoduleopticalpin r
                JOIN netbox_dwdm_deviceormoduletypeopticalpin p ON p.id = r.pin_id
                WHERE p.optical_block_id = %s AND p.direction = 'out'
                  AND r.device_id IS NOT DISTINCT FROM %s AND r.module_id IS NOT DISTINCT FROM %s
                ORDER BY r.id
                """,
                [row.block_id, dev, mod],
            )]
            self.load(ids)
            self.block_outs[key] = [self.rows[i] for i in ids]
        return self.block_outs[key]

    # -- ends and sites ----------------------------------------------------------------------------

    def end_row(self, port, position, direction):
        """The row of a front port position where light enters (`in`) or leaves (`out`): its fibre, or its single one."""
        key = (port, position, direction)
        if key not in self.end_rows:
            found = self._q(
                "SELECT id FROM netbox_dwdm_deviceormoduleopticalpin WHERE front_port_id = %s AND position = %s "
                "AND direction IN (%s, 'bidi')",
                [port, position, direction],
            )
            self.end_rows[key] = found[0][0] if found else None
            self.load([self.end_rows[key]])
        return self.end_rows[key]

    def service_ends(self, service):
        if service not in self.ends:
            a, ap, z, zp = self._q(
                "SELECT a_front_port_id, a_position, z_front_port_id, z_position "
                "FROM netbox_dwdm_opticalspectrumservice WHERE id = %s", [service]
            )[0]
            self.ends[service] = ((a, ap), (z, zp))
        return self.ends[service]

    def port_site(self, port):
        if port not in self.port_sites:
            self.port_sites[port] = self._q(
                "SELECT d.site_id FROM dcim_frontport f JOIN dcim_device d ON d.id = f.device_id WHERE f.id = %s", [port]
            )[0][0]
        return self.port_sites[port]

    def site_graph(self):
        """Sites joined by cables, from NetBox's cached termination sites: one query."""
        if self._site_graph is None:
            self._site_graph = defaultdict(set)
            for a, b in self._q(
                """
                SELECT DISTINCT a._site_id, b._site_id FROM dcim_cabletermination a
                JOIN dcim_cabletermination b ON b.cable_id = a.cable_id AND b.cable_end <> a.cable_end
                WHERE a._site_id IS NOT NULL AND b._site_id IS NOT NULL AND a._site_id <> b._site_id
                """
            ):
                self._site_graph[a].add(b)
        return self._site_graph

    def site_distance(self, site):
        """Inter-site cable hops from every site to this one."""
        graph = self.site_graph()
        dist = {site: 0}
        queue = deque([site])
        while queue:
            s = queue.popleft()
            for t in graph.get(s, ()):
                if t not in dist:
                    dist[t] = dist[s] + 1
                    queue.append(t)
        return dist

    # -- the light ---------------------------------------------------------------------------------

    def light(self, starts, new_xcs=(), service=None, independent=False):
        """The light of `_follow`, kept for the request: the ways of a search meet the same switch pins again."""
        key = (tuple(starts), tuple(new_xcs), service, independent)
        if key in self.lights:
            self.light_hits += 1
            return self.lights[key]
        light = self._follow(starts, new_xcs, service, independent)
        self.lights[key] = light
        return light

    def _follow(self, starts, new_xcs, service, independent):
        """
        Follow light from `starts` as the database would, with `new_xcs` set (sql/0002_routing.sql),
        and check it against the claims: an overlap with another light, a light reaching a row twice,
        a light through a WSS slot that is not its service's (decision 10). `service` is the one
        being routed (None for a new one): the starts without a service are its light.
        `independent`: the starts are alternatives (the options at a switch), checked each on its own.
        """
        new_xcs = list(new_xcs)
        stops = [s.stop or (None, None) for s in starts]
        result = self._q(
            "SELECT * FROM netbox_dwdm_light_through(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                [s.row for s in starts], [s.heading for s in starts],
                [s.rng[0] for s in starts], [s.rng[1] for s in starts],
                [p for p, _ in stops], [q for _, q in stops],
                [x.in_row for x in new_xcs], [x.out_row for x in new_xcs],
                [x.gate[0] for x in new_xcs], [x.gate[1] for x in new_xcs],
                LIGHT_LIMIT,
            ],
        )
        light = Light(nodes=[])
        if len(result) >= LIGHT_LIMIT:
            light.conflicts.append("The light goes too far to follow.")
            return light
        for r in result:  # the rows and their claims came with the light
            if r[2] not in self.rows:
                passband = (r[23], r[24]) if r[23] is not None else EVERYTHING
                self.rows[r[2]] = Row(r[2], r[14], r[15], r[16], r[17], r[18], r[19], r[20], r[21], r[22],
                                      passband, r[25], r[26])
                self.claims[r[2]] = [
                    ((lo, hi), svc, from_a, heading or None)
                    for lo, hi, svc, from_a, heading in zip(r[27] or (), r[28] or (), r[29] or (), r[30] or (), r[31] or ())
                    if svc != self.exclude_service
                ]
        # The tree: a node's parent is the node of the same start whose path is its path minus the last row.
        index = {}
        for start_n, path, row, heading, lo, hi, cable, mapping, link, xc, _mod, via_new, looped, stopped, *_ in result:
            start = starts[start_n - 1]
            key = (start_n, tuple(path))
            parent = index.get((start_n, tuple(path[:-1]))) if len(path) > 1 else None
            node = Node(
                start_n - 1, row, heading, (lo, hi), parent, cable, xc,
                new_xcs[via_new - 1] if via_new else (start.via_new if parent is None else None),
                looped, stopped, start.from_a, start.service, mapping, link,
            )
            index[key] = len(light.nodes)
            light.nodes.append(node)
            if stopped and start.service is None:
                light.arrivals.setdefault(start.from_a, []).append(len(light.nodes) - 1)
        self.prefetch(light)
        self._check(light, service, independent)
        return light

    def _check(self, light, service, independent=False):
        mine = defaultdict(list)
        light.conflicted_starts = set()
        for i, n in enumerate(light.nodes):
            before = len(light.conflicts)
            self._check_node(light, service, independent, mine, i, n)
            if len(light.conflicts) > before:
                light.conflicted_starts.add(n.start)

    def _check_node(self, light, service, independent, mine, i, n):
        key = (n.start, n.row) if independent else n.row
        if n.looped:
            light.conflicts.append(f"The light comes back to {self.name(n.row)} (a loop).")
        for rng, other, _from_a, _heading in self.claims.get(n.row, ()):
            if overlaps(rng, n.rng):
                light.conflicts.append(f"{self.name(n.row)} already carries that light of another service.")
                break
        for j in mine[key]:
            if overlaps(light.nodes[j].rng, n.rng):
                light.conflicts.append(f"The light reaches {self.name(n.row)} twice.")
                break
        mine[key].append(i)
        owner = n.service if n.service is not None else service
        if n.via_cross_connect is not None:
            xc = self.xc(n.via_cross_connect)
            if xc.block_type == BlockTypeChoices.TYPE_WSS and owner not in xc.services:
                light.conflicts.append(f"The light would go through the WSS slot of cross-connect {xc.id} of other services.")
        if n.via_new is not None and n.via_new.block_type == BlockTypeChoices.TYPE_WSS and n.service is not None:
            light.conflicts.append("A new WSS slot would take in another service's light.")

    def name(self, row_id):
        return f"pin {row_id}"


# -- a service's ways ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Request:
    """What is asked: the ends, a band (or only a width), constraints."""

    a_port: int
    z_port: int
    a_position: int = 1
    z_position: int = 1
    band: tuple | None = None        # the A→Z band; None: routes regardless of frequency (`width`)
    z_to_a: tuple | None = None      # the Z→A band when it differs (BiDi single fibre)
    width: int | None = None
    k: int | None = None
    exclude_sites: frozenset = frozenset()
    exclude_devices: frozenset = frozenset()
    exclude_cables: frozenset = frozenset()
    waypoints: tuple = ()            # sites to cross, in order
    service: int | None = None       # a service being re-routed

    def band_of(self, from_a):
        if from_a:
            return self.band
        return self.z_to_a or self.band

    def end(self, from_a):
        """(port, position) where a way enters."""
        return (self.a_port, self.a_position) if from_a else (self.z_port, self.z_position)

    def far(self, from_a):
        return self.end(not from_a)


def roots(net, request, ways=(True, False), band=None):
    """Where the light being routed enters: each way's end, on its band (or `band`)."""
    found = []
    for from_a in ways:
        port, position = request.end(from_a)
        row = net.end_row(port, position, IN)
        if row is None:
            continue
        r = net.row(row)
        rng = band if band is not None else request.band_of(from_a)
        found.append(Start(row, "in" if r.direction == BIDI else None, rng, from_a, request.far(from_a), None))
    return found


def through_new(net, new_xcs):
    """Other services' light on the in pins of new cross-connects: it goes through them too (decision 13)."""
    starts = []
    net.load([x.in_row for x in new_xcs] + [x.out_row for x in new_xcs])
    for x in new_xcs:
        out = net.row(x.out_row)
        for rng, service, from_a, heading in net.claims.get(x.in_row, ()):
            if heading == "out":
                continue
            passes = inter(rng, x.gate)
            if passes is not None:
                a, z = net.service_ends(service)
                starts.append(Start(x.out_row, "out" if out.direction == BIDI else None, passes, from_a,
                                    z if from_a else a, service, x))
    return starts


def simulate(net, request, new_xcs, ways=(True, False)):
    """The light of a candidate: the service's ways, and others' light through its new cross-connects."""
    starts = roots(net, request, ways) + through_new(net, new_xcs)
    return net.light(starts, new_xcs, service=request.service)


def arrival(net, light, request, from_a, band=None):
    """The first node where a way leaves whole at its far end, or None."""
    band = band or request.band_of(from_a)
    for i in light.arrivals.get(from_a, ()):
        if contains(light.nodes[i].rng, band):
            return i
    return None


def chain_costs(net, chain):
    """Hops (inter-site cables), the tie-breaking cost, the inter-site cables and the sites, along a chain."""
    hops, cost, cables, sites = 0, 0.0, [], []
    for prev, n in zip([None, *chain], chain):
        site = net.row(n.row).site_id
        if not sites or sites[-1] != site:
            sites.append(site)
        if prev is None:
            continue
        if n.via_cable is not None:
            if net.row(prev.row).site_id != site:
                hops += 1
                cost += 1
                cables.append(n.via_cable)
            else:
                cost += INTRA_COST
        if n.via_new is not None:
            cost += XC_COST
    return hops, cost, cables, sites


def excluded(net, request, chain):
    """Whether a chain crosses something the request excludes."""
    if not (request.exclude_sites or request.exclude_devices or request.exclude_cables):
        return False
    for n in chain:
        r = net.row(n.row)
        if r.site_id in request.exclude_sites or r.host_device_id in request.exclude_devices:
            return True
        if n.via_cable is not None and n.via_cable in request.exclude_cables:
            return True
    return False


def verdict(net, request, new_xcs, light, ways=(True, False), band_of=None):
    """None when the light is a complete service as the database would see it (§3.4), else why not."""
    if light.conflicts:
        return light.conflicts[0]
    band_of = band_of or request.band_of
    on_chains = set()
    for from_a in ways:
        i = arrival(net, light, request, from_a, band_of(from_a))
        if i is None:
            return f"{'A→Z' if from_a else 'Z→A'} does not arrive whole."
        chain = light.chain(i)
        if excluded(net, request, chain):
            return "It crosses something excluded."
        on_chains |= {n.via_new for n in chain if n.via_new is not None}
    if set(new_xcs) - on_chains:
        return "A new cross-connect is not on the light's way."
    for key in ("source_pin_id", "target_pin_id"):
        taken = defaultdict(list)
        for x in new_xcs:
            taken[(x.unit, getattr(x, key))].append(x.reserves)
        for slots in taken.values():
            if any(overlaps(a, b) for a, b in itertools.combinations(slots, 2)):
                return "Two new cross-connects overlap on one pin."
    return None


def shared_of(net, request, light, ways=(True, False), band_of=None):
    """The existing cross-connects on the arriving chains: the route shares them (OXC only, decision 9)."""
    band_of = band_of or request.band_of
    shared = set()
    for from_a in ways:
        i = arrival(net, light, request, from_a, band_of(from_a))
        if i is not None:
            shared |= {n.via_cross_connect for n in light.chain(i) if n.via_cross_connect is not None}
    return shared


# -- the choices at switches ---------------------------------------------------------------------

def options(net, row, band):
    """
    The new cross-connects possible at a switch `in` row for light on `band` (§3.2). With no band
    (routes regardless of frequency), a WSS gets no slot yet: its pins' other slots are checked
    when the band is chosen.
    """
    if not row.switch_in:
        return []
    oxc = row.block_type == BlockTypeChoices.TYPE_OXC
    if oxc:
        slot = None
    elif band is None:
        slot = None
    else:
        slot = flex_slot(band) if row.grid == GridChoices.GRID_ITU_FLEX else band
    reserves = EVERYTHING if (oxc or slot is None) else slot
    existing = net.xcs_of(row.unit)
    if oxc or band is not None:
        if any(x.source_pin_id == row.pin_id and overlaps(x.slot, reserves) for x in existing):
            return []
    elif any(x.source_pin_id == row.pin_id and x.block_type == BlockTypeChoices.TYPE_OXC for x in existing):
        return []
    if slot is not None and any(overlaps(rng, slot) for rng, *_ in net.claims.get(row.id, ())):
        return []  # a new slot never takes in another service's light (decision 10)
    found = []
    for out in net.outs_of(row):
        if oxc or band is not None:
            if any(x.target_pin_id == out.pin_id and overlaps(x.slot, reserves) for x in existing):
                continue
        if slot is not None and not (contains(row.passband, slot) and contains(out.passband, slot)):
            continue
        gate = inter(inter(row.passband, slot or EVERYTHING), out.passband)
        if gate is None:
            continue
        found.append(NewCrossConnect(row.device_id, row.module_id, row.pin_id, out.pin_id, slot, row.id, out.id,
                                     gate, row.block_type))
    return found


# -- the search (§4) -----------------------------------------------------------------------------

START, GOAL = "START", "GOAL"


@dataclass(frozen=True)
class Edge:
    """Set a cross-connect at `head` (none from the start), then follow the light to `tail`."""

    head: tuple      # (decision row or START, waypoints crossed so far)
    xc: NewCrossConnect | None
    tail: tuple      # (decision row or GOAL, waypoints crossed so far)
    cost: float
    hops: int
    cables: tuple    # inter-site cables on the way
    sites: tuple     # sites crossed, in order


class Way:
    """
    One way of a service on the contracted graph (§4.1), explored lazily: vertices are the switch
    `in` rows its light reaches whole, edges are "set this cross-connect, follow the light". With
    `band` None, light is followed regardless of frequency and a vertex needs only `width` of it.
    """

    def __init__(self, net, request, from_a, band, width=None, allowed_cables=None):
        self.net, self.request, self.from_a = net, request, from_a
        self.band, self.width = band, width
        self.allowed_cables = allowed_cables
        self.waypoints = tuple(request.waypoints) if from_a and allowed_cables is None else ()
        far_port, _ = request.far(from_a)
        self.goal_site = net.port_site(far_port)
        self.start_site = net.port_site(request.end(from_a)[0])
        self.dist = {site: net.site_distance(site) for site in {self.goal_site, *self.waypoints}}
        self.cache = {}
        self.expanded = 0

    # A lower bound on the hops left: through the waypoints not yet crossed, in order, to the goal.
    def h(self, vertex):
        key, w = vertex
        if key == GOAL:
            return 0
        site = self.start_site if key == START else self.net.row(key).site_id
        total, here = 0, site
        for target in (*self.waypoints[w:], self.goal_site):
            d = self.dist[target].get(here)
            if d is None:
                return INF
            total += d
            here = target
        return total

    def whole(self, rng):
        """Whether light on `rng` is enough to go on: the whole band, or (no band) `width` of it."""
        if self.band is not None:
            return rng == self.band
        if rng is None:
            return False
        if rng[0] is None or rng[1] is None:
            return True
        return rng[1] - rng[0] >= (self.width or 1)

    def _segments(self, starts, head, xcs):
        """Edges out of a vertex: every option's light followed at once, each judged on its own."""
        light = self.net.light(starts, service=self.request.service, independent=True)
        edges = []
        for i, n in enumerate(light.nodes):
            if self.band is not None and n.start in light.conflicted_starts:
                continue
            xc = xcs[n.start]
            row = self.net.row(n.row)
            if n.looped:
                continue
            if n.stopped and (contains(n.rng, self.band) if self.band is not None else self.whole(n.rng)):
                target = GOAL
            elif row.switch_in and n.heading in (None, "in") and self.whole(n.rng) and options(self.net, row, self.band):
                target = n.row
            else:
                continue
            chain = light.chain(i)
            if excluded(self.net, self.request, chain):
                continue
            if any(
                c.via_cross_connect is not None
                and self.net.xc(c.via_cross_connect).block_type == BlockTypeChoices.TYPE_WSS
                and self.request.service not in self.net.xc(c.via_cross_connect).services
                for c in chain
            ):
                continue  # through another service's WSS slot (decision 10)
            hops, cost, cables, sites = chain_costs(self.net, chain)
            if self.allowed_cables is not None and not set(cables) <= self.allowed_cables:
                continue
            w = head[1]
            for site in sites:
                if w < len(self.waypoints) and site == self.waypoints[w]:
                    w += 1
            if target == GOAL and w < len(self.waypoints):
                continue
            edges.append(Edge(head, xc, (target, w), cost + (XC_COST if xc else 0), hops, tuple(cables), tuple(sites)))
        return edges

    def edges(self, vertex):
        if vertex in self.cache:
            return self.cache[vertex]
        self.expanded += 1
        key, _w = vertex
        if key == START:
            starts = roots(self.net, self.request, ways=(self.from_a,), band=self.band or EVERYTHING)
            found = self._segments(starts[:1], vertex, [None]) if starts else []
        else:
            starts, xcs = [], []
            for xc in options(self.net, self.net.row(key), self.band):
                out = self.net.row(xc.out_row)
                passes = inter(self.band or EVERYTHING, xc.gate)
                starts.append(Start(xc.out_row, "out" if out.direction == BIDI else None, passes, self.from_a,
                                    self.request.far(self.from_a), None, xc))
                xcs.append(xc)
            found = self._segments(starts, vertex, xcs) if starts else []
        self.cache[vertex] = found
        return found

    def astar(self, start, banned_edges=frozenset(), banned_vertices=frozenset()):
        """The cheapest path from `start` to the goal: hops first, then the deeper, then the tie-breakers."""
        counter = itertools.count()
        open_ = [(self.h(start), 0, 0.0, next(counter), start, ())]
        best = {start: 0.0}
        while open_:
            _f, _depth, g, _n, v, path = heapq.heappop(open_)
            if v[0] == GOAL:
                return list(path), g
            if g > best.get(v, INF):
                continue
            for e in self.edges(v):
                if e in banned_edges or e.tail in banned_vertices:
                    continue
                if e.tail[0] != GOAL and any(p.head[0] == e.tail[0] for p in path):
                    continue  # a switch pin twice: its light would come back
                ng = g + e.cost
                if e.tail[0] == GOAL or ng < best.get(e.tail, INF) - 1e-12:
                    best[e.tail] = min(ng, best.get(e.tail, INF))
                    hv = self.h(e.tail)
                    if hv == INF:
                        continue
                    hops = math.floor(ng + 1e-9)
                    heapq.heappush(open_, (hops + hv, -hops, ng, next(counter), e.tail, path + (e,)))
        return None, INF

    def yen(self, limit=WAY_LIMIT):
        """Loopless paths in cost order, lazily, at most `limit`."""
        first, cost = self.astar((START, 0))
        if first is None:
            return
        shown = [first]
        yield first, cost
        candidates, seen, counter = [], {tuple(first)}, itertools.count()
        while len(shown) < limit:
            last = shown[-1]
            for i in range(len(last)):
                spur, root = last[i].head, last[:i]
                banned_edges = frozenset(p[i] for p in shown if p[:i] == root and len(p) > i)
                banned_vertices = frozenset(e.head for e in root)
                spur_path, _ = self.astar(spur, banned_edges, banned_vertices)
                if spur_path is None:
                    continue
                total = root + spur_path
                if tuple(total) not in seen:
                    seen.add(tuple(total))
                    heapq.heappush(candidates, (sum(e.cost for e in total), next(counter), total))
            if not candidates:
                return
            c, _n, path = heapq.heappop(candidates)
            shown.append(path)
            yield path, c


@dataclass
class Route:
    """A candidate: what to set, what to share, what it costs, where it goes."""

    new: list
    shared: list
    cost: float
    hops: int
    sites: list
    cables: list
    band: tuple | None
    z_to_a: tuple | None
    light: Light
    free: list = field(default_factory=list)   # with no band asked: the bands that fit, as ranges
    others: dict = field(default_factory=dict)  # other services whose light it lets in: claims added

    @property
    def crossings(self):
        """What the route sets, without slots: (in row, out row) of each new cross-connect."""
        return tuple(sorted((x.in_row, x.out_row) for x in self.new))


def _route(net, request, new, light, band, z_to_a):
    total, sites, cables, hops = 0.0, [], [], 0
    for from_a in (True, False):
        i = arrival(net, light, request, from_a, band if from_a else (z_to_a or band))
        chain = light.chain(i)
        h, c, cab, s = chain_costs(net, chain)
        total += c - XC_COST * sum(1 for n in chain[1:] if n.via_new is not None)
        if from_a:
            sites, cables, hops = s, cab, h
    others = defaultdict(int)
    for n in light.nodes:
        if n.service is not None:
            others[n.service] += 1
    shared = sorted(shared_of(net, request, light, band_of=lambda f: band if f else (z_to_a or band)))
    return Route(sorted(new, key=lambda x: (x.in_row, x.out_row)), shared, total + XC_COST * len(new), hops,
                 sites, cables, band, z_to_a, light, others=dict(others))


def routes(request, net=None, stats=None):
    """
    Up to k routes for a spectrum service, best first (§4): each checked by following its light
    both ways, with other services' light through its new cross-connects. With no band, routes
    regardless of frequency, each with the bands that fit (§5).
    """
    if request.band is None:
        from .spectrum_assignment import routes_any_band

        return routes_any_band(request, net=net, stats=stats)
    net = net or Network(exclude_service=request.service)
    k = request.k or k_default()
    found, seen = [], set()

    def kth():
        return found[k - 1].cost if len(found) >= k else INF

    def one_way(path, from_a):
        xs = [e.xc for e in path if e.xc]
        light = simulate(net, request, xs, ways=(from_a,))
        return xs if verdict(net, request, xs, light, ways=(from_a,)) is None else None

    a2z = Way(net, request, True, request.band_of(True))
    z_free = Way(net, request, False, request.band_of(False))
    _path, z_best = z_free.astar((START, 0))
    z_expanded = 0
    if z_best < INF:
        for path, ca in a2z.yen():
            if ca + z_best >= kth() - 1e-9:
                break  # no later pair can beat the k-th: ties add nothing
            xa = one_way(path, True)
            if xa is None:
                continue
            cables_a = set(itertools.chain.from_iterable(e.cables for e in path))
            z2a = Way(net, request, False, request.band_of(False), allowed_cables=cables_a)
            for zpath, _cz in z2a.yen(5):
                if set(itertools.chain.from_iterable(e.cables for e in zpath)) != cables_a:
                    continue  # always symmetric (decision 7)
                xz = one_way(zpath, False)
                if xz is None:
                    continue
                new = sorted(set(xa) | set(xz), key=lambda x: (x.in_row, x.out_row))
                key = frozenset(new)
                if key in seen:
                    continue
                seen.add(key)
                light = simulate(net, request, new)
                if verdict(net, request, new, light) is None:
                    found.append(_route(net, request, new, light, request.band, request.z_to_a))
                    found.sort(key=lambda r: r.cost)
                    break
            z_expanded += z2a.expanded
    if stats is not None:
        stats.update(expanded=(a2z.expanded, z_free.expanded + z_expanded), queries=net.queries, rows=len(net.rows))
    return found[:k]


# -- writing a route (§6) ------------------------------------------------------------------------

def _set_cross_connects(svc, route):
    from .models import OpticalCrossConnect

    for x in route.new:
        xc = OpticalCrossConnect(
            device_id=x.device_id, module_id=x.module_id, source_pin_id=x.source_pin_id, target_pin_id=x.target_pin_id,
            frequency_start=x.slot[0] if x.slot else None, frequency_end=x.slot[1] if x.slot else None,
        )
        xc.full_clean()
        xc.save()
        xc.spectrum_services.add(svc)
    for pk in route.shared:
        OpticalCrossConnect.objects.get(pk=pk).spectrum_services.add(svc)


def _drop_cross_connects(svc):
    """Its own cross-connects go; the shared ones lose it."""
    for xc in list(svc.cross_connects.all()):
        if xc.spectrum_services.exclude(pk=svc.pk).exists():
            xc.spectrum_services.remove(svc)
        else:
            xc.delete()


def create_service(request, route, **fields):
    """
    A new spectrum service on a route, with its cross-connects, in one transaction (decision 19).
    `fields`: name, description, tenant… The database checks everything; a refusal raises.
    """
    from .models import OpticalSpectrumService

    band, z_to_a = route.band, route.z_to_a
    with transaction.atomic():
        svc = OpticalSpectrumService(
            frequency_start=band[0], frequency_end=band[1],
            z_to_a_frequency_start=z_to_a[0] if z_to_a else None, z_to_a_frequency_end=z_to_a[1] if z_to_a else None,
            a_front_port_id=request.a_port, a_position=request.a_position,
            z_front_port_id=request.z_port, z_position=request.z_position, **fields,
        )
        svc.full_clean()
        svc.save()
        _set_cross_connects(svc, route)
    return svc


def _apply_request(svc, request):
    svc.a_front_port_id, svc.a_position = request.a_port, request.a_position
    svc.z_front_port_id, svc.z_position = request.z_port, request.z_position


def reroute_candidates(svc, request, stats=None):
    """
    Routes for a changed service (decision 18), worked out in a savepoint where it has its new band
    and ends and none of its cross-connects; rolled back. The routes refer to pins and units only.
    """
    result = []

    class Rollback(Exception):
        pass

    try:
        with transaction.atomic():
            _drop_cross_connects(svc)
            _apply_request(svc, request)
            if request.band is not None:
                svc.frequency_start, svc.frequency_end = request.band
                z = request.z_to_a
                svc.z_to_a_frequency_start, svc.z_to_a_frequency_end = (z if z else (None, None))
            svc.save()
            result = routes(request, Network(exclude_service=svc.pk), stats=stats)
            raise Rollback
    except Rollback:
        pass
    svc.refresh_from_db()
    return result


def reroute(svc, request, route):
    """Put a service on another route: its cross-connects replaced, its band and ends changed, one transaction."""
    with transaction.atomic():
        _drop_cross_connects(svc)
        _apply_request(svc, request)
        band, z_to_a = route.band, route.z_to_a
        svc.frequency_start, svc.frequency_end = band
        svc.z_to_a_frequency_start, svc.z_to_a_frequency_end = z_to_a if z_to_a else (None, None)
        svc.full_clean()
        svc.save()
        _set_cross_connects(svc, route)
    return svc


# -- a chosen route, by its crossings (§6, §9) ---------------------------------------------------

class RouteGone(Exception):
    """The chosen route no longer fits: something changed since it was offered."""


def request_for(svc, **changes):
    """The request a service's ends and bands make, with `changes`."""
    base = dict(
        a_port=svc.a_front_port_id, z_port=svc.z_front_port_id, a_position=svc.a_position, z_position=svc.z_position,
        band=svc.band_a_to_z, z_to_a=svc.band_z_to_a if svc.z_to_a_frequency_start is not None else None,
        service=svc.pk,
    )
    return Request(**{**base, **changes})


def create_with(request, crossings, **fields):
    """
    A new spectrum service on the route through `crossings` ((in row, out row) pairs) at the
    request's band, checked again now, written in one transaction. Raises RouteGone.
    """
    from .spectrum_assignment import with_band

    with transaction.atomic():
        route = with_band(Network(), request, crossings, request.band, request.z_to_a)
        if route is None:
            raise RouteGone("The route no longer fits: something changed since it was offered.")
        return create_service(request, route, **fields)


def reroute_with(svc, request, crossings):
    """Put a service on the route through `crossings` at the request's band and ends; one transaction. Raises RouteGone."""
    from .spectrum_assignment import with_band

    with transaction.atomic():
        _drop_cross_connects(svc)
        _apply_request(svc, request)
        svc.frequency_start, svc.frequency_end = request.band
        svc.z_to_a_frequency_start, svc.z_to_a_frequency_end = request.z_to_a if request.z_to_a else (None, None)
        svc.full_clean()
        svc.save()
        route = with_band(Network(exclude_service=svc.pk), request, crossings, request.band, request.z_to_a)
        if route is None:
            raise RouteGone("The route no longer fits: something changed since it was offered.")
        _set_cross_connects(svc, route)
    return svc


def describe(route):
    """A route as people and the REST API read it."""
    from dcim.models import Device, Module, Site

    from .models import DeviceOrModuleTypeOpticalPin, OpticalCrossConnect, OpticalSpectrumService

    sites = {s.pk: s for s in Site.objects.filter(pk__in=route.sites)}
    devices = {d.pk: d for d in Device.objects.filter(pk__in={x.device_id for x in route.new if x.device_id})}
    modules = {m.pk: m for m in Module.objects.filter(pk__in={x.module_id for x in route.new if x.module_id})
               .select_related("device", "module_bay")}
    pins = DeviceOrModuleTypeOpticalPin.objects.in_bulk({x.source_pin_id for x in route.new} | {x.target_pin_id for x in route.new})
    services = OpticalSpectrumService.objects.in_bulk(list(route.others))

    def unit(x):
        return str(modules[x.module_id]) if x.module_id else str(devices[x.device_id])

    return {
        "hops": route.hops,
        "cost": round(route.cost, 6),
        "sites": [{"id": s, "name": str(sites[s])} for s in route.sites if s in sites],
        "cables": route.cables,
        "crossings": [list(c) for c in route.crossings],
        "cross_connects": [
            {
                "device": x.device_id, "module": x.module_id, "unit": unit(x),
                "source_pin": x.source_pin_id, "target_pin": x.target_pin_id,
                "name": f"{unit(x)} {pins[x.source_pin_id]} → {pins[x.target_pin_id]}",
                "frequency_start": x.slot[0] if x.slot else None, "frequency_end": x.slot[1] if x.slot else None,
            }
            for x in route.new
        ],
        "shared_cross_connects": [{"id": xc.pk, "name": str(xc)} for xc in OpticalCrossConnect.objects.filter(pk__in=route.shared)],
        "other_services": [{"id": pk, "name": str(services[pk]), "claims": n} for pk, n in route.others.items() if pk in services],
        "free_spectrum": [{"start": lo, "end": hi} for lo, hi in route.free],
    }


# -- a candidate on the site diagram (§9) --------------------------------------------------------

ROUTE_SALT = "netbox_dwdm.route"


def route_token(request, route):
    """A candidate, signed for a URL: the site diagram draws it without anything being stored."""
    from django.core import signing

    band = route.band or (route.free[0][0], route.free[0][0] + (request.width or 1)) if (route.band or route.free) else None
    return signing.dumps({
        "a": [request.a_port, request.a_position], "z": [request.z_port, request.z_position],
        "band": band, "z_to_a": route.z_to_a, "crossings": [list(c) for c in route.crossings],
    }, salt=ROUTE_SALT)


def route_trace(token):
    """What a signed candidate's light reaches, as the diagram draws a trace; None when it no longer fits."""
    from django.core import signing

    from .models import DeviceOrModuleOpticalPin
    from .spectrum_assignment import with_band
    from .trace import TraceResult, Unit

    data = signing.loads(token, salt=ROUTE_SALT)
    band = tuple(data["band"])
    request = Request(a_port=data["a"][0], a_position=data["a"][1], z_port=data["z"][0], z_position=data["z"][1],
                      band=band, z_to_a=tuple(data["z_to_a"]) if data["z_to_a"] else None)
    route = with_band(Network(), request, [tuple(c) for c in data["crossings"]], band, request.z_to_a)
    if route is None:
        return None
    result = TraceResult()
    nodes = [n for n in route.light.nodes if n.service is None]
    rows = DeviceOrModuleOpticalPin.objects.in_bulk({n.row for n in nodes})
    for n in nodes:
        row = rows[n.row]
        unit = Unit("module", row.module_id) if row.module_id else Unit("device", row.device_id)
        if row.pin_id:
            result.pins.add((unit, row.pin_id))
        for kind, pk in (("dcim.frontport", row.front_port_id), ("dcim.rearport", row.rear_port_id),
                         ("dcim.interface", row.interface_id)):
            if pk:
                result.lanes.add((kind, pk, row.position))
        if n.via_cable:
            result.cables.add(n.via_cable)
        if n.via_port_mapping:
            result.mappings.add(n.via_port_mapping)
        if n.via_link:
            result.links.add((unit, n.via_link))
        if n.via_cross_connect:
            result.cross_connects.add(("optical", n.via_cross_connect))
    return result

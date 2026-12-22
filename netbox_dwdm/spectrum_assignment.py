"""
Spectrum assignment (docs/design/path-computation.md §5): routes regardless of frequency, each with
the bands that fit on it; the band a person (or first fit) picks is then checked like any band.

Light is linear in frequency: following the light of a route once on the whole spectrum gives, for
every row it reaches, the frequencies that reach it. A frequency is usable when it arrives at both
far ends, and nowhere it reaches is it taken (another service's claim, the light itself twice, a
loop, another service's WSS slot, a slot already set on a pin a new cross-connect uses). What
depends on the exact band (the flex-grid slot around it, decision 15) is checked when it is chosen.
"""

import itertools

from django.conf import settings

from .choices import BlockTypeChoices
from .routing import (
    INF,
    START,
    WAY_LIMIT,
    Network,
    Request,
    Way,
    _route,
    inter,
    k_default,
    options,
    roots,
    simulate,
    through_new,
    verdict,
)
from .models import FLEX_GRID_ANCHOR, FLEX_GRID_CENTRE_STEP

C_BAND = (191_300_000, 196_100_000)


def window():
    """The spectrum bands are looked for in: `spectrum_window` (MHz), the C band by default."""
    w = settings.PLUGINS_CONFIG.get("netbox_dwdm", {}).get("spectrum_window")
    return tuple(w) if w else C_BAND


# -- sets of frequencies: sorted, disjoint [(lo, hi)] ---------------------------------------------

def minus(ranges, cut):
    """`ranges` without `cut` (a range, None bounds unbounded)."""
    if cut is None:
        return ranges
    lo, hi = cut
    out = []
    for a, b in ranges:
        if (hi is not None and hi <= a) or (lo is not None and lo >= b):
            out.append((a, b))
            continue
        if lo is not None and lo > a:
            out.append((a, lo))
        if hi is not None and hi < b:
            out.append((hi, b))
    return out


def within(ranges, cut):
    """`ranges` inside `cut`."""
    out = []
    for r in ranges:
        x = inter(r, cut)
        if x is not None:
            out.append(x)
    return out


def usable(net, request, crossings_light, new_xcs):
    """The frequencies a route (followed on the whole window) can carry, both ways: [(lo, hi)]."""
    light = crossings_light
    free = [window()]
    for from_a in (True, False):
        # what arrives at the far end (two arrivals of one frequency are cut below: twice on one row)
        arrived = []
        for j in light.arrivals.get(from_a, ()):
            arrived += within(free, light.nodes[j].rng)
        free = sorted(set(arrived))
    seen = {}
    for n in light.nodes:
        if n.service is not None:
            continue
        if n.looped:
            free = minus(free, n.rng)
        for rng, *_ in net.claims.get(n.row, ()):
            free = minus(free, inter(rng, n.rng))
        for other in seen.get(n.row, ()):
            free = minus(free, inter(other, n.rng))
        seen.setdefault(n.row, []).append(n.rng)
        if n.via_cross_connect is not None:
            xc = net.xc(n.via_cross_connect)
            if xc.block_type == BlockTypeChoices.TYPE_WSS and request.service not in xc.services:
                free = minus(free, n.rng)  # through another service's slot (decision 10)
    for x in new_xcs:
        if x.block_type != BlockTypeChoices.TYPE_WSS:
            continue
        for other in net.xcs_of(x.unit):
            if other.source_pin_id == x.source_pin_id or other.target_pin_id == x.target_pin_id:
                free = minus(free, other.slot)
        for rng, *_ in net.claims.get(x.in_row, ()):
            free = minus(free, rng)  # a slot never takes in another service's light
    # Other services' light through new cross-connects. Through an OXC it does not depend on the band:
    # it must be clean. Through a WSS it would only go inside the slot, which never takes it in
    # (decision 10): the band keeps off its frequencies, and past the WSS it is not there.
    past_wss = []  # by node, a parent before its children
    for n in light.nodes:
        wss = n.via_new is not None and n.via_new.block_type == BlockTypeChoices.TYPE_WSS
        past_wss.append(wss or (n.parent is not None and past_wss[n.parent]))
        if n.service is None:
            continue
        if past_wss[-1]:
            free = minus(free, n.rng)
        elif n.looped or any(inter(rng, n.rng) for rng, *_ in net.claims.get(n.row, ())):
            return []
    return [r for r in free if r[1] - r[0] >= (request.width or 1)]


def with_band(net, request, crossings, band, z_to_a=None):
    """The route through `crossings` ((in row, out row) pairs) on a band, its slots set, checked; or None."""
    new = []
    for in_row, out_row in crossings:
        row = net.row(in_row)
        chosen = [x for x in options(net, row, band) if x.out_row == out_row]
        if not chosen:
            return None
        new.append(chosen[0])
    req = Request(**{**request.__dict__, "band": band, "z_to_a": z_to_a})
    light = simulate(net, req, new)
    if verdict(net, req, new, light) is not None:
        return None
    return _route(net, req, new, light, band, z_to_a)


def routes_any_band(request, net=None, stats=None):
    """
    Routes regardless of frequency (§5): k candidates, best first, each with `free`, the bands of at
    least `request.width` that fit on it (both ways on one band: a BiDi single fibre needs a band
    each way, asked for explicitly).
    """
    net = net or Network(exclude_service=request.service)
    k = request.k or k_default()
    found, seen = [], set()
    a2z = Way(net, request, True, None, width=request.width)
    z_free = Way(net, request, False, None, width=request.width)
    _p, z_best = z_free.astar((START, 0))
    if z_best == INF:
        return []

    def kth():
        return found[k - 1].cost if len(found) >= k else INF

    for path, ca in a2z.yen(WAY_LIMIT):
        if ca + z_best >= kth() - 1e-9:
            break
        cables = set(itertools.chain.from_iterable(e.cables for e in path))
        z2a = Way(net, request, False, None, width=request.width, allowed_cables=cables)
        for zpath, _cz in z2a.yen(5):
            if set(itertools.chain.from_iterable(e.cables for e in zpath)) != cables:
                continue
            new = sorted({e.xc for e in path if e.xc} | {e.xc for e in zpath if e.xc}, key=lambda x: (x.in_row, x.out_row))
            key = frozenset((x.in_row, x.out_row) for x in new)
            if key in seen:
                continue
            seen.add(key)
            starts = roots(net, request, band=window()) + through_new(net, new)
            light = net.light(starts, new, service=request.service)
            bands = usable(net, request, light, new)
            if not bands:
                continue
            probe = (bands[0][0], bands[0][0] + 1)  # a frequency that fits: its chains are the route's
            found.append(_route(net, request, new, light, probe, None))
            found[-1].band, found[-1].free = None, bands
            found.sort(key=lambda r: r.cost)
            break
    if stats is not None:
        stats.update(expanded=(a2z.expanded, z_free.expanded), queries=net.queries, rows=len(net.rows))
    return found[:k]


def first_fit(request, net=None):
    """The lowest band of `request.width` on the flex grid that has a route, and that route; or (None, None)."""
    net = net or Network(exclude_service=request.service)
    candidates = routes_any_band(request, net)
    width = request.width
    best = None
    for route in candidates:
        for lo, hi in route.free:
            # centres on the 6.25 GHz grid, the band inside the free run
            n = -(-(lo + width // 2 - FLEX_GRID_ANCHOR) // FLEX_GRID_CENTRE_STEP)
            while True:
                centre = FLEX_GRID_ANCHOR + n * FLEX_GRID_CENTRE_STEP
                band = (centre - width // 2, centre + width // 2)
                if band[1] > hi or (best is not None and band[0] >= best[0][0]):
                    break
                checked = with_band(net, request, route.crossings, band)
                if checked is not None:
                    best = (band, checked)
                    break
                n += 1
    return best if best else (None, None)

"""
An exhaustive oracle for the routing tests (docs/design/path-computation.md §11.1), independent of
the engine's search: for each way, every set of new cross-connects, by branching on every switch
`in` row the light reaches whole (each possible cross-connect there, or none; more cross-connects
only add light, so a conflict prunes the branch); then every pair, checked together. Small networks
only.
"""

import itertools

from netbox_dwdm.routing import _route, options, simulate, verdict


class TooBig(Exception):
    pass


def oracle_way(net, request, from_a, limit):
    band = request.band_of(from_a)
    solutions, count = [], [0]

    def dfs(chosen, decided):
        count[0] += 1
        if count[0] > limit:
            raise TooBig
        light = simulate(net, request, chosen, ways=(from_a,))
        if light.conflicts:
            return
        if verdict(net, request, chosen, light, ways=(from_a,)) is None:
            solutions.append(tuple(chosen))
            return
        for n in light.nodes:
            row = net.row(n.row)
            if n.service is not None or n.row in decided or not row.switch_in or n.rng != band:
                continue
            if n.heading not in (None, "in"):
                continue
            choices = options(net, row, band)
            if not choices:
                continue
            for x in choices:
                dfs([*chosen, x], decided | {n.row})
            dfs(chosen, decided | {n.row})
            return

    dfs([], frozenset())
    return solutions, count[0]


def oracle(net, request, limit=20_000):
    """Every minimal, symmetric route, best first: [(cost, hops, frozenset of new cross-connects)]."""
    a, na = oracle_way(net, request, True, limit)
    z, nz = oracle_way(net, request, False, limit)
    found = {}
    for xa, xz in itertools.product(a, z):
        new = frozenset(xa) | frozenset(xz)
        if new in found:
            continue
        light = simulate(net, request, list(new))
        if verdict(net, request, list(new), light):
            continue
        route = _route(net, request, list(new), light, request.band, request.z_to_a)
        chains = [light.chain(i) for i in (
            next(i for i in light.arrivals[f] if light.nodes[i].rng[0] <= request.band_of(f)[0]
                 and request.band_of(f)[1] <= light.nodes[i].rng[1]) for f in (True, False))]
        cables = [{n.via_cable for prev, n in zip(c, c[1:])
                   if n.via_cable is not None and net.row(prev.row).site_id != net.row(n.row).site_id} for c in chains]
        if cables[0] != cables[1]:
            continue  # always symmetric
        found[new] = (route.cost, route.hops)
    return sorted(((c, h, n) for n, (c, h) in found.items()), key=lambda s: (s[0], s[1])), na + nz

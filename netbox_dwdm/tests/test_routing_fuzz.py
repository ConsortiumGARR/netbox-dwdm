"""
Random networks (docs/design/path-computation.md §11): every kind of node and span mixed, random
services already there, random requests, each checked like the scenarios (the oracle, the database,
other services). `ROUTING_FUZZ_SEEDS` networks (5 by default; the stress test ran 60). Slow: run by
`make test-all`, not `make test`.
"""

import os
import random

from dcim.models import Cable, FrontPort, RearPort
from django.db import transaction
from django.test import tag

from netbox_dwdm.routing import Request, create_service, routes

from .kits import Kit
from .oracle import TooBig
from .test_installed import at_commit
from .test_routing import RoutingTestCase

SEEDS = int(os.environ.get("ROUTING_FUZZ_SEEDS", "5"))


BANDS = [
    (193_075_000, 193_125_000), (193_125_000, 193_175_000), (193_275_000, 193_325_000),
    (193_090_000, 193_110_000),  # narrow, its flex slot is wider
    (193_110_000, 193_112_500),  # in the guard band of the narrow one
    (193_050_000, 193_150_000),  # wide, over the first two
    (193_200_000, 193_237_500),
]


def build(rng, tag):
    kit = Kit(tag)
    n = rng.randint(3, 6)
    # a random connected graph, degree <= 3
    edges = set()
    for i in range(1, n):
        j = rng.randrange(i)
        edges.add((j, i))
    for _ in range(rng.randint(0, n)):
        a, b = rng.sample(range(n), 2)
        if a > b:
            a, b = b, a
        deg = lambda x: sum(1 for e in edges if x in e)  # noqa: E731
        if deg(a) < 3 and deg(b) < 3:
            edges.add((a, b))  # parallel edges stay one (a set), distinct pairs only
    edges = sorted(edges)
    deg = {i: sum(1 for e in edges if i in e) for i in range(n)}
    nodes, ports_used, ends = {}, {i: 0 for i in range(n)}, []
    for i in range(n):
        site = kit.site(f"s{i}")
        kind = rng.choice(["rs", "rs", "bs", "mcs"])
        if deg[i] >= 2 and rng.random() < 0.15:
            t = kit.fibre_switch(deg[i])
            nodes[i] = ("fs", kit.device(f"fs{i}", t, site))
            continue
        if deg[i] == 1 and rng.random() < 0.2:
            t = kit.awg_terminal([BANDS[0], BANDS[1]])
            dev = kit.device(f"awg{i}", t, site)
            nodes[i] = ("awg", dev)
            ends += [(dev, "CH1"), (dev, "CH2")]
            continue
        t = kit.roadm(deg[i], 2, kind=kind, grid=rng.choice(["itu-flex", "itu-flex", "free"]))
        dev = kit.device(f"r{i}", t, site)
        nodes[i] = (kind, dev)
        ends.append((dev, "AD1"))
        if rng.random() < 0.3:  # a BiDi client on AD2, through a circulator
            c = kit.device(f"c{i}", kit.circulator(), site)
            kit.cable(c, "CL", dev, "AD2")
            ends.append((c, "COM"))
        else:
            ends.append((dev, "AD2"))

    def line_port(i):
        kind, dev = nodes[i]
        ports_used[i] += 1
        if kind == "fs":
            return dev, f"P{ports_used[i]}"
        return dev, "L1" if kind == "awg" else f"L{ports_used[i]}"

    for a, b in edges:
        (da, pa), (db, pb) = line_port(a), line_port(b)
        span = rng.choices(["plain", "ila", "bidi", "odf"], [6, 2, 1, 2])[0]
        sa, sb = da.site, db.site
        if span == "plain":
            kit.cable(da, pa, db, pb)
        elif span == "ila":
            pb_ = rng.choice([None, (193_200_000, 196_100_000), (191_300_000, 193_150_000)])
            ila = kit.device(f"ila{a}{b}", kit.ila(pb_), kit.site(f"i{a}{b}"))
            kit.cable(da, pa, ila, "W")
            kit.cable(ila, "E", db, pb)
        elif span == "bidi":
            c1, c2 = kit.device(f"ca{a}{b}", kit.circulator(), sa), kit.device(f"cb{a}{b}", kit.circulator(), sb)
            kit.cable(da, pa, c1, "CL")
            kit.cable(c1, "COM", c2, "COM")
            kit.cable(c2, "CL", db, pb)
        else:
            o1, o2 = kit.odf(sa, f"oa{a}{b}", 4), kit.odf(sb, f"ob{a}{b}", 4)
            k = rng.randint(1, 4)
            kit.cable(da, pa, o1, f"F{k}")
            kit.cable(o2, f"F{k}", db, pb)
            Cable(a_terminations=[RearPort.objects.get(device=o1, name="R")],
                  b_terminations=[RearPort.objects.get(device=o2, name="R")]).save()
    return ends, edges, nodes


def request_of(a, z, band, z_to_a):
    return Request(a_port=FrontPort.objects.get(device=a[0], name=a[1]).pk,
                   z_port=FrontPort.objects.get(device=z[0], name=z[1]).pk, band=band, z_to_a=z_to_a)



class Rollback(Exception):
    pass


@tag("slow")
class FuzzTest(RoutingTestCase):
    def test_random_networks(self):
        failures, skipped, counted = [], 0, 0
        for seed in range(SEEDS):
            rng = random.Random(seed)
            try:
                with transaction.atomic():
                    ends, _edges, _nodes = build(rng, f"f{seed}")
                    at_commit()
                    for s in range(rng.randint(1, 5)):
                        a, z = rng.sample(ends, 2)
                        req = request_of(a, z, rng.choice(BANDS), rng.choice(BANDS) if rng.random() < 0.3 else None)
                        found = routes(req)
                        if found:
                            create_service(req, rng.choice(found), name=f"F{seed}-{s}")
                    at_commit()
                    for q in range(5):
                        a, z = rng.sample(ends, 2)
                        band = rng.choice(BANDS)
                        z_to_a = rng.choice(BANDS) if rng.random() < 0.3 else None
                        if "COM" in (a[1], z[1]) and rng.random() < 0.8:
                            z_to_a = rng.choice([b for b in BANDS if b[1] <= band[0] or b[0] >= band[1]])
                        counted += 1
                        try:
                            self.check(request_of(a, z, band, z_to_a), oracle_limit=1_500)
                        except TooBig:
                            skipped += 1
                        except AssertionError as error:
                            failures.append(f"seed {seed} request {q}: {error}")
                    raise Rollback
            except Rollback:
                pass
        self.assertEqual(failures, [], f"{len(failures)} of {counted} requests ({skipped} too big for the oracle)")

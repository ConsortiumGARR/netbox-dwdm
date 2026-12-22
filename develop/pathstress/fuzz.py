"""
Random networks: every kind of node and span mixed, random services already there, random requests.
Each request is checked like the scenarios: oracle, database, other services.
"""

import os
import random
import time

from dcim.models import Cable, FrontPort, RearPort
from django.db import transaction
from django.test import TestCase

from netbox_dwdm.tests.test_installed import at_commit

from .engine import Net, Spec, oracle, routes
from .kits import Kit
from .tests import REPORT, Rollback, apply, chain_state, sim_claims, verify

BANDS = [
    (193_075_000, 193_125_000), (193_125_000, 193_175_000), (193_275_000, 193_325_000),
    (193_090_000, 193_110_000),  # narrow, its flex slot is wider
    (193_110_000, 193_112_500),  # in the guard band of the narrow one
    (193_050_000, 193_150_000),  # wide, over the first two
    (193_200_000, 193_237_500),
]
SEEDS = int(os.environ.get("FUZZ_SEEDS", "40"))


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


def spec_of(a, z, band, z_to_a):
    return Spec(FrontPort.objects.get(device=a[0], name=a[1]).pk, 1, FrontPort.objects.get(device=z[0], name=z[1]).pk, 1,
                band, z_to_a)


class Fuzz(TestCase):
    def test_fuzz(self):
        totals = {"requests": 0, "routes": 0, "none": 0, "oracle_skipped": 0, "fail": 0, "services": 0,
                  "plugin_rule_differs": 0, "spill_predicted": 0}
        failures = []
        t0 = time.perf_counter()
        for seed in range(SEEDS):
            rng = random.Random(seed)
            try:
                with transaction.atomic():
                    ends, edges, nodes = build(rng, f"f{seed}")
                    at_commit()
                    # services already there
                    for s in range(rng.randint(1, 5)):
                        a, z = rng.sample(ends, 2)
                        band = rng.choice(BANDS)
                        z_to_a = rng.choice(BANDS) if rng.random() < 0.3 else None
                        sp = spec_of(a, z, band, z_to_a)
                        found = routes(Net(), sp, k=2)
                        if found:
                            apply(sp, rng.choice(found), f"F{seed}-{s}")
                            totals["services"] += 1
                    # requests
                    for q in range(5):
                        a, z = rng.sample(ends, 2)
                        band = rng.choice(BANDS)
                        z_to_a = rng.choice(BANDS) if rng.random() < 0.3 else None
                        if "COM" in (a[1], z[1]) and rng.random() < 0.8:  # BiDi ends mostly get two bands
                            z_to_a = rng.choice([b for b in BANDS if b[1] <= band[0] or b[0] >= band[1]])
                        symmetric = rng.random() < 0.8
                        sp = spec_of(a, z, band, z_to_a)
                        totals["requests"] += 1
                        problems = self.one(sp, symmetric, totals)
                        if problems:
                            totals["fail"] += 1
                            failures.append(f"seed {seed} req {q} {a[0].name}/{a[1]}→{z[0].name}/{z[1]} {band} {z_to_a} "
                                            f"sym={symmetric}: {problems}")
                    raise Rollback()
            except Rollback:
                pass
        line = (f"{'FAIL' if failures else 'ok  '} fuzz {SEEDS} networks: {totals} in {time.perf_counter() - t0:.0f}s")
        REPORT.append(line + "".join(f"\n       - {f}" for f in failures[:20]))
        print(REPORT[-1])
        self.assertEqual(failures, [])

    def one(self, sp, symmetric, totals):
        problems = []
        found = routes(Net(), sp, k=3, symmetric=symmetric)
        try:
            sols, _n = oracle(Net(), sp, symmetric=symmetric, limit=20_000)
            if bool(sols) != bool(found):
                problems.append(f"oracle {len(sols)} vs engine {len(found)}")
            elif sols and int(sols[0][0] + 1e-9) != int(found[0].cost + 1e-9):
                problems.append(f"best hops oracle {sols[0][0]:.6f} engine {found[0].cost:.6f}")
            elif sols and abs(sols[0][0] - found[0].cost) > 1e-9:
                totals["tiebreak_differs"] = totals.get("tiebreak_differs", 0) + 1
            elif len(found) < min(3, len(sols)):
                problems.append(f"engine {len(found)} routes, oracle {len(sols)}")
        except RuntimeError:
            totals["oracle_skipped"] += 1
        totals["routes" if found else "none"] += 1
        for i, r in enumerate(found):
            state, issues, db, changed = verify(sp, r)
            if state == "refused":
                problems.append(f"route {i} refused: {issues}")
                continue
            if changed["chain"] != "complete":
                problems.append(f"route {i} not complete: {issues}")
            if state != "complete" or changed["plugin"]:
                totals["plugin_rule_differs"] += 1
            if changed["state"] or changed["removed"]:
                problems.append(f"route {i} changes others: {changed['state']} removed {len(changed['removed'])}")
            predicted = {(c.svc, c.row, c.rng[0], c.rng[1], c.from_a) for c in r.light.claims if c.svc is not None}
            if changed["added"] != predicted:
                problems.append(f"route {i} others' new claims db {len(changed['added'])} predicted {len(predicted)}")
            elif predicted:
                totals["spill_predicted"] += 1
            if db != sim_claims(r):
                problems.append(f"route {i} claims differ")
        return problems

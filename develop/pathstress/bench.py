"""
Scale: a W×H grid of route-and-select ROADMs (amplified, 2 add/drop ports each). How much of the
network one request reads, as the network grows: a fixed-distance request in the middle, and a
corner-to-corner one.
"""

import os
import time

from django.db import connection
from django.test import TestCase

from netbox_dwdm.tests.test_installed import at_commit

from .engine import Net, routes
from .kits import Kit
from .tests import REPORT, apply, spec, verify

SIZES = [int(x) for x in os.environ.get("BENCH_SIZES", "3,6,10").split(",")]
B1 = (193_075_000, 193_125_000)


class Bench(TestCase):
    def test_bench(self):
        for size in SIZES:
            self.grid(size)

    def grid(self, n):
        t0 = time.perf_counter()
        kit = Kit(f"g{n}")
        nodes = {}
        for x in range(n):
            for y in range(n):
                deg = sum(1 for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)) if 0 <= x + dx < n and 0 <= y + dy < n)
                nodes[x, y] = kit.device(f"n{x}-{y}", kit.roadm(deg, 2), kit.site(f"{x}-{y}"))
        used = {k: 0 for k in nodes}

        def port(k):
            used[k] += 1
            return f"L{used[k]}"

        for x in range(n):
            for y in range(n):
                for dx, dy in ((1, 0), (0, 1)):
                    if (x + dx, y + dy) in nodes:
                        kit.cable(nodes[x, y], port((x, y)), nodes[x + dx, y + dy], port((x + dx, y + dy)))
        at_commit()
        build = time.perf_counter() - t0
        with connection.cursor() as c:
            c.execute("SELECT count(*) FROM netbox_dwdm_deviceormoduleopticalpin r JOIN dcim_device d ON d.id = r.device_id "
                      "JOIN dcim_site s ON s.id = d.site_id WHERE s.name LIKE %s", [f"g{n}-%"])
            total = c.fetchone()[0]
        mid = n // 2
        cases = [("3 hops, middle", (mid - 1, mid - 1), (mid, mid + 1) if n > 2 else (1, 1)),
                 ("corner to corner", (0, 0), (n - 1, n - 1))]
        # some load: services along the first row on B1
        for x in range(n - 1):
            sp = spec((nodes[x, 0], "AD2"), (nodes[x + 1, 0], "AD2"), B1)
            found = routes(Net(), sp, k=1)
            if found:
                apply(sp, found[0], f"G{n}-{x}")
        for label, a, z in cases:
            sp = spec((nodes[a], "AD1"), (nodes[z], "AD1"), B1)
            for k in (1, 3):
                net, st = Net(), {}
                t = time.perf_counter()
                found = routes(net, sp, k=k, stats=st)
                t = time.perf_counter() - t
                ok = all(verify(sp, r)[0] == "complete" for r in found)
                line = (f"{'ok  ' if found and ok else 'FAIL'} bench {n}x{n} ({n * n} sites, {total} installed rows) {label} k={k}: "
                        f"{len(found)} routes cost {[round(r.cost, 3) for r in found]} in {t * 1000:.0f} ms, "
                        f"{st['queries']} queries, {st['rows_loaded']} rows read ({100 * st['rows_loaded'] / total:.1f}%), "
                        f"expanded {st['a2z_expanded']}+{st.get('z2a_expanded')} (build {build:.0f}s)")
                REPORT.append(line)
                print(line)

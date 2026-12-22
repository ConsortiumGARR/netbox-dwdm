"""
How path computation scales (docs/design/path-computation.md §10): builds an N×N grid of
route-and-select ROADMs (amplified, two add/drop ports each, one site each, sites named
"bench<N>-x-y"), lights a row of services, then times routes of 3 hops, 10 hops and corner to
corner, and says how much of the network each one read. Every route found is checked by the
database in a savepoint. Run it on a copy of a database, never on one in use:

    python manage.py dwdm_routing_bench --size 30
    python manage.py dwdm_routing_bench --size 30 --delete
"""

import time

from dcim.models import Device, Site
from django.core.management.base import BaseCommand
from django.db import connection, transaction

B1 = (193_075_000, 193_125_000)


class Command(BaseCommand):
    help = "Build a grid of ROADMs and time path computation on it."

    def add_arguments(self, parser):
        parser.add_argument("--size", type=int, default=10)
        parser.add_argument("--delete", action="store_true", help="Delete the grid of this size.")

    def handle(self, size, delete, **options):
        tag = f"bench{size}"
        if delete:
            with transaction.atomic():
                Device.objects.filter(name__startswith=f"{tag}-").delete()
                Site.objects.filter(name__startswith=f"{tag}-").delete()
            self.stdout.write(f"Deleted {tag}.")
            return
        nodes = self.build(tag, size)
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM netbox_dwdm_deviceormoduleopticalpin")
            total = cursor.fetchone()[0]
        mid = size // 2
        cases = [("3 hops", (mid - 1, mid - 1), (mid, mid + 1)),
                 ("10 hops", (max(mid - 3, 0), max(mid - 3, 0)), (min(mid + 2, size - 1), min(mid + 2, size - 1))),
                 (f"corner to corner ({2 * (size - 1)} hops)", (0, 0), (size - 1, size - 1))]
        for label, a, z in cases:
            self.time(label, nodes[a], nodes[z], total)

    def build(self, tag, size):
        from netbox_dwdm.tests.kits import Kit

        kit = Kit(tag)
        nodes = {}
        started = time.perf_counter()
        for x in range(size):
            for y in range(size):
                name = f"{tag}-n{x}-{y}"
                existing = Device.objects.filter(name=name).first()
                if existing:
                    nodes[x, y] = existing
                    continue
                degree = sum(1 for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)) if 0 <= x + dx < size and 0 <= y + dy < size)
                with transaction.atomic():
                    nodes[x, y] = kit.device(f"n{x}-{y}", kit.roadm(degree, 2), kit.site(f"{x}-{y}"))
        used = dict.fromkeys(nodes, 0)
        for x in range(size):
            for y in range(size):
                for dx, dy in ((1, 0), (0, 1)):
                    if (x + dx, y + dy) not in nodes:
                        continue
                    used[x, y] += 1
                    used[x + dx, y + dy] += 1
                    a, b = f"L{used[x, y]}", f"L{used[x + dx, y + dy]}"
                    if not kit.port(nodes[x, y], a).cable_id:
                        with transaction.atomic():
                            kit.cable(nodes[x, y], a, nodes[x + dx, y + dy], b)
        self.stdout.write(f"{size}×{size} grid ready in {time.perf_counter() - started:.0f} s")
        return nodes

    def time(self, label, a, z, total):
        from dcim.models import FrontPort

        from netbox_dwdm import routing

        request = routing.Request(
            a_port=FrontPort.objects.get(device=a, name="AD1").pk, z_port=FrontPort.objects.get(device=z, name="AD1").pk,
            band=B1, k=3,
        )
        stats = {}
        net = routing.Network()
        started = time.perf_counter()
        found = routing.routes(request, net=net, stats=stats)
        elapsed = time.perf_counter() - started
        checked = all(self.accepted(request, r) for r in found)
        self.stdout.write(
            f"{label}: {len(found)} routes, {found[0].hops if found else '-'} hops, {elapsed:.2f} s, "
            f"{stats['queries']} queries, {stats['rows']} rows read of {total} ({100 * stats['rows'] / total:.1f} %), "
            f"{'all accepted by the database' if checked else 'NOT ACCEPTED'}"
        )

    @staticmethod
    def accepted(request, route):
        from netbox_dwdm import routing
        from netbox_dwdm.services import state_of

        class Rollback(Exception):
            pass

        try:
            with transaction.atomic():
                svc = routing.create_service(request, route, name="bench-probe")
                with connection.cursor() as cursor:
                    cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                ok = state_of(svc).complete
                raise Rollback
        except Rollback:
            return ok

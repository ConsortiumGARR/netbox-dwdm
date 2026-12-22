"""
Path computation (docs/design/path-computation.md). Every route the engine gives is written in a
savepoint and must be accepted by the database, complete, with exactly the claims the engine
predicted; other services keep their state and gain exactly the claims it predicted.
"""

from django.db import transaction
from django.test import TestCase, tag

from netbox_dwdm.models import OpticalSpectrumService, SpectrumClaim
from netbox_dwdm.routing import Network, Request, roots

from .kits import Kit
from .test_installed import at_commit

B1 = (193_075_000, 193_125_000)
B2 = (193_125_000, 193_175_000)
B3 = (193_275_000, 193_325_000)


def service(name, band, a, z, z_to_a=None):
    from dcim.models import FrontPort

    return OpticalSpectrumService.objects.create(
        name=name, frequency_start=band[0], frequency_end=band[1],
        z_to_a_frequency_start=z_to_a[0] if z_to_a else None, z_to_a_frequency_end=z_to_a[1] if z_to_a else None,
        a_front_port=FrontPort.objects.get(device=a[0], name=a[1]),
        z_front_port=FrontPort.objects.get(device=z[0], name=z[1]),
    )


def request_of(svc, **kwargs):
    return Request(
        a_port=svc.a_front_port_id, z_port=svc.z_front_port_id, a_position=svc.a_position, z_position=svc.z_position,
        band=svc.band_a_to_z, z_to_a=svc.band_z_to_a if svc.z_to_a_frequency_start else None, service=svc.pk, **kwargs,
    )


def claims_of(svc):
    return sorted(SpectrumClaim.objects.filter(spectrum_service=svc).values_list(
        "pin_id", "frequency_start", "frequency_end", "from_a"))


class ParityTest(TestCase):
    """The engine's light of a service, with what is set, is exactly the service's claims."""

    def assertParity(self, svc):
        net = Network(exclude_service=svc.pk)
        light = net.light(roots(net, request_of(svc)), service=svc.pk)
        self.assertEqual(light.conflicts, [])
        self.assertEqual(sorted((n.row, n.rng[0], n.rng[1], n.from_a) for n in light.nodes), claims_of(svc))

    def test_multicast_switch_drop_with_spill(self):
        kit = Kit("mcs")
        t = kit.roadm(1, 2, kind="mcs")
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        kit.cable(p, "L1", q, "L1")
        services = []
        for j, band in ((1, B1), (2, B2)):
            s = service(f"S{j}", band, (p, f"AD{j}"), (q, f"AD{j}"))
            for here, there in ((p, q), (q, p)):
                kit.cross_connect(here, f"ADD{j}", "IN", "O1", s)
                kit.cross_connect(here, "MUX1", "A1", "OUT", s, slot=band)
                kit.cross_connect(there, f"DRP{j}", "I1", "OUT", s)
            services.append(s)
        at_commit()
        for s in services:
            self.assertParity(s)

    def test_broadcast_and_select_ring(self):
        kit = Kit("bs")
        t = kit.roadm(2, 1, kind="bs")
        n = [kit.device(f"n{i}", t, kit.site(f"s{i}")) for i in range(3)]
        for i in range(3):
            kit.cable(n[i], "L1", n[(i + 1) % 3], "L2")
        s = service("S", B1, (n[0], "AD1"), (n[1], "AD1"))
        # n0 L1 goes to n1 L2: A→Z out of n0's degree 1, into n1's degree 2
        kit.cross_connect(n[0], "ADD1", "IN", "O1", s, slot=B1)
        kit.cross_connect(n[0], "MUX1", "A1", "OUT", s, slot=B1)
        kit.cross_connect(n[1], "DRP1", "I2", "OUT", s, slot=B1)
        kit.cross_connect(n[1], "ADD1", "IN", "O2", s, slot=B1)
        kit.cross_connect(n[1], "MUX2", "A1", "OUT", s, slot=B1)
        kit.cross_connect(n[0], "DRP1", "I1", "OUT", s, slot=B1)
        at_commit()
        self.assertParity(s)

    def test_bidi_ends_on_circulators_and_patch_panels(self):
        from dcim.models import Cable, RearPort

        kit = Kit("bidi")
        t, c = kit.roadm(1, 1), kit.circulator()
        x, y = kit.device("x", t, kit.site("x")), kit.device("y", t, kit.site("y"))
        cx, cy = kit.device("cx", c, kit.site("x")), kit.device("cy", c, kit.site("y"))
        ox, oy = kit.odf(kit.site("x"), "ox", 4), kit.odf(kit.site("y"), "oy", 4)
        kit.cable(x, "L1", ox, "F3")
        kit.cable(oy, "F3", y, "L1")
        Cable(a_terminations=[RearPort.objects.get(device=ox, name="R")],
              b_terminations=[RearPort.objects.get(device=oy, name="R")]).save()
        kit.cable(cx, "CL", x, "AD1")
        kit.cable(cy, "CL", y, "AD1")
        s = service("S", B1, (cx, "COM"), (cy, "COM"), z_to_a=B2)
        for here, band in ((x, B1), (y, B2)):
            kit.cross_connect(here, "ADD1", "IN", "O1", s, slot=band)
            kit.cross_connect(here, "MUX1", "A1", "OUT", s, slot=band)
        for here, band in ((y, B1), (x, B2)):
            kit.cross_connect(here, "DMX1", "IN", "D1", s, slot=band)
            kit.cross_connect(here, "DRP1", "I1", "OUT", s, slot=band)
        at_commit()
        self.assertParity(s)

    def test_cards_in_bays_and_a_backplane(self):
        from dcim.models import FrontPort, Module

        kit = Kit("mod")
        t = kit.roadm(1, 1)
        chassis_t, card_t = kit.modular_roadm(2)
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        m = kit.device("m", chassis_t, kit.site("m"))
        cards = kit.install_cards(m, card_t)
        at_commit()
        kit.cable(p, "L1", m, FrontPort.objects.get(device=m, name="S1-LINE"))
        kit.cable(m, FrontPort.objects.get(device=m, name="S2-LINE"), q, "L1")
        s = service("S", B1, (p, "AD1"), (q, "AD1"))
        c1, c2 = (Module.objects.get(pk=c.pk) for c in cards)
        for here, there in ((p, q), (q, p)):
            kit.cross_connect(here, "ADD1", "IN", "O1", s, slot=B1)
            kit.cross_connect(here, "MUX1", "A1", "OUT", s, slot=B1)
            kit.cross_connect(there, "DMX1", "IN", "D1", s, slot=B1)
            kit.cross_connect(there, "DRP1", "I1", "OUT", s, slot=B1)
        kit.cross_connect(c1, "DMX", "IN", "O2", s, slot=B1)
        kit.cross_connect(c2, "MUX", "I1", "OUT", s, slot=B1)
        kit.cross_connect(c2, "DMX", "IN", "O1", s, slot=B1)
        kit.cross_connect(c1, "MUX", "I2", "OUT", s, slot=B1)
        at_commit()
        self.assertParity(s)


class Rollback(Exception):
    pass


class RoutingTestCase(TestCase):
    """Builds requests, checks the engine against the oracle and every route against the database."""

    def req(self, a, z, band=None, z_to_a=None, **kwargs):
        from dcim.models import FrontPort

        return Request(
            a_port=FrontPort.objects.get(device=a[0], name=a[1]).pk,
            z_port=FrontPort.objects.get(device=z[0], name=z[1]).pk,
            band=band, z_to_a=z_to_a, **kwargs,
        )

    @staticmethod
    def others():
        from netbox_dwdm.services import state_of

        return {
            s.pk: (state_of(s).state, set(SpectrumClaim.objects.filter(spectrum_service=s).values_list(
                "pin_id", "frequency_start", "frequency_end", "from_a")))
            for s in OpticalSpectrumService.objects.all()
        }

    def verify(self, request, route):
        """Written in a savepoint: accepted, complete, the predicted claims, others unharmed."""
        from netbox_dwdm.routing import create_service
        from netbox_dwdm.services import state_of

        try:
            with transaction.atomic():
                before = self.others()
                svc = create_service(request, route, name="probe")
                at_commit()
                state = state_of(svc)
                self.assertTrue(state.complete, state.issues)
                ours = sorted((n.row, n.rng[0], n.rng[1], n.from_a) for n in route.light.nodes if n.service is None)
                self.assertEqual(claims_of(svc), ours)
                after = self.others()
                predicted = {(n.service, n.row, n.rng[0], n.rng[1], n.from_a) for n in route.light.nodes if n.service}
                added = {(pk, *c) for pk in before for c in after[pk][1] - before[pk][1]}
                removed = {(pk, *c) for pk in before for c in before[pk][1] - after[pk][1]}
                self.assertEqual(added, predicted)
                self.assertEqual(removed, set())
                self.assertEqual({pk: v[0] for pk, v in before.items()}, {pk: after[pk][0] for pk in before})
                raise Rollback
        except Rollback:
            pass

    def check(self, request, expect=None, use_oracle=True, commit_as=None, oracle_limit=20_000):
        from netbox_dwdm.routing import create_service, routes

        from .oracle import oracle

        found = routes(request)
        if use_oracle:
            solutions, _n = oracle(Network(exclude_service=request.service), request, limit=oracle_limit)
            self.assertEqual(bool(solutions), bool(found), "the oracle and the engine disagree on whether a route exists")
            if solutions:
                self.assertEqual(found[0].hops, solutions[0][1], "the first route has the fewest hops")
                keys = {s[2] for s in solutions}
                for r in found:
                    self.assertIn(frozenset(r.new), keys)
                self.assertGreaterEqual(len(found), min(request.k or 5, len(solutions)))
        if expect is not None:
            self.assertEqual(len(found), expect)
        for r in found:
            self.verify(request, r)
        if commit_as and found:
            create_service(request, found[0], name=commit_as)
            at_commit()
        return found


@tag("slow")
class ScenarioTest(RoutingTestCase):
    """The stress scenarios (docs/design/path-computation.md §11.2). Slow (the oracle): `make test-all`."""

    def ring(self, kind, n=4, ads=2, tag="ring"):
        kit = Kit(tag)
        t = kit.roadm(2, ads, kind=kind)
        nodes = [kit.device(f"n{i}", t, kit.site(f"S{i}")) for i in range(1, n + 1)]
        for i in range(n):
            kit.cable(nodes[i], "L1", nodes[(i + 1) % n], "L2")
        return kit, nodes

    def test_line_route_and_select(self):
        kit = Kit("t01")
        t = kit.roadm(2, 2)
        a, b, c = (kit.device(x, t, kit.site(x)) for x in "abc")
        kit.cable(a, "L1", b, "L2")
        kit.cable(b, "L1", c, "L2")
        [route] = self.check(self.req((a, "AD1"), (c, "AD1"), B1), 1)
        self.assertEqual(route.hops, 2)
        self.assertEqual(route.sites, [a.site_id, b.site_id, c.site_id])
        self.assertEqual(len(route.new), 12)

    def test_ring_route_and_select(self):
        kit, n = self.ring("rs")
        self.check(self.req((n[0], "AD1"), (n[2], "AD1"), B1), 2)
        self.check(self.req((n[0], "AD2"), (n[1], "AD2"), B1), commit_as="S0")
        [route] = self.check(self.req((n[0], "AD1"), (n[2], "AD1"), B1), 1)
        self.assertNotIn(n[1].site_id, route.sites)

    def test_ring_broadcast_and_select(self):
        kit, n = self.ring("bs")
        self.check(self.req((n[0], "AD1"), (n[2], "AD1"), B1), 2)
        self.check(self.req((n[0], "AD2"), (n[1], "AD2"), B1), commit_as="S0")
        self.check(self.req((n[0], "AD1"), (n[2], "AD1"), B1), 1)

    def test_multicast_switch_cdc(self):
        kit, n = self.ring("mcs", n=3, ads=3)
        self.check(self.req((n[0], "AD1"), (n[1], "AD1"), B1), commit_as="S1")
        self.check(self.req((n[0], "AD2"), (n[2], "AD1"), B1), commit_as="S2")
        self.check(self.req((n[0], "AD3"), (n[1], "AD2"), B1), 0)
        routes = self.check(self.req((n[0], "AD3"), (n[1], "AD2"), B2))
        self.assertTrue(routes[0].others, "its drop lets S1's light in, as spill")

    def test_colored_awg(self):
        kit = Kit("t05")
        t = kit.awg_terminal([B1, B2])
        x, y = kit.device("x", t, kit.site("x")), kit.device("y", t, kit.site("y"))
        kit.cable(x, "L1", y, "L1")
        self.check(self.req((x, "CH1"), (y, "CH1"), B1), 1)
        self.check(self.req((x, "CH1"), (y, "CH1"), B2), 0)

    def test_bidi_ends(self):
        kit = Kit("t06")
        t, c = kit.roadm(1, 1), kit.circulator()
        x, y = kit.device("x", t, kit.site("x")), kit.device("y", t, kit.site("y"))
        cx, cy = kit.device("cx", c, kit.site("x")), kit.device("cy", c, kit.site("y"))
        kit.cable(x, "L1", y, "L1")
        kit.cable(cx, "CL", x, "AD1")
        kit.cable(cy, "CL", y, "AD1")
        self.check(self.req((cx, "COM"), (cy, "COM"), B1), 0)  # one band both ways on one fibre
        self.check(self.req((cx, "COM"), (cy, "COM"), B1, B2), 1)

    def test_bidi_span(self):
        kit = Kit("t07")
        t, c = kit.roadm(2, 2), kit.circulator()
        p, q, r = (kit.device(s, t, kit.site(s)) for s in "pqr")
        c1, c2 = kit.device("c1", c, kit.site("p")), kit.device("c2", c, kit.site("q"))
        kit.cable(p, "L1", c1, "CL")
        kit.cable(c1, "COM", c2, "COM")
        kit.cable(c2, "CL", q, "L1")
        kit.cable(p, "L2", r, "L1")
        kit.cable(r, "L2", q, "L2")
        [route] = self.check(self.req((p, "AD1"), (q, "AD1"), B1), 1)
        self.assertEqual(route.hops, 2)  # not on the single fibre: one band both ways
        routes = self.check(self.req((p, "AD1"), (q, "AD1"), B1, B2), commit_as="X")
        self.assertEqual(routes[0].hops, 1)
        [route] = self.check(self.req((q, "AD2"), (p, "AD2"), B1, B3), 1)
        self.assertEqual(route.hops, 2)  # X's B1 is on the single fibre

    def test_fibre_switch(self):
        kit = Kit("t08")
        t, fs_t = kit.roadm(1, 2), kit.fibre_switch(3)
        p, q, r = (kit.device(s, t, kit.site(s)) for s in "pqr")
        fs = kit.device("fs", fs_t, kit.site("f"))
        kit.cable(p, "L1", fs, "P1")
        kit.cable(fs, "P2", q, "L1")
        kit.cable(fs, "P3", r, "L1")
        self.check(self.req((p, "AD1"), (q, "AD1"), B1), 1, commit_as="X")
        [route] = self.check(self.req((p, "AD2"), (q, "AD2"), B2), 1)
        self.assertEqual(len(route.shared), 2, "X's two OXC cross-connects are shared")
        self.check(self.req((p, "AD2"), (r, "AD1"), B2), 0)  # p's fibre already goes to q
        self.check(self.req((p, "AD2"), (q, "AD2"), B1), 0)  # X's band

    def test_guard_band(self):
        kit = Kit("t09")
        t = kit.roadm(1, 2, kind="mcs")
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        kit.cable(p, "L1", q, "L1")
        self.check(self.req((p, "AD1"), (q, "AD1"), (193_090_000, 193_110_000)), 1, commit_as="X")
        # In X's guard band (its slot is 193.0875–193.1125): its light would go through X's slot.
        self.check(self.req((p, "AD2"), (q, "AD2"), (193_110_000, 193_112_500)), 0)
        self.check(self.req((p, "AD2"), (q, "AD2"), (193_112_500, 193_125_000)), 1)

    def test_a_site_crossed_twice(self):
        kit = Kit("t10")
        t1, t2 = kit.roadm(1, 1), kit.roadm(2, 1)
        p, q = kit.device("p", t1, kit.site("P")), kit.device("q", t1, kit.site("Q"))
        r1, r2 = kit.device("r1", t2, kit.site("S")), kit.device("r2", t2, kit.site("S"))
        rt = kit.device("rt", t2, kit.site("T"))
        kit.cable(p, "L1", r1, "L1")
        kit.cable(r1, "L2", rt, "L1")
        kit.cable(rt, "L2", r2, "L1")
        kit.cable(r2, "L2", q, "L1")
        [route] = self.check(self.req((p, "AD1"), (q, "AD1"), B1), 1)
        self.assertEqual(route.hops, 4)
        self.assertEqual(route.sites.count(r1.site_id), 2)

    def test_parallel_fibres(self):
        kit = Kit("t11")
        t = kit.roadm(2, 1)
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        kit.cable(p, "L1", q, "L1")
        kit.cable(p, "L2", q, "L2")
        self.check(self.req((p, "AD1"), (q, "AD1"), B1), 2)

    def test_amplifier_passband(self):
        kit = Kit("t12")
        t = kit.roadm(2, 1)
        ila = kit.ila(passband=(193_200_000, 196_100_000))
        p, q, r, s = (kit.device(x, t, kit.site(x)) for x in "pqrs")
        i = kit.device("i", ila, kit.site("i"))
        kit.cable(p, "L1", i, "W")
        kit.cable(i, "E", q, "L1")
        kit.cable(p, "L2", r, "L1")
        kit.cable(r, "L2", s, "L1")
        kit.cable(s, "L2", q, "L2")
        self.assertEqual(self.check(self.req((p, "AD1"), (q, "AD1"), B1))[0].hops, 3)  # round by r, s
        self.assertEqual(self.check(self.req((p, "AD1"), (q, "AD1"), B3))[0].hops, 2)  # through the ILA

    def test_patch_panels_and_a_trunk(self):
        from dcim.models import Cable, RearPort

        kit = Kit("t13")
        t = kit.roadm(1, 1)
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        op, oq = kit.odf(kit.site("p"), "odf-p", 4), kit.odf(kit.site("q"), "odf-q", 4)
        kit.cable(p, "L1", op, "F2")
        kit.cable(oq, "F2", q, "L1")
        Cable(a_terminations=[RearPort.objects.get(device=op, name="R")],
              b_terminations=[RearPort.objects.get(device=oq, name="R")]).save()
        self.check(self.req((p, "AD1"), (q, "AD1"), B1), 1)

    def test_modular_chassis(self):
        from dcim.models import FrontPort

        kit = Kit("t14")
        t = kit.roadm(1, 1)
        chassis_t, card_t = kit.modular_roadm(2)
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        m = kit.device("m", chassis_t, kit.site("m"))
        kit.install_cards(m, card_t)
        at_commit()
        kit.cable(p, "L1", m, FrontPort.objects.get(device=m, name="S1-LINE"))
        kit.cable(m, FrontPort.objects.get(device=m, name="S2-LINE"), q, "L1")
        [route] = self.check(self.req((p, "AD1"), (q, "AD1"), B1), 1)
        self.assertTrue(any(x.module_id for x in route.new), "cross-connects on the cards")

    def test_colorless_port_many_carriers(self):
        kit = Kit("t15")
        t = kit.roadm(1, 2)
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        kit.cable(p, "L1", q, "L1")
        self.check(self.req((p, "AD1"), (q, "AD1"), B1), 1, commit_as="S1")
        self.check(self.req((p, "AD1"), (q, "AD1"), B2), 1)
        self.check(self.req((p, "AD2"), (q, "AD2"), B1), 0)

    def test_symmetric_only(self):
        kit, n = self.ring("rs", ads=3)
        self.check(self.req((n[0], "AD2"), (n[1], "AD2"), B1, B2), commit_as="Sa")
        self.check(self.req((n[3], "AD2"), (n[0], "AD3"), B1, B2), commit_as="Sb")
        # A→Z can only go by n4, Z→A only by n2: no symmetric route.
        self.check(self.req((n[0], "AD1"), (n[2], "AD1"), B1), 0)

    def test_multicast_switch_add_shared(self):
        kit = Kit("t18")
        t = kit.roadm(1, 1, kind="mcs")
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        kit.cable(p, "L1", q, "L1")
        self.check(self.req((p, "AD1"), (q, "AD1"), B1), 1, commit_as="S1")
        [route] = self.check(self.req((p, "AD1"), (q, "AD1"), B2), 1)
        self.assertEqual(len(route.shared), 4)  # its add and drop OXC cross-connects, both ends

    def test_round_the_ring_back_home(self):
        kit, n = self.ring("rs")
        self.check(self.req((n[0], "AD1"), (n[0], "AD2"), B1), 2)

    def test_constraints(self):
        kit, n = self.ring("rs", n=5)
        site = {d.pk: d.site_id for d in n}
        req = self.req((n[0], "AD1"), (n[2], "AD1"), B1, exclude_sites=frozenset({n[1].site_id}))
        [route] = self.check(req, 1, use_oracle=False)
        self.assertNotIn(n[1].site_id, route.sites)
        req = self.req((n[0], "AD1"), (n[2], "AD1"), B1, exclude_devices=frozenset({n[1].pk}))
        self.assertEqual(len(self.check(req, 1, use_oracle=False)), 1)
        # the long way, through n4 (a waypoint)
        req = self.req((n[0], "AD1"), (n[2], "AD1"), B1, waypoints=(n[3].site_id,))
        [route] = self.check(req, 1, use_oracle=False)
        self.assertEqual(route.sites, [site[d.pk] for d in (n[0], n[4], n[3], n[2])])
        # a cable excluded: the one n1→n2
        from dcim.models import Cable

        cable = Cable.objects.get(terminations__termination_id=FrontPortOf(n[0], "L1"), terminations__cable_end="A")
        req = self.req((n[0], "AD1"), (n[2], "AD1"), B1, exclude_cables=frozenset({cable.pk}))
        [route] = self.check(req, 1, use_oracle=False)
        self.assertNotIn(cable.pk, route.cables)

    def test_modify(self):
        from netbox_dwdm.routing import reroute, reroute_candidates

        kit, n = self.ring("rs", ads=3)
        [x_route, _] = self.check(self.req((n[0], "AD1"), (n[2], "AD1"), B1), 2)
        from netbox_dwdm.routing import create_service

        x = create_service(self.req((n[0], "AD1"), (n[2], "AD1"), B1), x_route, name="X")
        self.check(self.req((n[0], "AD2"), (n[1], "AD2"), B2), commit_as="Y")
        x_req = request_of(x)
        self.assertEqual(len(reroute_candidates(x, x_req)), 2, "its own light counts against nothing")
        to_b2 = Request(**{**x_req.__dict__, "band": B2, "z_to_a": None})
        [route] = reroute_candidates(x, to_b2)
        self.assertNotIn(n[1].site_id, route.sites)  # Y has B2 on n1-n2
        other = n[3] if n[1].site_id in x_route.sites else n[1]
        avoid = Request(**{**x_req.__dict__, "exclude_sites": frozenset({(n[1] if other == n[3] else n[3]).site_id})})
        [route] = reroute_candidates(x, avoid)
        reroute(x, avoid, route)
        at_commit()
        from netbox_dwdm.services import state_of

        self.assertTrue(state_of(x).complete, state_of(x).issues)


def FrontPortOf(device, name):
    from dcim.models import FrontPort

    return FrontPort.objects.get(device=device, name=name).pk


WINDOW = {"netbox_dwdm": {"spectrum_window": (193_000_000, 193_500_000)}}


class AnyBandTest(RoutingTestCase):
    """Routes regardless of frequency, each with the bands that fit (§5)."""

    def setUp(self):
        kit = Kit("any")
        t = kit.roadm(2, 3)
        self.n = n = [kit.device(f"n{i}", t, kit.site(f"S{i}")) for i in range(1, 5)]
        for i in range(4):
            kit.cable(n[i], "L1", n[(i + 1) % 4], "L2")
        from netbox_dwdm.routing import create_service, routes

        for name, a, z, band in (("S1", (n[0], "AD2"), (n[1], "AD2"), B1),
                                 ("S2", (n[0], "AD3"), (n[3], "AD2"), B2),
                                 ("S3", (n[1], "AD3"), (n[2], "AD3"), (193_190_000, 193_210_000))):
            req = self.req(a, z, band)
            create_service(req, routes(req)[0], name=name)
        at_commit()

    def test_the_free_bands_are_exactly_those_that_fit(self):
        from django.test import override_settings

        from netbox_dwdm.routing import Network, routes
        from netbox_dwdm.spectrum_assignment import with_band

        with override_settings(PLUGINS_CONFIG=WINDOW):
            req = self.req((self.n[0], "AD1"), (self.n[2], "AD1"), width=50_000)
            candidates = routes(req)
            self.assertEqual(len(candidates), 2)
            for route in candidates:
                self.assertIsNone(route.band)
                for c in range(10):  # 50 GHz flex slots across the window
                    band = (193_000_000 + c * 50_000, 193_050_000 + c * 50_000)
                    fits = any(lo <= band[0] and band[1] <= hi for lo, hi in route.free)
                    checked = with_band(Network(), req, route.crossings, band)
                    self.assertEqual(fits, checked is not None, f"{band} on {route.sites}")
                    if checked is not None:
                        self.verify(Request(**{**req.__dict__, "band": band}), checked)

    def test_the_free_bands_beside_a_service_on_the_same_cross_connects(self):
        """Another service on the same express path takes its own frequencies there, not the path."""
        from django.test import override_settings

        from netbox_dwdm.routing import Network, create_service, routes
        from netbox_dwdm.spectrum_assignment import with_band

        kit = Kit("express")
        t = kit.roadm(2, 2)
        n = [kit.device(f"n{i}", t, kit.site(f"S{i}")) for i in range(1, 4)]
        kit.cable(n[0], "L1", n[1], "L2")
        kit.cable(n[1], "L1", n[2], "L2")
        req = self.req((n[0], "AD2"), (n[2], "AD2"), B1)
        create_service(req, routes(req)[0], name="EXPRESS")
        at_commit()
        with override_settings(PLUGINS_CONFIG=WINDOW):
            req = self.req((n[0], "AD1"), (n[2], "AD1"), width=50_000)
            [route] = routes(req)
            self.assertFalse(any(lo < B1[1] and B1[0] < hi for lo, hi in route.free), route.free)
            fitting = 0
            for c in range(10):
                band = (193_000_000 + c * 50_000, 193_050_000 + c * 50_000)
                fits = any(lo <= band[0] and band[1] <= hi for lo, hi in route.free)
                checked = with_band(Network(), req, route.crossings, band)
                self.assertEqual(fits, checked is not None, band)
                if checked is not None:
                    fitting += 1
                    self.verify(Request(**{**req.__dict__, "band": band}), checked)
            self.assertGreater(fitting, 0)

    def test_first_fit(self):
        from django.test import override_settings

        from netbox_dwdm.spectrum_assignment import first_fit

        with override_settings(PLUGINS_CONFIG=WINDOW):
            req = self.req((self.n[0], "AD1"), (self.n[2], "AD1"), width=50_000)
            band, route = first_fit(req)
            self.assertEqual(band, (193_000_000, 193_050_000))
            self.verify(Request(**{**req.__dict__, "band": band}), route)
            # 100 GHz from 193.0 THz meets S1's band by n2: it goes by n4
            req = self.req((self.n[0], "AD1"), (self.n[2], "AD1"), width=100_000)
            band, route = first_fit(req)
            self.assertEqual(band, (193_000_000, 193_100_000))
            self.assertNotIn(self.n[1].site_id, route.sites)


class RouteApiAndViewsTest(RoutingTestCase):
    """The route finder pages and the REST API (§9)."""

    def setUp(self):
        from utilities.testing import create_test_user

        user = create_test_user("router")
        user.is_superuser = True
        user.save()
        self.client.force_login(user)
        kit = Kit("api")
        t = kit.roadm(2, 2)
        self.n = n = [kit.device(f"n{i}", t, kit.site(f"S{i}")) for i in range(1, 5)]
        for i in range(4):
            kit.cable(n[i], "L1", n[(i + 1) % 4], "L2")
        at_commit()

    def port(self, i, name):
        from dcim.models import FrontPort

        return FrontPort.objects.get(device=self.n[i], name=name)

    def api(self, method, url, data):
        import json

        return getattr(self.client, method)(url, data=json.dumps(data), content_type="application/json",
                                            HTTP_ACCEPT="application/json")

    def test_rest_api(self):
        from netbox_dwdm.services import state_of

        base = "/api/plugins/dwdm/optical-spectrum-services/"
        asked = {"a_front_port": self.port(0, "AD1").pk, "z_front_port": self.port(2, "AD1").pk,
                 "frequency_start": B1[0], "frequency_end": B1[1]}
        response = self.api("post", f"{base}routes/", asked)
        self.assertEqual(response.status_code, 200, response.content)
        candidates = response.json()
        self.assertEqual(len(candidates), 2)
        self.assertEqual(candidates[0]["hops"], 2)
        self.assertEqual(len(candidates[0]["cross_connects"]), 12)
        response = self.api("post", base, {
            "name": "API-1", "frequency_start": B1[0], "frequency_end": B1[1],
            "a_front_port": asked["a_front_port"], "z_front_port": asked["z_front_port"],
            "route": candidates[0]["crossings"],
        })
        self.assertEqual(response.status_code, 201, response.content)
        svc = OpticalSpectrumService.objects.get(name="API-1")
        at_commit()
        self.assertEqual(svc.cross_connects.count(), 12)
        self.assertTrue(state_of(svc).complete)
        # A route that no longer fits is refused: the same crossings for another service on B1.
        response = self.api("post", base, {
            "name": "API-2", "frequency_start": B1[0], "frequency_end": B1[1],
            "a_front_port": self.port(0, "AD2").pk, "z_front_port": self.port(2, "AD2").pk,
            "route": candidates[0]["crossings"],
        })
        self.assertEqual(response.status_code, 400)
        self.assertFalse(OpticalSpectrumService.objects.filter(name="API-2").exists())
        # Re-routing: the other way round, then written with PATCH.
        response = self.api("post", f"{base}{svc.pk}/routes/", {"exclude_sites": [r["id"] for r in candidates[0]["sites"][1:-1]]})
        self.assertEqual(response.status_code, 200, response.content)
        [other] = response.json()
        response = self.api("patch", f"{base}{svc.pk}/", {"route": other["crossings"]})
        self.assertEqual(response.status_code, 200, response.content)
        at_commit()
        self.assertTrue(state_of(svc).complete)
        self.assertEqual(sorted(xc for xc in svc.cross_connects.values_list("pk", flat=True)).__len__(), 12)
        # Only a width: the free spectrum comes with each candidate.
        response = self.api("post", f"{base}routes/", {
            "a_front_port": self.port(0, "AD2").pk, "z_front_port": self.port(2, "AD2").pk, "width": 50_000,
        })
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(all(c["free_spectrum"] for c in response.json()))

    def test_route_finder_pages(self):
        from django.urls import reverse

        from netbox_dwdm.services import state_of

        url = reverse("plugins:netbox_dwdm:opticalspectrumservice_route")
        self.assertContains(self.client.get(url), "Find routes")
        self.assertContains(self.client.get(reverse("plugins:netbox_dwdm:opticalspectrumservice_list")), "Find a route")
        form = {
            "name": "UI-1", "a_device": self.n[0].pk, "a_front_port": self.port(0, "AD1").pk, "a_position": 1,
            "z_device": self.n[2].pk, "z_front_port": self.port(2, "AD1").pk, "z_position": 1,
            "frequency_start": "193.075", "frequency_end": "193.125",
        }
        response = self.client.post(url, {**form, "find": ""})
        self.assertEqual(response.status_code, 200)
        candidates = response.context["candidates"]
        self.assertEqual(len(candidates), 2)
        # A candidate drawn on the site diagram, from a signed URL: nothing is stored.
        from urllib.parse import parse_qs, urlparse

        token = parse_qs(urlparse(candidates[0]["diagram_url"]).query)["route"][0]
        trace = self.client.get(reverse("plugins:netbox_dwdm:site_diagram_trace"), {"route": token}).json()
        self.assertEqual(len(trace["cables"]), 2)  # the two spans it crosses, both ways
        self.assertEqual(self.client.get(reverse("plugins:netbox_dwdm:site_diagram_trace"), {"route": "x"}).status_code, 404)
        response = self.client.post(url, {**form, "choose": candidates[0]["choice"]})
        svc = OpticalSpectrumService.objects.get(name="UI-1")
        self.assertRedirects(response, svc.get_absolute_url(), fetch_redirect_response=False)
        at_commit()
        self.assertTrue(state_of(svc).complete)
        self.assertContains(self.client.get(svc.get_absolute_url()), "Re-route")
        # Re-routing with only a width: the band is chosen on the candidate.
        url = reverse("plugins:netbox_dwdm:opticalspectrumservice_reroute", args=[svc.pk])
        self.assertContains(self.client.get(url), "193.075")
        form = {k: v for k, v in form.items() if k not in ("name", "frequency_start", "frequency_end")}
        response = self.client.post(url, {**form, "width": "50", "find": ""})
        candidates = response.context["candidates"]
        self.assertTrue(candidates and candidates[0]["free_spectrum"])
        response = self.client.post(url, {**form, "width": "50", "choose": candidates[0]["choice"],
                                          f"band_start_{candidates[0]['index']}": "193.3"})
        self.assertRedirects(response, svc.get_absolute_url(), fetch_redirect_response=False)
        svc.refresh_from_db()
        self.assertEqual(svc.band_a_to_z, (193_300_000, 193_350_000))
        at_commit()
        self.assertTrue(state_of(svc).complete)


class RetuneTest(TestCase):
    """A routed service's band moves, with its transport signal and its WSS slots (docs/services.md)."""

    @classmethod
    def setUpTestData(cls):
        from netbox_dwdm.models import OpticalTransportSignal
        from netbox_dwdm.routing import create_service, routes

        from .fixtures import make_line

        line = make_line()
        for name in ("ta_line", "tb_line"):  # its transponders, on ROADMs with WSSs
            line[name].refresh_from_db()
            line[name].cable.delete()
            line[name].refresh_from_db()
        kit = Kit("retune")
        t = kit.roadm(1, 2)
        cls.n = n = [kit.device(f"n{i}", t, kit.site(f"S{i}")) for i in (1, 2)]
        kit.cable(n[0], "L1", n[1], "L1")
        kit.cable(None, line["ta_line"], n[0], "AD1")
        kit.cable(None, line["tb_line"], n[1], "AD1")

        def routed(name, ad, band):
            req = Request(a_port=FrontPortOf(n[0], ad), z_port=FrontPortOf(n[1], ad), band=band)
            return create_service(req, routes(req)[0], name=name)

        cls.x, cls.y = routed("X", "AD1", B1), routed("Y", "AD2", B2)
        cls.signal = OpticalTransportSignal.objects.create(
            name="X-OTS", central_frequency=193_100_000, mode=line["mode"], spectrum_service=cls.x,
            a_interface=line["ta_line"], z_interface=line["tb_line"],
        )

    def setUp(self):
        from users.models import User

        self.client.force_login(User.objects.create_superuser("retune"))

    def slots(self, svc):
        return set(svc.cross_connects.values_list("frequency_start", "frequency_end"))

    def assertOn(self, band, slot=None):
        from netbox_dwdm.services import state_of

        at_commit()
        self.x.refresh_from_db()
        self.signal.refresh_from_db()
        self.assertEqual(self.x.band_a_to_z, band)
        self.assertEqual(self.signal.central_frequency, sum(band) // 2)
        self.assertEqual(self.slots(self.x), {slot or band})
        for obj in (self.x, self.signal, self.y):
            self.assertTrue(state_of(obj).complete, f"{obj}: {state_of(obj).issues}")

    def patch(self, **data):
        from django.urls import reverse

        url = reverse("plugins-api:netbox_dwdm-api:opticalspectrumservice-detail", args=[self.x.pk])
        return self.client.patch(url, data, content_type="application/json")

    def test_on_the_form(self):
        from django.urls import reverse

        self.assertOn(B1)
        url = reverse("plugins:netbox_dwdm:opticalspectrumservice_edit", args=[self.x.pk])
        form = {"name": "X", "a_front_port": self.x.a_front_port_id, "a_position": 1,
                "z_front_port": self.x.z_front_port_id, "z_position": 1}
        response = self.client.post(url, {**form, "frequency_start": "193.125", "frequency_end": "193.175"})
        self.assertContains(response, "Another cross-connect already uses this spectrum")  # Y's
        self.assertOn(B1)
        response = self.client.post(url, {**form, "frequency_start": "193.275", "frequency_end": "193.325"})
        self.assertRedirects(response, self.x.get_absolute_url(), fetch_redirect_response=False)
        self.assertOn(B3)

    def test_what_moved_is_in_the_change_log(self):
        from core.models import ObjectChange

        self.assertEqual(self.patch(frequency_start=B3[0], frequency_end=B3[1]).status_code, 200)
        self.assertOn(B3)
        change = ObjectChange.objects.get(changed_object_id=self.signal.pk, changed_object_type__model="opticaltransportsignal")
        self.assertEqual(change.prechange_data["central_frequency"], 193_100_000)
        self.assertEqual(change.postchange_data["central_frequency"], 193_300_000)

    def test_the_guard_band_moves_too(self):
        wide = (193_062_500, 193_125_000)
        for xc in self.x.cross_connects.all():
            xc.frequency_start, xc.frequency_end = wide
            xc.save()
        self.assertEqual(self.patch(frequency_start=B3[0], frequency_end=B3[1]).status_code, 200)
        self.assertOn(B3, slot=(193_262_500, 193_325_000))

    def test_a_wider_band_widens_its_slots(self):
        self.assertEqual(self.patch(frequency_start=193_050_000).status_code, 200)
        at_commit()
        self.x.refresh_from_db()
        self.signal.refresh_from_db()
        self.assertEqual(self.signal.central_frequency, 193_100_000)
        self.assertEqual(self.slots(self.x), {(193_050_000, 193_125_000)})

    def test_re_route_to_another_band(self):
        from netbox_dwdm.routing import reroute, reroute_candidates

        asked = request_of(self.x)
        asked = Request(**{**asked.__dict__, "band": B3})
        [route, *_] = reroute_candidates(self.x, asked)
        self.assertOn(B1)
        response = self.patch(frequency_start=B3[0], frequency_end=B3[1], route=[list(c) for c in route.crossings])
        self.assertEqual(response.status_code, 200, response.content)
        self.assertOn(B3)
        back = Request(**{**asked.__dict__, "band": B1})
        [route, *_] = reroute_candidates(self.x, back)
        reroute(self.x, back, route)
        self.assertOn(B1)

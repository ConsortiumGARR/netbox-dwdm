"""
Path computation stress test. Each scenario builds hardware, asks the engine for routes, checks
them against an exhaustive oracle, and applies every route in the database (service +
cross-connects, checks at commit), which must accept it, find it complete, and put down exactly the
claims the engine's simulation predicted.
"""

import time

from dcim.models import FrontPort
from django.db import transaction
from django.test import TestCase

from netbox_dwdm.models import OpticalCrossConnect, OpticalSpectrumService, SpectrumClaim
from netbox_dwdm.services import state_of
from netbox_dwdm.tests.test_installed import at_commit

from . import engine
from .engine import Net, Spec, flex_slot, oracle, routes
from .kits import Kit

B1 = (193_075_000, 193_125_000)
B2 = (193_125_000, 193_175_000)
B3 = (193_275_000, 193_325_000)
REPORT = []


class Rollback(Exception):
    pass


def spec(a, z, band, z_to_a=None):
    ap = FrontPort.objects.get(device=a[0], name=a[1])
    zp = FrontPort.objects.get(device=z[0], name=z[1])
    return Spec(ap.pk, 1, zp.pk, 1, band, z_to_a)


def apply(sp, route, name):
    svc = OpticalSpectrumService(
        name=name, frequency_start=sp.band[0], frequency_end=sp.band[1],
        z_to_a_frequency_start=sp.z_to_a[0] if sp.z_to_a else None,
        z_to_a_frequency_end=sp.z_to_a[1] if sp.z_to_a else None,
        a_front_port_id=sp.a_port, a_position=sp.a_position, z_front_port_id=sp.z_port, z_position=sp.z_position,
    )
    svc.full_clean()
    svc.save()
    for x in route.new_xcs:
        xc = OpticalCrossConnect(
            device_id=x.device_id, module_id=x.module_id, source_pin_id=x.source_pin_id, target_pin_id=x.target_pin_id,
            frequency_start=x.slot[0] if x.slot else None, frequency_end=x.slot[1] if x.slot else None,
        )
        xc.full_clean()
        xc.save()
        xc.spectrum_services.add(svc)
    for pk in route.reused:
        OpticalCrossConnect.objects.get(pk=pk).spectrum_services.add(svc)
    at_commit()
    return svc


def chain_state(svc):
    """
    The state as the arriving chains say it (the rule this test proposes): each way arrives whole at
    the far end, the cross-connects on the arriving chains are the service's own, and its own are
    all on them. Light that spills elsewhere (splitters, MCS drops, guard bands) is only claims.
    """
    claims = {c.pk: c for c in SpectrumClaim.objects.filter(spectrum_service=svc).select_related("pin")}
    own = set(svc.cross_connects.values_list("pk", flat=True))
    on_chain = set()
    for from_a, port, pos, band in ((True, svc.z_front_port_id, svc.z_position, svc.band_a_to_z),
                                    (False, svc.a_front_port_id, svc.a_position, svc.band_z_to_a)):
        arrived = [c for c in claims.values() if c.from_a == from_a and c.pin.front_port_id == port
                   and c.pin.position == pos and (c.pin.direction == "out" or (c.pin.direction == "bidi" and c.heading == "out"))
                   and c.frequency_start <= band[0] and band[1] <= c.frequency_end]
        if not arrived:
            return "broken"
        c = arrived[0]
        while c is not None:
            if c.via_cross_connect_id:
                on_chain.add(c.via_cross_connect_id)
            c = claims.get(c.parent_id)
    return "complete" if on_chain == own else "broken"


def others():
    """Every service's state (the plugin's, the chains'), and claims."""
    return {
        s.pk: (s.name, state_of(s).state, chain_state(s), set(SpectrumClaim.objects.filter(spectrum_service=s).values_list(
            "pin_id", "frequency_start", "frequency_end", "from_a")))
        for s in OpticalSpectrumService.objects.all()
    }


def verify(sp, route, name="probe"):
    """
    Apply in a savepoint and roll back: (state, issues, db claims, what changed for other services)
    or ('refused', error, None, None).
    """
    try:
        with transaction.atomic():
            before = others()
            svc = apply(sp, route, name)
            st = state_of(svc)
            claims = set(SpectrumClaim.objects.filter(spectrum_service=svc).values_list(
                "pin_id", "frequency_start", "frequency_end", "from_a"))
            after = others()
            changed = {
                "state": [f"{before[k][0]}: {before[k][2]}→{after[k][2]}" for k in before if before[k][2] != after[k][2]],
                "plugin": [f"{before[k][0]}: {before[k][1]}→{after[k][1]}" for k in before if before[k][1] != after[k][1]],
                "added": {(k, *x) for k in before for x in after[k][3] - before[k][3]},
                "removed": {(k, *x) for k in before for x in before[k][3] - after[k][3]},
                "chain": chain_state(svc),
            }
            raise Rollback((st.state, st.issues, claims, changed))
    except Rollback as r:
        return r.args[0]
    except Exception as e:  # noqa: BLE001
        return ("refused", f"{type(e).__name__}: {e}", None, None)


def sim_claims(route):
    return {(c.row, c.rng[0], c.rng[1], c.from_a) for c in route.light.claims if c.svc is None}


class Stress(TestCase):
    maxDiff = None

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        print("\n\n=== PATH COMPUTATION STRESS REPORT ===")
        for line in REPORT:
            print(line)

    # -- the check every scenario runs -------------------------------------------------------

    def check(self, name, sp, expect, k=3, symmetric=True, allow_wss_reuse=False, use_oracle=True, commit_as=None):
        """
        expect: number of routes expected (None: don't care, 0: none). Returns the routes.
        Every route is applied in the database; with use_oracle, the best cost must equal the oracle's.
        """
        net = Net()
        stats = {}
        t0 = time.perf_counter()
        found = routes(net, sp, k=k, symmetric=symmetric, allow_wss_reuse=allow_wss_reuse, stats=stats)
        elapsed = time.perf_counter() - t0
        problems, notes = [], []
        oracle_txt = "-"
        if use_oracle:
            try:
                sols, n = oracle(Net(), sp, allow_wss_reuse=allow_wss_reuse, symmetric=symmetric)
                oracle_txt = f"{len(sols)} sol/{n} sims"
                if bool(sols) != bool(found):
                    problems.append(f"oracle has {len(sols)} solutions, engine {len(found)}")
                elif sols and int(sols[0][0] + 1e-9) != int(found[0].cost + 1e-9):
                    problems.append(f"best hops: oracle {sols[0][0]:.6f}, engine {found[0].cost:.6f}")
                elif sols and abs(sols[0][0] - found[0].cost) > 1e-9:
                    notes.append(f"same hops, tie-breakers differ: oracle {sols[0][0]:.6f}, engine {found[0].cost:.6f}")
                # every engine route must be among the oracle's solutions (or a superset-free equivalent)
                keys = {frozenset(s[1]) for s in sols}
                for r in found:
                    if frozenset(r.new_xcs) not in keys:
                        problems.append("an engine route is not among the oracle's solutions")
                if len(found) < min(k, len(sols)):
                    problems.append(f"engine gave {len(found)} routes, oracle has {len(sols)}")
            except RuntimeError as e:
                oracle_txt = f"skipped ({e})"
        if expect is not None and len(found) != expect:
            problems.append(f"expected {expect} routes, got {len(found)}")
        for i, r in enumerate(found):
            state, issues, db, changed = verify(sp, r, f"probe-{name}-{i}")
            if state == "refused":
                problems.append(f"route {i}: refused: {issues}")
                continue
            if changed["chain"] != "complete":
                problems.append(f"route {i}: not complete by its chains; plugin says {state}: {issues}")
            elif state != "complete":
                notes.append(f"route {i}: the plugin's rule says {state}: {issues}")
            if changed["state"]:
                problems.append(f"route {i}: other services' state changes: {changed['state']}")
            if changed["plugin"]:
                notes.append(f"route {i}: plugin's rule for others: {changed['plugin']}")
            if changed["removed"]:
                problems.append(f"route {i}: other services lose claims: {len(changed['removed'])}")
            predicted = {(c.svc, c.row, c.rng[0], c.rng[1], c.from_a) for c in r.light.claims if c.svc is not None}
            if changed["added"] != predicted:
                problems.append(f"route {i}: other services' new claims: db {len(changed['added'])}, predicted {len(predicted)}")
            elif predicted:
                notes.append(f"route {i}: predicted {len(predicted)} new claims of other services (spill through its cross-connects)")
            if db != sim_claims(r):
                problems.append(f"route {i}: claims differ: db-sim {sorted(db - sim_claims(r))[:3]} sim-db {sorted(sim_claims(r) - db)[:3]}")
        costs = ", ".join(f"{r.cost:.3f}({len(r.new_xcs)}xc{'+' + str(len(r.reused)) + 'reused' if r.reused else ''})" for r in found)
        line = (f"{'FAIL' if problems else 'ok  '} {name:<44} routes={len(found)} [{costs}] oracle={oracle_txt} "
                f"t={elapsed * 1000:.0f}ms q={stats.get('queries')} rows={stats.get('rows_loaded')} "
                f"exp={stats.get('a2z_expanded')}+{stats.get('z2a_expanded')}")
        REPORT.append(line + "".join(f"\n       - {p}" for p in problems) + "".join(f"\n       · {p}" for p in notes))
        print(REPORT[-1])
        self.assertEqual(problems, [], name)
        if commit_as and found:
            apply(sp, found[0], commit_as)
        return found

    # -- networks ----------------------------------------------------------------------------

    def chain(self, kit, roadm_type, names):
        nodes = {}
        for n in names:
            nodes[n] = kit.device(n, roadm_type, kit.site(n))
        return nodes

    def ring(self, kind, n=4, ads=2):
        kit = Kit(f"ring{kind}")
        t = kit.roadm(2, ads, kind=kind)
        nodes = [kit.device(f"n{i}", t, kit.site(f"S{i}")) for i in range(1, n + 1)]
        for i in range(n):
            kit.cable(nodes[i], "L1", nodes[(i + 1) % n], "L2")
        return kit, nodes

    # -- scenarios ---------------------------------------------------------------------------

    def test_01_line_route_and_select(self):
        kit = Kit("t01")
        t = kit.roadm(2, 2)
        a, b, c = (kit.device(x, t, kit.site(x)) for x in "abc")
        kit.cable(a, "L1", b, "L2")
        kit.cable(b, "L1", c, "L2")
        self.check("01 line R&S a→c", spec((a, "AD1"), (c, "AD1"), B1), 1)

    def test_02_ring_route_and_select(self):
        kit, n = self.ring("rs")
        self.check("02a ring4 R&S n1→n3 (two ways)", spec((n[0], "AD1"), (n[2], "AD1"), B1), 2)
        self.check("02b occupy n1-n2 on B1", spec((n[0], "AD2"), (n[1], "AD2"), B1), None, commit_as="S0")
        r = self.check("02c ring4 R&S n1→n3 after", spec((n[0], "AD1"), (n[2], "AD1"), B1), 1)

    def test_03_ring_broadcast_and_select(self):
        kit, n = self.ring("bs")
        self.check("03a ring4 B&S n1→n3", spec((n[0], "AD1"), (n[2], "AD1"), B1), 2)
        self.check("03b occupy n1-n2 on B1", spec((n[0], "AD2"), (n[1], "AD2"), B1), None, commit_as="S0")
        self.check("03c ring4 B&S n1→n3 after", spec((n[0], "AD1"), (n[2], "AD1"), B1), 1)

    def test_04_multicast_switch_cdc(self):
        kit, n = self.ring("mcs", n=3, ads=3)
        self.check("04a MCS n1/AD1→n2/AD1 B1", spec((n[0], "AD1"), (n[1], "AD1"), B1), None, commit_as="S1")
        self.check("04b MCS n1/AD2→n3/AD1 B1", spec((n[0], "AD2"), (n[2], "AD1"), B1), None, commit_as="S2")
        self.check("04c MCS n1/AD3→n2/AD2 B1 (blocked)", spec((n[0], "AD3"), (n[1], "AD2"), B1), 0)
        self.check("04d MCS n1/AD3→n2/AD2 B2", spec((n[0], "AD3"), (n[1], "AD2"), B2), None)

    def test_05_colored_awg(self):
        kit = Kit("t05")
        t = kit.awg_terminal([B1, B2])
        x, y = kit.device("x", t, kit.site("x")), kit.device("y", t, kit.site("y"))
        kit.cable(x, "L1", y, "L1")
        self.check("05a AWG CH1→CH1 on its channel", spec((x, "CH1"), (y, "CH1"), B1), 1)
        self.check("05b AWG CH1→CH1 off its channel", spec((x, "CH1"), (y, "CH1"), B2), 0)

    def bidi_ends(self, tag):
        kit = Kit(tag)
        t, c = kit.roadm(1, 1), kit.circulator()
        x, y = kit.device("x", t, kit.site("x")), kit.device("y", t, kit.site("y"))
        cx, cy = kit.device("cx", c, kit.site("x")), kit.device("cy", c, kit.site("y"))
        kit.cable(x, "L1", y, "L1")
        kit.cable(cx, "CL", x, "AD1")
        kit.cable(cy, "CL", y, "AD1")
        return cx, cy

    def test_06_bidi_ends(self):
        cx, cy = self.bidi_ends("t06")
        self.check("06a BiDi ends, one band both ways", spec((cx, "COM"), (cy, "COM"), B1), 0)
        self.check("06b BiDi ends, Z→A on its own band", spec((cx, "COM"), (cy, "COM"), B1, B2), 1)

    def test_07_bidi_span(self):
        kit = Kit("t07")
        t, c = kit.roadm(2, 2), kit.circulator()
        p, q, r = (kit.device(s, t, kit.site(s)) for s in "pqr")
        c1, c2 = kit.device("c1", c, kit.site("p")), kit.device("c2", c, kit.site("q"))
        kit.cable(p, "L1", c1, "CL")
        kit.cable(c1, "COM", c2, "COM")
        kit.cable(c2, "CL", q, "L1")
        kit.cable(p, "L2", r, "L1")
        kit.cable(r, "L2", q, "L2")
        self.check("07a one band both ways: not on the single fibre", spec((p, "AD1"), (q, "AD1"), B1), None)
        self.check("07b Z→A on B2: the single fibre", spec((p, "AD1"), (q, "AD1"), B1, B2), None, commit_as="X")
        found = self.check("07c Q→P on B1: X's B1 is on the single fibre", spec((q, "AD2"), (p, "AD2"), B1, B3), None)
        self.assertTrue(found and found[0].cost > 2.5, "07c should go round by r")

    def test_08_fibre_switch(self):
        kit = Kit("t08")
        t, fs_t = kit.roadm(1, 2), kit.fibre_switch(3)
        p, q, r = (kit.device(s, t, kit.site(s)) for s in "pqr")
        fs = kit.device("fs", fs_t, kit.site("f"))
        kit.cable(p, "L1", fs, "P1")
        kit.cable(fs, "P2", q, "L1")
        kit.cable(fs, "P3", r, "L1")
        self.check("08a OXC p→q, new fibre cross-connects", spec((p, "AD1"), (q, "AD1"), B1), 1, commit_as="X")
        found = self.check("08b OXC p→q B2 reuses X's OXC", spec((p, "AD2"), (q, "AD2"), B2), 1)
        self.assertEqual(len(found[0].reused), 2)
        self.check("08c OXC p→r: p's fibre already goes to q", spec((p, "AD2"), (r, "AD1"), B2), 0)
        self.check("08d OXC p→q B1: X's band", spec((p, "AD2"), (q, "AD2"), B1), 0)

    def test_09_guard_band_leak(self):
        kit = Kit("t09")
        t = kit.roadm(1, 2, kind="mcs")
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        kit.cable(p, "L1", q, "L1")
        narrow = (193_090_000, 193_110_000)  # its flex slot is 193.0875-193.1125
        self.assertEqual(flex_slot(narrow), (193_087_500, 193_112_500))
        self.check("09a narrow band in a wider slot", spec((p, "AD1"), (q, "AD1"), narrow), 1, commit_as="X")
        guard = (193_110_000, 193_112_500)
        self.check("09b in X's guard band: leaks into X's slot", spec((p, "AD2"), (q, "AD2"), guard), 0)
        found = self.check("09c same, sharing X's WSS slot allowed", spec((p, "AD2"), (q, "AD2"), guard), 1,
                           allow_wss_reuse=True)
        self.assertTrue(found[0].reused)

    def test_10_site_crossed_twice(self):
        kit = Kit("t10")
        t1, t2 = kit.roadm(1, 1), kit.roadm(2, 1)
        p, q = kit.device("p", t1, kit.site("P")), kit.device("q", t1, kit.site("Q"))
        r1, r2 = kit.device("r1", t2, kit.site("S")), kit.device("r2", t2, kit.site("S"))
        rt = kit.device("rt", t2, kit.site("T"))
        kit.cable(p, "L1", r1, "L1")
        kit.cable(r1, "L2", rt, "L1")
        kit.cable(rt, "L2", r2, "L1")
        kit.cable(r2, "L2", q, "L1")
        self.check("10 P→S→T→S→Q (site S twice)", spec((p, "AD1"), (q, "AD1"), B1), 1)

    def test_11_parallel_fibres(self):
        kit = Kit("t11")
        t = kit.roadm(2, 1)
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        kit.cable(p, "L1", q, "L1")
        kit.cable(p, "L2", q, "L2")
        self.check("11 two parallel fibre pairs", spec((p, "AD1"), (q, "AD1"), B1), 2)

    def test_12_amplifier_passband(self):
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
        f = self.check("12a band outside the ILA's passband: round by r, s", spec((p, "AD1"), (q, "AD1"), B1), None)
        self.assertTrue(f and f[0].cost > 5)
        f = self.check("12b band inside it: through the ILA", spec((p, "AD1"), (q, "AD1"), B3), None)
        self.assertTrue(f and f[0].cost < 5)

    def test_13_patch_panels_and_trunk(self):
        kit = Kit("t13")
        t = kit.roadm(1, 1)
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        op, oq = kit.odf(kit.site("p"), "odf-p", 4), kit.odf(kit.site("q"), "odf-q", 4)
        kit.cable(p, "L1", op, "F2")
        kit.cable(oq, "F2", q, "L1")
        from dcim.models import Cable, RearPort
        Cable(a_terminations=[RearPort.objects.get(device=op, name="R")],
              b_terminations=[RearPort.objects.get(device=oq, name="R")]).save()
        self.check("13 through ODFs and a rear-to-rear trunk", spec((p, "AD1"), (q, "AD1"), B1), 1)

    def test_14_modular_chassis(self):
        kit = Kit("t14")
        t = kit.roadm(1, 1)
        chassis_t, card_t = kit.modular_roadm(2)
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        m = kit.device("m", chassis_t, kit.site("m"))
        kit.install_cards(m, card_t)
        at_commit()
        kit.cable(p, "L1", m, FrontPort.objects.get(device=m, name="S1-LINE"))
        kit.cable(m, FrontPort.objects.get(device=m, name="S2-LINE"), q, "L1")
        self.check("14 express over a chassis backplane, cards in bays", spec((p, "AD1"), (q, "AD1"), B1), 1)

    def test_15_colorless_port_many_carriers(self):
        kit = Kit("t15")
        t = kit.roadm(1, 2)
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        kit.cable(p, "L1", q, "L1")
        self.check("15a AD1 B1", spec((p, "AD1"), (q, "AD1"), B1), 1, commit_as="S1")
        self.check("15b AD1 B2 too (second WSS slot)", spec((p, "AD1"), (q, "AD1"), B2), 1)
        self.check("15c AD2 B1: the line has it", spec((p, "AD2"), (q, "AD2"), B1), 0)

    def test_16_first_fit(self):
        kit, n = self.ring("rs", ads=3)
        self.check("16a S1 n1→n2 B1", spec((n[0], "AD2"), (n[1], "AD2"), B1), None, commit_as="S1")
        self.check("16b S2 n1→n4 B1", spec((n[0], "AD3"), (n[3], "AD2"), B1), None, commit_as="S2")
        # first fit, 50 GHz from B1 up, n1→n3: B1 is taken both ways round, B2 is free
        width = 50_000
        for i in range(0, 8):
            band = (193_100_000 + i * width - width // 2, 193_100_000 + i * width + width // 2)
            found = routes(Net(), spec((n[0], "AD1"), (n[2], "AD1"), band), k=1)
            if found:
                break
        REPORT.append(f"ok   16c first fit n1→n3: {band} at try {i + 1}, cost {found[0].cost:.3f}")
        print(REPORT[-1])
        self.assertTrue(found)
        self.assertEqual(band, B2)

    def test_17_symmetry(self):
        kit, n = self.ring("rs", ads=3)
        self.check("17a Sa n1→n2 (A→Z B1, Z→A B2)", spec((n[0], "AD2"), (n[1], "AD2"), B1, B2), None, commit_as="Sa")
        self.check("17b Sb n4→n1 (A→Z B1, Z→A B2)", spec((n[3], "AD2"), (n[0], "AD3"), B1, B2), None, commit_as="Sb")
        sp = spec((n[0], "AD1"), (n[2], "AD1"), B1)
        self.check("17c n1→n3 B1, symmetric: none", sp, 0)
        self.check("17d n1→n3 B1, asymmetric allowed", sp, 1, k=1, symmetric=False)

    def test_18_end_taken(self):
        kit = Kit("t18")
        t = kit.roadm(1, 1, kind="mcs")
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        kit.cable(p, "L1", q, "L1")
        self.check("18a MCS AD1 B1", spec((p, "AD1"), (q, "AD1"), B1), 1, commit_as="S1")
        self.check("18b MCS AD1 B2: its OXC already set, reused", spec((p, "AD1"), (q, "AD1"), B2), 1)

    def test_19_round_the_ring_back_home(self):
        kit, n = self.ring("rs", n=4, ads=2)
        self.check("19 n1/AD1→n1/AD2: round the ring (n1 twice)", spec((n[0], "AD1"), (n[0], "AD2"), B1), None)

    def test_20_exclude_a_site(self):
        kit, n = self.ring("rs")
        sp = spec((n[0], "AD1"), (n[2], "AD1"), B1)
        found = routes(Net(), sp, k=3, exclude_sites=frozenset({n[1].site_id}))
        ok = len(found) == 1 and verify(sp, found[0])[0] == "complete" and not any(
            Net().row(c.row).site_id == n[1].site_id for c in found[0].light.claims if c.svc is None)
        REPORT.append(f"{'ok  ' if ok else 'FAIL'} 20 n1→n3 excluding n2's site: {len(found)} route(s), cost {[round(r.cost, 3) for r in found]}")
        print(REPORT[-1])
        self.assertTrue(ok)

    def modify(self, svc, band=None, exclude_sites=frozenset()):
        """
        Routes for a changed service, worked out in a savepoint where the service has no
        cross-connects (those only it uses deleted, it leaves the shared ones) and its new band:
        the database itself is the scratchpad. Returns (spec, routes) — computed inside, used after.
        """
        result = {}
        try:
            with transaction.atomic():
                for xc in list(svc.cross_connects.all()):
                    if xc.spectrum_services.count() == 1:
                        xc.delete()
                    else:
                        xc.spectrum_services.remove(svc)
                if band:
                    svc.frequency_start, svc.frequency_end = band
                    svc.save()
                at_commit()
                sp = Spec(svc.a_front_port_id, svc.a_position, svc.z_front_port_id, svc.z_position,
                          svc.band_a_to_z, svc.band_z_to_a if svc.z_to_a_frequency_start else None)
                found = routes(Net(exclude_service=svc.pk), sp, k=3, exclude_sites=exclude_sites)
                checks = []
                for r in found:
                    # apply it here, then check it like a new one
                    try:
                        with transaction.atomic():
                            for x in r.new_xcs:
                                xc = OpticalCrossConnect(
                                    device_id=x.device_id, module_id=x.module_id, source_pin_id=x.source_pin_id,
                                    target_pin_id=x.target_pin_id, frequency_start=x.slot[0] if x.slot else None,
                                    frequency_end=x.slot[1] if x.slot else None)
                                xc.full_clean()
                                xc.save()
                                xc.spectrum_services.add(svc)
                            for pk in r.reused:
                                OpticalCrossConnect.objects.get(pk=pk).spectrum_services.add(svc)
                            at_commit()
                            mine = set(SpectrumClaim.objects.filter(spectrum_service=svc).values_list(
                                "pin_id", "frequency_start", "frequency_end", "from_a"))
                            raise Rollback((chain_state(svc), mine == sim_claims(r)))
                    except Rollback as rb:
                        checks.append(rb.args[0])
                    except Exception as e:  # noqa: BLE001
                        checks.append(("refused", str(e)))
                result = {"routes": found, "checks": checks}
                raise Rollback()
        except Rollback:
            pass
        return result

    def test_21_modify(self):
        kit, n = self.ring("rs", ads=3)
        x_spec = spec((n[0], "AD1"), (n[2], "AD1"), B1)
        x_route = routes(Net(), x_spec, k=1)[0]
        x = apply(x_spec, x_route, "X")
        via_n2 = any(Net().row(c.row).site_id == n[1].site_id for c in x_route.light.claims)
        apply(spec((n[0], "AD2"), (n[1], "AD2"), B2), routes(Net(), spec((n[0], "AD2"), (n[1], "AD2"), B2), k=1)[0], "Y")
        cases = [
            ("21a X again on B1 (its own light ignored)", None, frozenset(), 2),
            ("21b X to B2: Y has B2 on n1-n2", B2, frozenset(), 1),
            ("21c X on B1 avoiding the site it uses", None, frozenset({(n[1] if via_n2 else n[3]).site_id}), 1),
        ]
        for label, band, excl, expected in cases:
            res = self.modify(x, band, excl)
            ok = len(res["routes"]) == expected and all(c == ("complete", True) for c in res["checks"])
            REPORT.append(f"{'ok  ' if ok else 'FAIL'} {label}: {len(res['routes'])} route(s) {[round(r.cost, 3) for r in res['routes']]} checks {res['checks']}")
            print(REPORT[-1])
            self.assertTrue(ok, label)
            x.refresh_from_db()
            self.assertEqual(chain_state(x), "complete")  # the savepoint left X as it was

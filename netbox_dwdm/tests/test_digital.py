"""The digital layer of installed hardware (docs/design/digital-layer.md): blocks, ports, the walk."""

from dcim.models import (
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    InterfaceTemplate,
    Manufacturer,
    Module,
    ModuleBay,
    ModuleBayTemplate,
    ModuleType,
    Site,
)
from django.core.exceptions import ValidationError
from django.test import TestCase

from netbox_dwdm.digital import WHOLE, Digital
from netbox_dwdm.models import DigitalCrossConnect, OduBlock, OpticalDigitalService, OpticalTransportSignal
from netbox_dwdm.services import state_of
from netbox_dwdm.trace import Unit

from .fixtures import make_switchponder, owner_service, transceiver


class Kit:
    """Types and units for the tests: pluggables, a transponder chassis, its cards."""

    def __init__(self):
        self.mf, _ = Manufacturer.objects.get_or_create(name="Acme", slug="acme")
        self.site, _ = Site.objects.get_or_create(name="Digital site", slug="digital-site")
        self.role, _ = DeviceRole.objects.get_or_create(name="Transponder", slug="transponder")

    def pluggable(self, model, *modes, tuning=None, type="other"):
        """A module type of one interface; a transceiver on it when modes are given."""
        module_type = ModuleType.objects.create(manufacturer=self.mf, model=model)
        port = InterfaceTemplate.objects.create(module_type=module_type, name="{module}", type=type)
        if modes:
            transceiver(port, *modes, tuning=tuning)
        return module_type

    def device(self, name, device_type):
        return Device.objects.create(name=name, device_type=device_type, site=self.site, role=self.role)

    def install(self, device, bay_name, module_type, parent=None):
        bay = ModuleBay.objects.get(device=device, name=bay_name, module=parent)
        return Module.objects.create(device=device, module_bay=bay, module_type=module_type)


def pluggable_lines_card(kit):
    """A sled with two CFP2 line cages (L1, L2) and four QSFP28 client cages (C3..C6); a fixed mux per line."""
    sled = ModuleType.objects.create(manufacturer=kit.mf, model="Card with pluggable lines")
    bays = {
        name: ModuleBayTemplate.objects.create(module_type=sled, name=name, position=f"{{module}}/{name}")
        for name in ("L1", "L2", "C3", "C4", "C5", "C6")
    }
    for line, clients in (("L1", ("C3", "C4")), ("L2", ("C5", "C6"))):
        mux = OduBlock.objects.create(module_type=sled, name=f"MUX{line[1]}", kind="mux",
                                      line_module_bay_template=bays[line], client_signal="100ge")
        mux.module_bay_templates.set([bays[c] for c in clients])
    return sled


class PluggableLinesTest(TestCase):
    """
    Two transponder chassis with a card each, CFP2-DCO lines and QSFP28 clients:

        trx-a 1/C3 ─ MUX1 ─ 1/L1 ══ transport signal ══ 1/L1 ─ MUX1 ─ 1/C3 trx-b
    """

    @classmethod
    def setUpTestData(cls):
        kit = Kit()
        cfp2 = kit.pluggable("CFP2-DCO", ("200G", "otuc2", 75_000), ("100G", "otuc1", 50_000),
                             tuning=(191_300_000, 196_100_000))
        qsfp28 = kit.pluggable("QSFP28-LR4", ("100GE", "100ge", None))
        chassis = DeviceType.objects.create(manufacturer=kit.mf, model="Transponder chassis", slug="trx-chassis")
        ModuleBayTemplate.objects.create(device_type=chassis, name="Slot 1", position="1")
        sled = pluggable_lines_card(kit)
        cls.units = {}
        for side in ("a", "b"):
            shelf = kit.device(f"trx-{side}", chassis)
            card = kit.install(shelf, "Slot 1", sled)
            for name in ("L1", "L2"):
                kit.install(shelf, name, cfp2, parent=card)
            for name in ("C3", "C4", "C5"):
                kit.install(shelf, name, qsfp28, parent=card)
            cls.units[side] = shelf
        cls.mode_200 = cfp2.interfacetemplates.get().transceiver.modes.get(name="200G")
        cls.mode_100 = cfp2.interfacetemplates.get().transceiver.modes.get(name="100G")

    def interface(self, side, name):
        return Interface.objects.get(device=self.units[side], name=name)

    def signal(self, mode):
        return OpticalTransportSignal.objects.create(
            name=f"OTS {mode}", spectrum_service=owner_service(), mode=mode, central_frequency=193_100_000,
            a_interface=self.interface("a", "1/L1"), z_interface=self.interface("b", "1/L1"),
        )

    def test_names_from_the_bays(self):
        self.assertEqual(self.interface("a", "1/C3").module.module_bay.name, "C3")

    def test_a_pluggable_goes_into_the_block_that_has_its_bay(self):
        digital = Digital()
        place = digital.where(self.interface("a", "1/C4"))
        self.assertEqual((place.block.name, place.role, place.index), ("MUX1", "client", 2))
        self.assertEqual(digital.where(self.interface("a", "1/L1")).role, "line")

    def test_a_client_reaches_the_far_client_at_200g(self):
        self.signal(self.mode_200)
        walk = Digital().walk(self.interface("a", "1/C4"))
        self.assertIn(self.interface("b", "1/C4").pk, walk.clients)
        self.assertNotIn(self.interface("b", "1/C3").pk, walk.clients)

    def test_at_100g_the_second_client_has_no_room(self):
        self.signal(self.mode_100)
        self.assertIn(self.interface("b", "1/C3").pk, Digital().walk(self.interface("a", "1/C3")).clients)
        walk = Digital().walk(self.interface("a", "1/C4"))
        self.assertEqual(walk.clients, set())
        self.assertEqual([s["reason"] for s in walk.stops], ["does not fit"])

    def test_no_transport_signal_no_line(self):
        walk = Digital().walk(self.interface("a", "1/C3"))
        self.assertEqual([s["reason"] for s in walk.stops], ["no transport signal"])

    def test_an_empty_cage(self):
        self.signal(self.mode_200)
        walk = Digital().walk(self.interface("a", "1/C5"))  # MUX2's line cage L2 holds a CFP2, but no signal
        self.assertEqual([s["reason"] for s in walk.stops], ["no transport signal"])
        ModuleBay.objects.get(device=self.units["a"], name="L2").installed_module.delete()
        walk = Digital().walk(self.interface("a", "1/C5"))
        self.assertEqual([s["reason"] for s in walk.stops], ["empty bay"])

    def test_a_digital_service_is_complete_over_its_transport_signal(self):
        ots = self.signal(self.mode_200)
        ods = OpticalDigitalService.objects.create(
            name="ODS", signal="100ge", a_interface=self.interface("a", "1/C3"), z_interface=self.interface("b", "1/C3"),
        )
        self.assertEqual(list(ods.transport_signals), [ots])  # worked out from the walk
        self.assertEqual(list(ots.digital_services), [ods])
        state = state_of(ods)
        self.assertIn(self.interface("b", "1/C3").pk, {pk for kind, pk, _ in state.trace.lanes if kind == "dcim.interface"})
        # The owner service is not cabled to the lines: the transport signal is broken, so is the service.
        self.assertFalse(state.complete)
        self.assertTrue(any("does not reach" in issue for issue in state.issues))


class SwitchTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.swp = make_switchponder()

    def test_odus_follow_the_cross_connects(self):
        swp = self.swp
        DigitalCrossConnect.objects.create(a_interface=swp["C1"], z_interface=swp["L1"],
                                           z_tributary_slots=list(range(1, 81)))
        walk = Digital().walk(swp["C1"])
        self.assertEqual([s["reason"] for s in walk.stops], ["no transport signal"])  # L1 carries none yet
        OpticalTransportSignal.objects.create(
            name="loop", spectrum_service=owner_service(),
            mode=swp["type"].interfacetemplates.get(name="L1").transceiver.modes.get(name="200G"),
            central_frequency=193_100_000, a_interface=swp["L1"], z_interface=swp["L2"],
        )
        DigitalCrossConnect.objects.create(a_interface=swp["L2"], a_tributary_slots=list(range(1, 81)),
                                           z_interface=swp["C3"])
        walk = Digital().walk(swp["C1"])
        self.assertIn(swp["C3"].pk, walk.clients)

    def test_without_a_cross_connect_the_switch_stops_it(self):
        walk = Digital().walk(self.swp["C1"])
        self.assertEqual([s["reason"] for s in walk.stops], ["switch"])


class ReverseMultiplexingTest(TestCase):
    """
    A 100GE split over two 200G lines between two switchponders (docs/design/tributary-slots.md):
    slots 1-40 of the client on L1, 41-80 on L2, at both ends.
    """

    @classmethod
    def setUpTestData(cls):
        from dcim.models import Device

        cls.a = make_switchponder()
        device = Device.objects.create(name="swp-2", device_type=cls.a["type"], site=cls.a["device"].site,
                                       role=cls.a["device"].role)
        cls.z = {i.name: i for i in Interface.objects.filter(device=device)}
        mode = cls.a["type"].interfacetemplates.get(name="L1").transceiver.modes.get(name="200G")
        cls.signals = [
            OpticalTransportSignal.objects.create(
                name=f"OTS-{line}", spectrum_service=owner_service(f"{line} band"), mode=mode,
                central_frequency=193_100_000, a_interface=cls.a[line], z_interface=cls.z[line],
            )
            for line in ("L1", "L2")
        ]
        cls.parts = {}
        for end in (cls.a, cls.z):
            for line, part in (("L1", range(1, 41)), ("L2", range(41, 81))):
                cls.parts[(end["C1"].device.name, line)] = DigitalCrossConnect.objects.create(
                    a_interface=end["C1"], a_tributary_slots=list(part), z_interface=end[line],
                    z_tributary_slots=list(range(1, 41)),
                )
        cls.service = OpticalDigitalService.objects.create(
            name="ODS", signal="100ge", a_interface=cls.a["C1"], z_interface=cls.z["C1"]
        )

    def digital_issues(self):
        return [i for i in state_of(self.service).issues if not i.startswith("OTS-")]

    def test_both_parts_reach_z(self):
        self.assertEqual(list(self.service.transport_signals), self.signals)
        for signal in self.signals:
            self.assertEqual(list(signal.digital_services), [self.service])
        self.assertEqual(self.digital_issues(), [])

    def test_a_part_that_does_not_arrive(self):
        self.parts[("swp-2", "L2")].delete()
        issues = self.digital_issues()
        self.assertIn("Slots 41-80 of the signal do not reach swp-2 C1.", issues)
        self.assertEqual(list(self.service.transport_signals), self.signals)  # it still crosses both lines

    def test_the_parts_make_the_whole_client(self):
        self.parts[("swp-1", "L2")].delete()
        self.parts[("swp-2", "L2")].delete()
        self.assertEqual(self.digital_issues(), ["Only slots 1-40 of the client's 80 are cross-connected."])
        self.assertEqual(list(self.service.transport_signals), self.signals[:1])


class ClientAndLineTest(TestCase):
    """
    A coherent pluggable in a router (IPoDWDM) is client and line at once: no ODU block, one interface.
    In a transponder at the other end, a mux puts the client on a line of the same signal.

        rtr-a 1 [ZR+] ══ transport signal ══ 1 [ZR+] rtr-b
        rtr-a 2 [ZR+] ══ transport signal ══ line ─ MUX ─ c1 txp-1
    """

    @classmethod
    def setUpTestData(cls):
        kit = Kit()
        modes = ("400G", "400ge", 75_000), ("OTUC4", "otuc4", 75_000)
        tuning = (191_300_000, 196_100_000)
        zr = kit.pluggable("QSFP-DD ZR+", *modes, tuning=tuning)
        sr4 = kit.pluggable("QSFP-DD SR4", ("400GE", "400ge", None))
        router = DeviceType.objects.create(manufacturer=kit.mf, model="Router", slug="router")
        for n in (1, 2, 3):
            ModuleBayTemplate.objects.create(device_type=router, name=f"Cage {n}", position=str(n))
        txp = DeviceType.objects.create(manufacturer=kit.mf, model="TXP 400G", slug="txp-400g")
        line = InterfaceTemplate.objects.create(device_type=txp, name="line", type="other")
        client = InterfaceTemplate.objects.create(device_type=txp, name="c1", type="other")
        transceiver(line, *modes, tuning=tuning)
        transceiver(client, ("400GE", "400ge", None))
        OduBlock.objects.create(device_type=txp, name="MUX", kind="mux", line_interface_template=line,
                                client_signal="400ge").interface_templates.set([client])
        routers = {side: kit.device(f"rtr-{side}", router) for side in "ab"}
        for device in routers.values():
            for bay, model in (("Cage 1", zr), ("Cage 2", zr), ("Cage 3", sr4)):
                kit.install(device, bay, model)
        cls.port = {(side, n): Interface.objects.get(device=device, name=str(n))
                    for side, device in routers.items() for n in (1, 2, 3)}
        txp_1 = kit.device("txp-1", txp)
        cls.line, cls.client_1 = (Interface.objects.get(device=txp_1, name=name) for name in ("line", "c1"))
        cls.modes = {m.name: m for m in zr.interfacetemplates.get().transceiver.modes.all()}

    def signal(self, a, z, mode="400G"):
        return OpticalTransportSignal.objects.create(
            name=f"OTS {a.pk}-{z.pk}", spectrum_service=owner_service(f"Band {a.pk}"), mode=self.modes[mode],
            central_frequency=193_100_000, a_interface=a, z_interface=z,
        )

    def service(self, a, z, signal="400ge"):
        service = OpticalDigitalService(name=f"ODS {a.pk}-{z.pk}", signal=signal, a_interface=a, z_interface=z)
        service.full_clean()
        service.save()
        return service

    def digital_issues(self, service):
        return [i for i in state_of(service).issues if not i.startswith("OTS ")]

    def test_between_routers_either_way_round(self):
        a, b = self.port["a", 1], self.port["b", 1]
        ots = self.signal(a, b)
        for ends in ((a, b), (b, a)):
            with self.subTest(ends=ends):
                service = self.service(*ends)
                self.assertEqual(list(service.transport_signals), [ots])
                self.assertEqual(list(ots.digital_services), [service])
                self.assertEqual(self.digital_issues(service), [])
                service.delete()

    def test_from_a_router_to_a_transponder_either_way_round(self):
        router = self.port["a", 2]
        ots = self.signal(self.line, router)
        for ends in ((router, self.client_1), (self.client_1, router)):
            with self.subTest(ends=ends):
                service = self.service(*ends)
                self.assertEqual(list(service.transport_signals), [ots])
                self.assertEqual(list(ots.digital_services), [service])
                self.assertEqual(self.digital_issues(service), [])
                service.delete()

    def test_the_line_carries_the_client_whole(self):
        """A 400GE takes tributary slots of an OTUC4: with no ODU block, nothing puts it there. Either way round."""
        a, b, router = self.port["a", 1], self.port["b", 1], self.port["a", 2]
        self.signal(a, b, "OTUC4")
        self.signal(self.line, router, "OTUC4")
        for ends in ((a, b), (b, a), (router, self.client_1), (self.client_1, router)):
            with self.subTest(ends=ends):
                service = self.service(*ends)
                issues = [i for i in self.digital_issues(service) if "its line carries one client whole" in i]
                self.assertEqual(len(issues), 1, issues)
                self.assertIn("OTUC4", issues[0])
                service.delete()

    def test_where_it_stops(self):
        issues = self.digital_issues(self.service(self.port["a", 1], self.port["b", 1]))
        self.assertIn("Where: a line has no transport signal.", issues)
        issues = self.digital_issues(self.service(self.port["a", 3], self.port["b", 3]))  # grey: not a line
        self.assertIn("Where: it is neither a line nor a port of an ODU mux or switch.", issues)

    def test_a_pluggable_with_channels_has_a_mux(self):
        """2x100GE on one carrier (et-0/0/0:0 and :1): NetBox's channels are the clients, `{module}` the line."""
        kit = Kit()
        model = ModuleType.objects.create(manufacturer=kit.mf, model="QSFP-DD ZR+ 2x100G")
        line = InterfaceTemplate.objects.create(module_type=model, name="{module}", type="other", channels=2)
        transceiver(line, ("200G", "otuc2", 50_000), tuning=(191_300_000, 196_100_000))
        channels = []
        for n in (0, 1):
            channels.append(InterfaceTemplate.objects.create(
                module_type=model, name=f"{{module}}:{n}", type="channel", parent=line, channel_id=n + 1))
        mux = OduBlock.objects.create(module_type=model, name="MUX", kind="mux", line_interface_template=line,
                                      client_signal="100ge")
        mux.interface_templates.set(channels)
        ports = {}
        for side in "ab":
            device = self.port[side, 1].device
            Module.objects.filter(module_bay__device=device, module_bay__name="Cage 1").delete()
            for i in kit.install(device, "Cage 1", model).interfaces.all():
                ports[side, i.name] = i
        ots = OpticalTransportSignal.objects.create(
            name="OTS 200G", spectrum_service=owner_service(), mode=line.transceiver.modes.get(),
            central_frequency=193_100_000, a_interface=ports["a", "1"], z_interface=ports["b", "1"],
        )
        self.assertFalse(Digital().client_and_line(ports["a", "1"]))
        services = [self.service(ports["a", f"1:{n}"], ports["b", f"1:{n}"], "100ge") for n in (0, 1)]
        for service in services:
            self.assertEqual(self.digital_issues(service), [])
        self.assertEqual(list(ots.digital_services), services)


class SignalFromTheTypeTest(TestCase):
    """
    Grey ports with no transceiver described: NetBox's type of the interface names their signal. Two
    transponders, each a card with a line and a mux (cages C1, C2) and a card with a line, a built-in
    client and a switch (cage C1).
    """

    @classmethod
    def setUpTestData(cls):
        cls.kit = kit = Kit()
        cls.lr4 = kit.pluggable("QSFP28 LR4", type="100gbase-lr4")
        cls.sr4 = kit.pluggable("QSFP-DD SR4", type="400gbase-sr4")
        cls.unknown = kit.pluggable("Unknown", type="other")
        chassis = DeviceType.objects.create(manufacturer=kit.mf, model="Chassis", slug="chassis")
        for n in (1, 2):
            ModuleBayTemplate.objects.create(device_type=chassis, name=f"Slot {n}", position=str(n))
        cards = {}
        for name, kind, bays in (("mux", "mux", ("C1", "C2")), ("switch", "switch", ("C1",))):
            card = cards[name] = ModuleType.objects.create(manufacturer=kit.mf, model=f"Card with a {name}")
            line = InterfaceTemplate.objects.create(module_type=card, name="{module}/L", type="other")
            transceiver(line, ("400G", "otuc4", 75_000), tuning=(191_300_000, 196_100_000))
            cages = [ModuleBayTemplate.objects.create(module_type=card, name=c, position=f"{{module}}/{c}") for c in bays]
            block = OduBlock.objects.create(
                module_type=card, name=name.upper(), kind=kind,
                **({"line_interface_template": line, "client_signal": "100ge"} if kind == "mux" else {}))
            block.module_bay_templates.set(cages)
            if kind == "switch":
                client = InterfaceTemplate.objects.create(module_type=card, name="{module}/E", type="100gbase-x-qsfp28")
                block.check_ports([line, client], cages)
                block.interface_templates.set([line, client])
        cls.cards, cls.unit = {}, {}
        for side in "ab":
            cls.unit[side] = kit.device(f"trx-{side}", chassis)
            for n, name in enumerate(("mux", "switch"), 1):
                cls.cards[side, name] = kit.install(cls.unit[side], f"Slot {n}", cards[name])
            kit.install(cls.unit[side], "C1", cls.lr4, parent=cls.cards[side, "mux"])
            kit.install(cls.unit[side], "C1", cls.sr4, parent=cls.cards[side, "switch"])
        for n, name in enumerate(("mux", "switch"), 1):
            OpticalTransportSignal.objects.create(
                name=f"OTS {name}", spectrum_service=owner_service(f"{name} band"),
                mode=cards[name].interfacetemplates.get(name="{module}/L").transceiver.modes.get(),
                central_frequency=193_100_000, a_interface=cls.port("a", f"{n}/L"), z_interface=cls.port("b", f"{n}/L"))

    @classmethod
    def port(cls, side, name):
        return Interface.objects.get(device=cls.unit[side], name=name)

    def service(self, name, **fields):
        service = OpticalDigitalService(
            name="ODS", a_interface=self.port("a", name), z_interface=self.port("b", name), **fields)
        service.full_clean()
        service.save()
        return service

    def issues(self, service):
        return [i for i in state_of(service).issues if not i.startswith("OTS ")]

    def test_a_pluggable_behind_a_mux(self):
        service = self.service("1/C1")
        self.assertEqual(service.signal, "100ge")
        self.assertEqual(self.issues(service), [])
        self.assertEqual([str(s) for s in service.transport_signals], ["OTS mux"])

    def test_a_pluggable_and_a_built_in_port_behind_a_switch(self):
        for name, signal, slots in (("2/C1", "400ge", 320), ("2/E", "100ge", 80)):
            with self.subTest(port=name):
                cross_connects = []
                for side in "ab":
                    xc = DigitalCrossConnect(a_interface=self.port(side, name), z_interface=self.port(side, "2/L"),
                                             z_tributary_slots=list(range(1, slots + 1)))
                    xc.full_clean()  # G.709 knows the client by its type
                    xc.save()
                    cross_connects.append(xc)
                service = self.service(name)
                self.assertEqual((service.signal, self.issues(service)), (signal, []))
                service.delete()
                for xc in cross_connects:
                    xc.delete()

    def test_the_type_is_the_installed_interfaces(self):
        port = self.port("a", "1/C1")
        port.type = "10gbase-lr"
        port.save()
        self.assertEqual(Digital().signals(port), {"10ge"})
        with self.assertRaisesMessage(ValidationError, "runs at 10GE, not 100GE: it cannot be this client"):
            self.service("1/C1", signal="100ge")

    def test_a_transceiver_described_wins(self):
        transceiver(self.lr4.interfacetemplates.get(), ("OTU4", "otu4", None))
        self.assertEqual(Digital().signals(self.port("a", "1/C1")), {"otu4"})

    def test_a_type_that_names_no_signal(self):
        for side in "ab":
            self.kit.install(self.unit[side], "C2", self.unknown, parent=self.cards[side, "mux"])
        with self.assertRaisesMessage(ValidationError, "its type in NetBox (Other) names no signal"):
            self.service("1/C2", signal="100ge")
        walk = Digital().walk(self.port("a", "1/C2"))
        self.assertEqual([s["reason"] for s in walk.stops], ["no signal"])
        # From the line's side: the cage is not empty, what is in it says nothing.
        digital = Digital()
        place = digital.where(self.port("a", "1/C1"))
        cage = place.block.module_bay_templates.get(name="C2")
        self.assertEqual(digital.one(place.unit, place.block, cage), (None, "no signal"))
        Module.objects.filter(module_bay__device=self.unit["a"], module_type=self.unknown).delete()
        self.assertEqual(Digital().one(place.unit, place.block, cage), (None, "empty bay"))

    def test_of_several_in_a_cage_the_one_described(self):
        two = ModuleType.objects.create(manufacturer=self.kit.mf, model="Two ports")
        ports = [InterfaceTemplate.objects.create(module_type=two, name=f"{{module}}/{n}", type="100gbase-lr4") for n in (1, 2)]
        InterfaceTemplate.objects.create(module_type=two, name="{module}/mgmt", type="1000base-t", mgmt_only=True)
        self.kit.install(self.unit["a"], "C2", two, parent=self.cards["a", "mux"])
        place = Digital().where(self.port("a", "1/C2/1"))
        self.assertIsNone(Digital().where(self.port("a", "1/C2/mgmt")))
        self.assertEqual(Digital().one(place.unit, place.block, place.port), (None, "several transceivers"))
        transceiver(ports[1], ("100GE", "100ge", None))
        self.assertEqual(Digital().one(place.unit, place.block, place.port), (self.port("a", "1/C2/2"), None))

    def test_routed(self):
        from netbox_dwdm.routing_digital import ends_of

        (end,) = ends_of(self.port("a", "2/C1"), Digital())
        self.assertEqual((end.line, end.new), (self.port("a", "2/L"), True))


class NearestBlockTest(TestCase):
    """
    A chassis with an ODU fabric (a switch with its slots as ports), and cards in the slots: a client
    card whose pluggables the fabric reaches, and a sled with a mux of its own, which keeps its cages.
    """

    @classmethod
    def setUpTestData(cls):
        kit = Kit()
        qsfp28 = kit.pluggable("QSFP28", ("100GE", "100ge", None))
        cfp2 = kit.pluggable("CFP2", ("200G", "otuc2", 75_000), tuning=(191_300_000, 196_100_000))
        chassis = DeviceType.objects.create(manufacturer=kit.mf, model="OTN chassis", slug="otn-chassis")
        slots = [ModuleBayTemplate.objects.create(device_type=chassis, name=f"S{n}", position=str(n)) for n in (1, 2)]
        fabric = OduBlock.objects.create(device_type=chassis, name="FABRIC", kind="switch")
        fabric.module_bay_templates.set(slots)
        client_card = ModuleType.objects.create(manufacturer=kit.mf, model="Client card")
        for n in (1, 2):
            ModuleBayTemplate.objects.create(module_type=client_card, name=f"P{n}", position=f"{{module}}/{n}")
        sled = pluggable_lines_card(kit)
        cls.shelf = kit.device("otn-1", chassis)
        card = kit.install(cls.shelf, "S1", client_card)
        for n in (1, 2):
            kit.install(cls.shelf, f"P{n}", qsfp28, parent=card)
        cls.sled = kit.install(cls.shelf, "S2", sled)
        kit.install(cls.shelf, "L1", cfp2, parent=cls.sled)
        kit.install(cls.shelf, "C3", qsfp28, parent=cls.sled)
        cls.fabric = fabric

    def test_the_fabric_reaches_the_client_cards_pluggables(self):
        digital = Digital()
        place = digital.where(Interface.objects.get(device=self.shelf, name="1/1"))
        self.assertEqual((place.block, place.role), (self.fabric, "port"))
        reached = digital.reached(place.unit, place.block, place.port)
        self.assertEqual(sorted(i.name for i in reached), ["1/1", "1/2"])

    def test_the_sled_keeps_its_cages(self):
        digital = Digital()
        place = digital.where(Interface.objects.get(device=self.shelf, name="2/C3"))
        self.assertEqual(place.block.name, "MUX1")
        slot2 = self.fabric.module_bay_templates.get(name="S2")
        self.assertEqual(digital.reached(Unit("device", self.shelf.pk), self.fabric, slot2), [])


class MuxSlotsTest(TestCase):
    def test_whole_and_slots(self):
        mux = OduBlock(kind="mux", client_signal="100ge")
        self.assertEqual(Digital.mux_slots(mux, 1, "otu4"), WHOLE)
        self.assertEqual(Digital.mux_slots(mux, 4, "otuc4"), tuple(range(241, 321)))
        self.assertIsNone(Digital.mux_slots(mux, 5, "otuc4"))

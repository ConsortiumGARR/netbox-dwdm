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

    def pluggable(self, model, *modes, tuning=None):
        module_type = ModuleType.objects.create(manufacturer=self.mf, model=model)
        port = InterfaceTemplate.objects.create(module_type=module_type, name="{module}", type="other")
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

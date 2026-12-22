from dcim.choices import CableProfileChoices
from dcim.models import (
    Cable,
    Device,
    DeviceRole,
    DeviceType,
    FrontPort,
    FrontPortTemplate,
    Interface,
    InterfaceTemplate,
    Manufacturer,
    Module,
    ModuleBay,
    ModuleBayTemplate,
    ModuleType,
    PortMapping,
    RearPort,
    RearPortTemplate,
    Site,
)
from django.db import connection
from django.test import TestCase

from netbox_dwdm.models import (
    DeviceOrModuleOpticalPin,
    InternalOpticalLink,
    OpticalBlock,
    OpticalCrossConnect,
    DeviceOrModuleTypeOpticalPin,
    Transceiver,
)
from netbox_dwdm.tests.fixtures import owner_service
from netbox_dwdm.trace import DOWN, Tracer, TraceResult, Unit, _Walk


class TraceTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manufacturer = Manufacturer.objects.create(name="Acme", slug="acme")
        cls.site = Site.objects.create(name="Site", slug="site")
        cls.role = DeviceRole.objects.create(name="Optical", slug="optical")

    @classmethod
    def device_type(cls, model):
        return DeviceType.objects.create(manufacturer=cls.manufacturer, model=model, slug=model.lower())

    @classmethod
    def device(cls, name, device_type):
        return Device.objects.create(name=name, device_type=device_type, site=cls.site, role=cls.role)

    @staticmethod
    def pin(hardware_type, block, name, direction, **kwargs):
        field = "device_type" if isinstance(hardware_type, DeviceType) else "module_type"
        return DeviceOrModuleTypeOpticalPin.objects.create(
            **{field: hardware_type}, optical_block=block, name=name, direction=direction, **kwargs
        )

    @staticmethod
    def block(hardware_type, name, block_type, grid=""):
        field = "device_type" if isinstance(hardware_type, DeviceType) else "module_type"
        return OpticalBlock.objects.create(**{field: hardware_type}, name=name, block_type=block_type, grid=grid)

    @staticmethod
    def cable(a, b, **kwargs):
        cable = Cable(a_terminations=[a], b_terminations=[b], **kwargs)
        cable.save()
        return cable

    def test_sql_edges_reach_what_the_trace_reaches(self):
        """
        Parity of the database's edges (netbox_dwdm_optical_next) with trace.py: from every pin of
        a block, downstream, both reach the same pins of the same units.
        """
        for row in DeviceOrModuleOpticalPin.objects.filter(pin__optical_block__isnull=False).select_related("pin"):
            unit = Unit("module", row.module_id) if row.module_id else Unit("device", row.device_id)
            result = TraceResult()
            walk = _Walk(Tracer(), result, ways=(DOWN,))
            walk.optical_start(unit, row.pin_id, None)
            walk.run()
            traced = set(result.pins)
            headings = ["in", "out"] if row.direction == "bidi" else [row.direction]
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT DISTINCT r.device_id, r.module_id, r.pin_id "
                    "FROM netbox_dwdm_optical_reach(%s, %s, '(,)') AS x "
                    "JOIN netbox_dwdm_deviceormoduleopticalpin r ON r.id = x.row_id "
                    "JOIN netbox_dwdm_deviceormoduletypeopticalpin p ON p.id = r.pin_id",
                    [[row.pk] * len(headings), headings],
                )
                reached = {
                    (Unit("module", m) if m else Unit("device", d), pin) for d, m, pin in cursor.fetchall()
                }
            self.assertEqual(reached, traced, f"from {row.pin} on {unit}")

    @staticmethod
    def pins(result, unit):
        """The names of the pins of `unit` the trace reached."""
        return {DeviceOrModuleTypeOpticalPin.objects.get(pk=pin).name for u, pin in result.pins if u == unit}


class AmplifierChainTest(TraceTestCase):
    """Two amplifiers, each a whole device, cabled one after the other."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        amp_type = cls.device_type("Amplifier")
        line_in = FrontPortTemplate.objects.create(device_type=amp_type, name="IN", type="lc", positions=1)
        line_out = FrontPortTemplate.objects.create(device_type=amp_type, name="OUT", type="lc", positions=1)
        amp = cls.block(amp_type, "AMP", "amplifier")
        cls.amp_in = cls.pin(amp_type, amp, "IN", "in", front_port_template=line_in, port_position=1)
        cls.pin(amp_type, amp, "OUT", "out", front_port_template=line_out, port_position=1)
        cls.first = cls.device("amp-1", amp_type)
        cls.second = cls.device("amp-2", amp_type)
        cls.third = cls.device("amp-3", amp_type)
        cls.span = cls.cable(
            FrontPort.objects.get(device=cls.first, name="OUT"), FrontPort.objects.get(device=cls.second, name="IN")
        )

    def test_light_goes_downstream_through_the_cable(self):
        result = Tracer().from_pin(Unit.of(self.first), self.amp_in)
        self.assertEqual(self.pins(result, Unit.of(self.first)), {"IN", "OUT"})
        self.assertEqual(self.pins(result, Unit.of(self.second)), {"IN", "OUT"})
        self.assertEqual(self.pins(result, Unit.of(self.third)), set())
        self.assertIn(self.span.pk, result.cables)

    def test_renamed_ports_still_carry_the_light(self):
        # People rename the ports of an installed unit; they stay the ones made from the templates.
        FrontPort.objects.filter(device=self.first, name="OUT").update(name="LINE 1/1/1")
        FrontPort.objects.filter(device=self.second, name="IN").update(name="LINE 1/1/2")
        result = Tracer().from_pin(Unit.of(self.first), self.amp_in)
        self.assertEqual(self.pins(result, Unit.of(self.second)), {"IN", "OUT"})
        self.assertIn(self.span.pk, result.cables)

    def test_and_upstream_to_where_it_comes_from(self):
        result = Tracer().from_pin(Unit.of(self.second), self.amp_in)
        self.assertEqual(self.pins(result, Unit.of(self.first)), {"IN", "OUT"})

    def test_from_a_component(self):
        port = FrontPort.objects.get(device=self.second, name="OUT")
        result = Tracer().from_component(port)
        self.assertEqual(self.pins(result, Unit.of(self.first)), {"IN", "OUT"})
        self.assertIn(("dcim.frontport", port.pk, 1), result.lanes)

    def test_a_passband_narrows_and_can_stop_the_light(self):
        result = Tracer().from_pin(Unit.of(self.first), self.amp_in, span=(191_000_000, 192_000_000))
        self.assertEqual(self.pins(result, Unit.of(self.second)), {"IN", "OUT"})
        self.amp_in.passband_start, self.amp_in.passband_end = 193_000_000, 194_000_000
        self.amp_in.save()
        result = Tracer().from_pin(Unit.of(self.first), self.amp_in, span=(191_000_000, 192_000_000))
        self.assertEqual(self.pins(result, Unit.of(self.second)), set())


class BackplaneTest(TraceTestCase):
    """A chassis whose backplane joins slot 1 to slot 2; each card holds a subcard."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        chassis_type = cls.device_type("Chassis")
        slot1 = ModuleBayTemplate.objects.create(device_type=chassis_type, name="Slot 1")
        slot2 = ModuleBayTemplate.objects.create(device_type=chassis_type, name="Slot 2")
        s1_in = cls.pin(chassis_type, None, "S1-IN", "in", module_bay_template=slot1, connector="BP1")
        s1_out = cls.pin(chassis_type, None, "S1-OUT", "out", module_bay_template=slot1, connector="BP1")
        s2_in = cls.pin(chassis_type, None, "S2-IN", "in", module_bay_template=slot2, connector="BP1")
        s2_out = cls.pin(chassis_type, None, "S2-OUT", "out", module_bay_template=slot2, connector="BP1")
        InternalOpticalLink.objects.create(source_pin=s1_in, target_pin=s2_out)
        InternalOpticalLink.objects.create(source_pin=s2_in, target_pin=s1_out)

        # A card: light from its subcard goes out on the backplane; light from the backplane
        # goes to the subcard.
        card_type = ModuleType.objects.create(manufacturer=cls.manufacturer, model="Card")
        sub_bay = ModuleBayTemplate.objects.create(module_type=card_type, name="Sub")
        amp = cls.block(card_type, "AMP", "amplifier")
        cls.card_in = cls.pin(card_type, amp, "IN", "in", connector="BP1")
        amp_out = cls.pin(card_type, amp, "OUT", "out")
        to_sub = cls.pin(card_type, None, "TO-SUB", "out", module_bay_template=sub_bay, connector="SC")
        InternalOpticalLink.objects.create(source_pin=amp_out, target_pin=to_sub)
        from_sub = cls.pin(card_type, None, "FROM-SUB", "in", module_bay_template=sub_bay, connector="SC")
        bp_out = cls.pin(card_type, None, "BP-OUT", "out", connector="BP1")
        InternalOpticalLink.objects.create(source_pin=from_sub, target_pin=bp_out)

        # A subcard: a filter between its two connector pins.
        sub_type = ModuleType.objects.create(manufacturer=cls.manufacturer, model="Subcard")
        flt = cls.block(sub_type, "FLT", "filter")
        cls.pin(sub_type, flt, "IN", "in", connector="SC")
        cls.pin(sub_type, flt, "OUT", "out", connector="SC")

        cls.chassis = cls.device("node", chassis_type)
        cls.cards = []
        for name in ("Slot 1", "Slot 2"):
            card = Module.objects.create(
                device=cls.chassis, module_bay=ModuleBay.objects.get(device=cls.chassis, name=name),
                module_type=card_type,
            )
            Module.objects.create(
                device=cls.chassis, module_bay=ModuleBay.objects.get(module=card, name="Sub"), module_type=sub_type
            )
            cls.cards.append(card)

    def test_light_crosses_the_backplane_and_the_subcards(self):
        card1, card2 = (Unit.of(card) for card in self.cards)
        result = Tracer().from_pin(card1, self.card_in)
        self.assertEqual(self.pins(result, Unit.of(self.chassis)), {"S1-IN", "S1-OUT", "S2-IN", "S2-OUT"})
        self.assertEqual(self.pins(result, card2), {"IN", "OUT", "TO-SUB", "FROM-SUB", "BP-OUT"})
        subcard2 = Unit.of(Module.objects.get(module_bay__module=self.cards[1]))
        self.assertEqual(self.pins(result, subcard2), {"IN", "OUT"})
        self.assertIn((self.cards[1].pk, "BP1"), result.bays)

    def test_an_empty_bay_stops_the_trace(self):
        Module.objects.filter(module_bay__module=self.cards[1]).delete()
        result = Tracer().from_pin(Unit.of(self.cards[1]), self.card_in)
        self.assertIn("empty bay", [stop["reason"] for stop in result.stops])


class PatchPanelTest(TraceTestCase):
    """Two amplifiers joined through two patch panels and a trunk between their rear ports."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        amp_type = cls.device_type("Amplifier")
        line_in = FrontPortTemplate.objects.create(device_type=amp_type, name="IN", type="lc", positions=1)
        line_out = FrontPortTemplate.objects.create(device_type=amp_type, name="OUT", type="lc", positions=1)
        amp = cls.block(amp_type, "AMP", "amplifier")
        cls.amp_in = cls.pin(amp_type, amp, "IN", "in", front_port_template=line_in, port_position=1)
        cls.pin(amp_type, amp, "OUT", "out", front_port_template=line_out, port_position=1)
        cls.first = cls.device("amp-1", amp_type)
        cls.second = cls.device("amp-2", amp_type)

        panel_type = cls.device_type("Panel")
        cls.panels = []
        for name in ("panel-1", "panel-2"):
            panel = cls.device(name, panel_type)
            rear = RearPort.objects.create(device=panel, name="TRUNK", type="mpo", positions=2)
            for position in (1, 2):
                front = FrontPort.objects.create(device=panel, name=f"F{position}", type="lc", positions=1)
                PortMapping.objects.create(
                    device=panel, front_port=front, front_port_position=1, rear_port=rear, rear_port_position=position
                )
            cls.panels.append(panel)
        panel1, panel2 = cls.panels
        cls.cable(FrontPort.objects.get(device=cls.first, name="OUT"), FrontPort.objects.get(device=panel1, name="F2"))
        cls.cable(FrontPort.objects.get(device=panel2, name="F2"), FrontPort.objects.get(device=cls.second, name="IN"))

    def trunk(self, **kwargs):
        panel1, panel2 = self.panels
        return self.cable(
            RearPort.objects.get(device=panel1, name="TRUNK"), RearPort.objects.get(device=panel2, name="TRUNK"),
            **kwargs,
        )

    def test_through_port_mappings_and_a_plain_trunk(self):
        self.trunk()
        result = Tracer().from_pin(Unit.of(self.first), self.amp_in)
        self.assertEqual(self.pins(result, Unit.of(self.second)), {"IN", "OUT"})
        self.assertEqual(len(result.mappings), 2)

    def test_through_a_profiled_trunk(self):
        self.trunk(profile=CableProfileChoices.SINGLE_1C2P)
        result = Tracer().from_pin(Unit.of(self.first), self.amp_in)
        self.assertEqual(self.pins(result, Unit.of(self.second)), {"IN", "OUT"})

    def test_a_cabling_without_pins_is_followed_to_its_ends(self):
        self.trunk()
        port = FrontPort.objects.get(device=self.panels[0], name="F1")
        result = Tracer().from_component(port)
        self.assertIn(("dcim.frontport", FrontPort.objects.get(device=self.panels[1], name="F1").pk, 1), result.lanes)
        self.assertEqual(result.pins, set())


class WssTest(TraceTestCase):
    """A transmitter, a ROADM whose WSS sends light from COM to OUT1 or OUT2, and a receiver on each."""

    SLOT = (193_075_000, 193_125_000)
    OTHER = (193_125_000, 193_175_000)

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        tx_type = cls.device_type("Transmitter")
        tx_port = FrontPortTemplate.objects.create(device_type=tx_type, name="TX", type="lc", positions=1)
        cls.laser = cls.pin(tx_type, cls.block(tx_type, "LASER", "amplifier"), "OUT", "out",
                            front_port_template=tx_port, port_position=1)
        rx_type = cls.device_type("Receiver")
        rx_port = FrontPortTemplate.objects.create(device_type=rx_type, name="RX", type="lc", positions=1)
        detector = cls.block(rx_type, "DET", "amplifier")
        cls.pin(rx_type, detector, "IN", "in", front_port_template=rx_port, port_position=1)

        roadm_type = cls.device_type("ROADM")
        wss = cls.block(roadm_type, "WSS", "wss", grid="itu-flex")
        ports = {
            name: FrontPortTemplate.objects.create(device_type=roadm_type, name=name, type="lc", positions=1)
            for name in ("LINE", "DROP1", "DROP2")
        }
        cls.com = cls.pin(roadm_type, wss, "COM", "in", front_port_template=ports["LINE"], port_position=1)
        cls.out1 = cls.pin(roadm_type, wss, "OUT1", "out", front_port_template=ports["DROP1"], port_position=1)
        cls.out2 = cls.pin(roadm_type, wss, "OUT2", "out", front_port_template=ports["DROP2"], port_position=1)

        cls.tx = cls.device("tx", tx_type)
        cls.roadm = cls.device("roadm", roadm_type)
        cls.rx1 = cls.device("rx-1", rx_type)
        cls.rx2 = cls.device("rx-2", rx_type)
        port = lambda device, name: FrontPort.objects.get(device=device, name=name)  # noqa: E731
        cls.cable(port(cls.tx, "TX"), port(cls.roadm, "LINE"))
        cls.cable(port(cls.roadm, "DROP1"), port(cls.rx1, "RX"))
        cls.cable(port(cls.roadm, "DROP2"), port(cls.rx2, "RX"))

    def xc(self, target, span):
        xc = OpticalCrossConnect.objects.create(
            device=self.roadm, source_pin=self.com, target_pin=target, frequency_start=span[0], frequency_end=span[1]
        )
        xc.spectrum_services.add(owner_service())
        return xc

    def reached(self, span=None):
        result = Tracer().from_pin(Unit.of(self.tx), self.laser, span=span)
        return result, {name for name, d in (("rx-1", self.rx1), ("rx-2", self.rx2)) if self.pins(result, Unit.of(d))}

    def test_without_cross_connects_the_trace_stops_at_the_wss(self):
        result, reached = self.reached()
        self.assertEqual(reached, set())
        self.assertIn("switch", [stop["reason"] for stop in result.stops])

    def test_light_follows_the_cross_connect_of_its_slot(self):
        xc1 = self.xc(self.out1, self.SLOT)
        self.xc(self.out2, self.OTHER)
        result, reached = self.reached(span=self.SLOT)
        self.assertEqual(reached, {"rx-1"})
        self.assertIn(("optical", xc1.pk), result.cross_connects)
        self.assertEqual(self.reached()[1], {"rx-1", "rx-2"})  # any spectrum: both slots

    def test_upstream_through_the_wss(self):
        self.xc(self.out2, self.SLOT)
        rx_in = DeviceOrModuleTypeOpticalPin.objects.get(device_type=self.rx2.device_type, name="IN")
        result = Tracer().from_pin(Unit.of(self.rx2), rx_in)
        self.assertEqual(self.pins(result, Unit.of(self.tx)), {"OUT"})


class RearPortAndInterfaceTest(TraceTestCase):
    """
    A transmitter whose laser is on a rear port, cabled to a receiver with a grey transceiver on an
    interface: no pins, the light ends there.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        tx_type = cls.device_type("Rear transmitter")
        rear = RearPortTemplate.objects.create(device_type=tx_type, name="MPO", type="mpo", positions=2)
        cls.laser = cls.pin(tx_type, cls.block(tx_type, "LASER", "amplifier"), "OUT", "out",
                            rear_port_template=rear, port_position=1)
        rx_type = cls.device_type("Grey receiver")
        sfp = InterfaceTemplate.objects.create(device_type=rx_type, name="sfp", type="10gbase-x-sfpp")
        Transceiver.objects.create(interface_template=sfp)
        cls.tx = cls.device("tx", tx_type)
        cls.rx = cls.device("rx", rx_type)
        cls.cable(RearPort.objects.get(device=cls.tx, name="MPO"), Interface.objects.get(device=cls.rx, name="sfp"))

    def test_light_leaves_a_rear_port_and_enters_an_interface(self):
        result = Tracer().from_pin(Unit.of(self.tx), self.laser)
        sfp = Interface.objects.get(device=self.rx, name="sfp")
        self.assertIn(("dcim.interface", sfp.pk, 1), result.lanes)
        self.assertEqual(self.pins(result, Unit.of(self.rx)), set())

    def test_from_the_transceiver(self):
        result = Tracer().from_transceiver(Interface.objects.get(device=self.rx, name="sfp"))
        self.assertEqual(self.pins(result, Unit.of(self.tx)), {"OUT"})


class BidiTest(TraceTestCase):
    """
    A router's BiDi transceiver (one fibre, interface eth1) cabled to a circulator's common port; the
    circulator's in and out ports are cabled from a laser and to a receiver:

        LASER (TX) ── ADD ─▶ CIRC.IN ─▶ COM ══ eth1 (BiDi) ROUTER
        RECEIVER (RX) ◀── DROP ◀─ CIRC.OUT ◀─ COM
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        router_type = cls.device_type("Router")
        eth1 = InterfaceTemplate.objects.create(device_type=router_type, name="eth1", type="1000base-bx10-d")
        Transceiver.objects.create(interface_template=eth1)

        circ_type = cls.device_type("Circulator shelf")
        ports = {
            name: FrontPortTemplate.objects.create(device_type=circ_type, name=name, type="lc", positions=1)
            for name in ("COM", "ADD", "DROP")
        }
        circ = cls.block(circ_type, "CIRC", "circulator")
        cls.pin(circ_type, circ, "COM", "bidi", front_port_template=ports["COM"], port_position=1)
        cls.pin(circ_type, circ, "IN", "in", front_port_template=ports["ADD"], port_position=1)
        cls.pin(circ_type, circ, "OUT", "out", front_port_template=ports["DROP"], port_position=1)

        laser_type = cls.device_type("Laser")
        tx = FrontPortTemplate.objects.create(device_type=laser_type, name="TX", type="lc", positions=1)
        cls.pin(laser_type, None, "TX", "out", front_port_template=tx, port_position=1)
        receiver_type = cls.device_type("Receiver")
        rx = FrontPortTemplate.objects.create(device_type=receiver_type, name="RX", type="lc", positions=1)
        cls.pin(receiver_type, None, "RX", "in", front_port_template=rx, port_position=1)

        cls.router = cls.device("router-1", router_type)
        cls.shelf = cls.device("circ-1", circ_type)
        cls.laser = cls.device("laser-1", laser_type)
        cls.receiver = cls.device("rx-1", receiver_type)
        cls.eth1 = Interface.objects.get(device=cls.router, name="eth1")
        cls.cable(cls.eth1, FrontPort.objects.get(device=cls.shelf, name="COM"))
        cls.cable(FrontPort.objects.get(device=cls.laser, name="TX"), FrontPort.objects.get(device=cls.shelf, name="ADD"))
        cls.cable(FrontPort.objects.get(device=cls.shelf, name="DROP"), FrontPort.objects.get(device=cls.receiver, name="RX"))

    def test_light_from_the_bidi_transceiver_goes_to_the_out_port_only(self):
        result = Tracer().from_transceiver(self.eth1, downstream_only=True)
        self.assertEqual(self.pins(result, Unit.of(self.shelf)), {"COM", "OUT"})
        self.assertEqual(self.pins(result, Unit.of(self.receiver)), {"RX"})
        self.assertEqual(self.pins(result, Unit.of(self.laser)), set())

    def test_light_into_the_in_port_reaches_the_bidi_optic_never_the_out_port(self):
        tx = FrontPort.objects.get(device=self.laser, name="TX")
        result = Tracer().from_component(tx, downstream_only=True)
        self.assertEqual(self.pins(result, Unit.of(self.shelf)), {"IN", "COM"})
        self.assertIn(("dcim.interface", self.eth1.pk, 1), result.lanes)
        self.assertEqual(self.pins(result, Unit.of(self.receiver)), set())

    def test_upstream_of_the_receiver_is_the_bidi_optic(self):
        rx = FrontPort.objects.get(device=self.receiver, name="RX")
        result = Tracer().from_component(rx)
        self.assertIn(("dcim.interface", self.eth1.pk, 1), result.lanes)
        self.assertEqual(self.pins(result, Unit.of(self.shelf)) & {"OUT", "COM"}, {"OUT", "COM"})

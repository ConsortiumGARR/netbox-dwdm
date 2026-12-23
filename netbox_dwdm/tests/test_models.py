from dcim.models import (
    Device,
    DeviceRole,
    DeviceType,
    InterfaceTemplate,
    Manufacturer,
    ModuleBayTemplate,
    ModuleType,
    RearPortTemplate,
    Site,
)
from django.core.exceptions import ValidationError
from django.http import QueryDict
from django.db import DatabaseError, IntegrityError, transaction
from django.test import TestCase

from netbox_dwdm import g709
from netbox_dwdm.digital import Digital
from netbox_dwdm.models import (
    DigitalCrossConnect,
    InternalOpticalLink,
    OpticalBlock,
    OpticalCrossConnect,
    OpticalLayout,
    DeviceOrModuleTypeOpticalPin,
    OduBlock,
    SiteDiagramLayout,
    Transceiver,
    TransceiverMode,
)

from .fixtures import make_hardware_types, make_switchponder, owner_service


def valid(obj):
    """Validate `obj` the way a form or the API does, save it and return it."""
    obj.full_clean()
    obj.save()
    return obj


class HardwareTypeTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.chassis, cls.bay, cls.card, cls.line_in, cls.line_out = make_hardware_types()
        cls.other_card = ModuleType.objects.create(manufacturer=cls.card.manufacturer, model="Other card")

    def block(self, name, block_type, grid="", card=None):
        return valid(OpticalBlock(module_type=card or self.card, name=name, block_type=block_type, grid=grid))

    def pin(self, block, name, direction, card=None, **kwargs):
        card = block.module_type if block else (card or self.card)
        return valid(DeviceOrModuleTypeOpticalPin(
            module_type=card, optical_block=block, name=name, direction=direction, **kwargs
        ))

    def link(self, source, target):
        return valid(InternalOpticalLink(source_pin=source, target_pin=target))


class OpticalBlockTest(HardwareTypeTestCase):
    def test_belongs_to_exactly_one_hardware_type(self):
        with self.assertRaises(ValidationError):
            OpticalBlock(name="AMP", block_type="amplifier").full_clean()
        with self.assertRaises(ValidationError):
            OpticalBlock(
                device_type=self.chassis, module_type=self.card, name="AMP", block_type="amplifier"
            ).full_clean()

    def test_grid_only_on_a_wss(self):
        self.block("WSS", "wss", grid="itu-flex")
        with self.assertRaises(ValidationError):
            self.block("WSS2", "wss")  # a WSS needs a grid
        with self.assertRaises(ValidationError):
            self.block("AMP", "amplifier", grid="free")  # an amplifier has none

    def test_names_are_unique_per_hardware_type(self):
        self.block("AMP", "amplifier")
        self.block("AMP", "amplifier", card=self.other_card)  # another card may reuse the name
        with self.assertRaises(ValidationError):
            self.block("AMP", "voa")

    def test_type_change_keeps_the_shape(self):
        wss = self.block("WSS", "wss", grid="free")
        self.pin(wss, "IN", "in")
        self.pin(wss, "OUT1", "out")
        self.pin(wss, "OUT2", "out")
        wss.block_type, wss.grid = "demux", ""
        valid(wss)  # 1x2: a demux
        wss.block_type = "amplifier"
        with self.assertRaisesMessage(ValidationError, "This one has OUT1, OUT2."):
            wss.full_clean()

class DeviceOrModuleTypeOpticalPinTest(HardwareTypeTestCase):
    def test_str_names_the_block(self):
        amp = self.block("AMP", "amplifier")
        self.assertEqual(str(self.pin(amp, "IN", "in")), "AMP.IN")
        self.assertEqual(str(self.pin(None, "MON", "out", connector="BP1")), "MON")

    def test_a_bidi_pin_is_the_whole_fibre_of_its_lane(self):
        self.pin(None, "LINE", "bidi", front_port_template=self.line_in, port_position=1)
        with self.assertRaisesMessage(ValidationError, "This lane is a single fibre"):
            self.pin(None, "RX", "in", front_port_template=self.line_in, port_position=1)
        rx = self.pin(None, "RX", "in", front_port_template=self.line_out, port_position=1)
        with self.assertRaisesMessage(ValidationError, "is the whole fibre of its lane"):
            self.pin(None, "LINE2", "bidi", front_port_template=rx.front_port_template, port_position=1)
        sfp = InterfaceTemplate.objects.create(module_type=self.card, name="sfp", type="1000base-bx10-d")
        self.pin(None, "SFP", "bidi", interface_template=sfp)  # an interface is one lane too

    def test_a_common_port_on_passive_blocks_only_and_one_per_block(self):
        for block_type, grid in (("amplifier", ""), ("filter", ""), ("wss", "free"), ("oxc", "")):
            with self.assertRaisesMessage(ValidationError, "has no BiDi pin"):
                self.pin(self.block(block_type.upper(), block_type, grid=grid), "COM", "bidi")
        combiner = self.block("CMB", "combiner")
        self.pin(combiner, "COM", "bidi")
        with self.assertRaisesMessage(ValidationError, "already has its BiDi pin, COM"):
            self.pin(combiner, "COM2", "bidi")

    def test_a_mux_with_a_common_port_takes_any_number_of_both(self):
        awg = self.block("AWG", "mux")
        self.pin(awg, "COM", "bidi")
        for i in (1, 2):
            self.pin(awg, f"IN{i}", "in", passband_start=193_000_000 + i * 100_000, passband_end=193_050_000 + i * 100_000)
            self.pin(awg, f"OUT{i}", "out", passband_start=194_000_000 + i * 100_000, passband_end=194_050_000 + i * 100_000)
        plain = self.block("MUX", "mux")
        self.pin(plain, "OUT", "out")
        with self.assertRaises(ValidationError):
            self.pin(plain, "OUT2", "out")  # without a common port a mux is still Nx1

    def test_a_circulator_has_one_in_one_out_a_common_port_and_no_passband(self):
        circulator = self.block("CIRC", "circulator")
        self.pin(circulator, "IN", "in")
        self.pin(circulator, "OUT", "out")
        self.pin(circulator, "COM", "bidi")
        with self.assertRaises(ValidationError):
            self.pin(circulator, "IN2", "in")
        other = self.block("CIRC2", "circulator")
        with self.assertRaisesMessage(ValidationError, "no passband"):
            self.pin(other, "IN", "in", passband_start=193_000_000, passband_end=193_100_000)

    def test_a_block_type_change_keeps_its_bidi_pin_possible(self):
        awg = self.block("AWG", "mux")
        self.pin(awg, "COM", "bidi")
        awg.block_type = "amplifier"
        with self.assertRaisesMessage(ValidationError, "can't keep the BiDi pin COM"):
            awg.full_clean()

    def test_block_and_ports_belong_to_the_same_hardware_type(self):
        foreign = self.block("AMP", "amplifier", card=self.other_card)
        with self.assertRaises(ValidationError):
            valid(DeviceOrModuleTypeOpticalPin(module_type=self.card, optical_block=foreign, name="IN", direction="in"))
        with self.assertRaises(ValidationError):
            self.pin(None, "IN", "in", card=self.other_card, front_port_template=self.line_in, port_position=1)

    def test_faceplate_position_exists_and_holds_one_pin_per_direction(self):
        amp = self.block("AMP", "amplifier")
        self.pin(amp, "IN", "in", front_port_template=self.line_in, port_position=1)
        with self.assertRaises(ValidationError):
            self.pin(amp, "IN2", "in", front_port_template=self.line_in, port_position=1)
        with self.assertRaises(ValidationError):
            self.pin(amp, "IN3", "in", front_port_template=self.line_in, port_position=2)  # only 1 position

    def test_a_pin_has_a_block_or_a_surface(self):
        with self.assertRaises(ValidationError):
            self.pin(None, "LOST", "in")

    def test_faceplate_or_connector_not_both(self):
        with self.assertRaises(ValidationError):
            self.pin(None, "IN", "in", front_port_template=self.line_in, port_position=1, connector="BP1")

    def test_chassis_pins_face_a_bay_connector(self):
        valid(DeviceOrModuleTypeOpticalPin(
            device_type=self.chassis, module_bay_template=self.bay, connector="BP1", name="S1-IN", direction="in"
        ))
        with self.assertRaises(ValidationError):  # a bay needs a connector name
            valid(DeviceOrModuleTypeOpticalPin(device_type=self.chassis, module_bay_template=self.bay, name="S1-OUT", direction="out"))

    def test_optical_pins_on_a_rear_port_position(self):
        rear = RearPortTemplate.objects.create(module_type=self.card, name="MPO", type="mpo", positions=2)
        amp = self.block("AMP", "amplifier")
        self.pin(amp, "IN", "in", rear_port_template=rear, port_position=2)
        with self.assertRaises(ValidationError):  # the same lane again
            self.pin(None, "IN2", "in", rear_port_template=rear, port_position=2)
        with self.assertRaises(ValidationError):  # no position 3
            self.pin(amp, "OUT", "out", rear_port_template=rear, port_position=3)
        with self.assertRaises(ValidationError):  # a rear port needs a position
            self.pin(amp, "OUT", "out", rear_port_template=rear)
        with self.assertRaises(ValidationError):  # one surface only
            self.pin(amp, "OUT", "out", rear_port_template=rear, port_position=1, connector="BP1")

    def test_an_interface_takes_an_rx_and_a_tx(self):
        sfp = InterfaceTemplate.objects.create(module_type=self.card, name="sfp", type="10gbase-x-sfpp")
        self.pin(None, "RX", "in", interface_template=sfp)
        self.pin(None, "TX", "out", interface_template=sfp)
        with self.assertRaises(ValidationError):  # a second Rx
            self.pin(None, "RX2", "in", interface_template=sfp)
        with self.assertRaises(ValidationError):  # one surface only
            self.pin(None, "RX3", "in", interface_template=sfp, connector="BP1")

    def test_passband_and_loss(self):
        flt = self.block("FLT", "filter")
        self.pin(flt, "OUT", "out", passband_start=191_300_000, passband_end=191_350_000, insertion_loss_db=1.5)
        with self.assertRaises(ValidationError):
            self.pin(flt, "IN", "in", passband_start=191_350_000, passband_end=191_300_000)

    def test_one_by_one_blocks_have_one_pin_each_way(self):
        for block_type in ("amplifier", "voa", "filter"):
            block = self.block(block_type.upper(), block_type)
            self.pin(block, "IN", "in")
            self.pin(block, "OUT", "out")
            with self.assertRaisesMessage(ValidationError, "Describe a tap as a splitter block"):
                self.pin(block, "MON", "out")
            with self.assertRaises(ValidationError):
                self.pin(block, "IN2", "in")

    def test_demux_has_one_in_pin_and_mux_one_out_pin(self):
        demux = self.block("DMX", "demux")
        self.pin(demux, "IN", "in")
        for i in range(1, 4):
            self.pin(demux, f"OUT{i}", "out")
        with self.assertRaisesMessage(ValidationError, "A Demux block has one in pin."):
            self.pin(demux, "IN2", "in")
        mux = self.block("MX", "mux")
        self.pin(mux, "OUT", "out")
        for i in range(1, 4):
            self.pin(mux, f"IN{i}", "in")
        with self.assertRaises(ValidationError):
            self.pin(mux, "OUT2", "out")

    def test_n_by_m_blocks_take_any_number_of_pins(self):
        for block_type, grid in (("wss", "free"), ("oxc", ""), ("splitter", ""), ("combiner", "")):
            block = self.block(block_type.upper(), block_type, grid=grid)
            for i in range(1, 3):
                self.pin(block, f"IN{i}", "in")
                self.pin(block, f"OUT{i}", "out")

    def test_editing_a_pin_keeps_its_own_place(self):
        amp = self.block("AMP", "amplifier")
        pin = self.pin(amp, "IN", "in")
        pin.description = "edited"
        valid(pin)  # the pin itself is not a second in pin

class InternalOpticalLinkTest(HardwareTypeTestCase):
    def setUp(self):
        self.voa = self.block("VOA", "voa")
        self.amp = self.block("AMP", "amplifier")
        self.voa_in = self.pin(self.voa, "IN", "in")
        self.voa_out = self.pin(self.voa, "OUT", "out")
        self.amp_in = self.pin(self.amp, "IN", "in")
        self.amp_out = self.pin(self.amp, "OUT", "out")

    def test_light_flows_from_an_out_pin_to_an_in_pin(self):
        self.link(self.voa_out, self.amp_in)
        with self.assertRaises(ValidationError):
            self.link(self.amp_in, self.voa_out)

    def test_hardware_type_end_points_flow_the_other_way(self):
        # Light enters the card through LINE-IN and leaves through LINE-OUT.
        line_in = self.pin(None, "LINE-IN", "in", front_port_template=self.line_in, port_position=1)
        line_out = self.pin(None, "LINE-OUT", "out", front_port_template=self.line_out, port_position=1)
        self.link(line_in, self.voa_in)
        self.link(self.amp_out, line_out)

    def test_a_pin_is_one_fibre_end(self):
        self.link(self.voa_out, self.amp_in)
        other = self.pin(self.block("AMP2", "amplifier"), "IN", "in")
        with self.assertRaises(ValidationError):
            self.link(self.voa_out, other)

    def test_a_block_pin_has_a_link_or_a_surface(self):
        faced = self.pin(self.block("AMP2", "amplifier"), "IN", "in", front_port_template=self.line_in, port_position=1)
        with self.assertRaisesMessage(ValidationError, "has a link or surfaces, not both"):
            self.link(self.voa_out, faced)
        self.link(self.voa_out, self.amp_in)
        self.amp_in.front_port_template, self.amp_in.port_position = self.line_out, 1
        with self.assertRaisesMessage(ValidationError, "has a link or surfaces, not both"):
            self.amp_in.full_clean()

    def test_a_bidi_pin_links_to_a_bidi_pin_once(self):
        circulator = self.block("CIRC", "circulator")
        com = self.pin(circulator, "COM", "bidi")
        line = self.pin(None, "LINE", "bidi", connector="BP1")
        with self.assertRaisesMessage(ValidationError, "it links to another BiDi pin"):
            self.link(self.voa_out, com)
        self.link(line, com)
        other = self.pin(None, "LINE2", "bidi", connector="BP2")
        with self.assertRaisesMessage(ValidationError, "already has a link"):
            self.link(com, other)

    def test_both_ends_on_the_same_hardware_type(self):
        foreign = self.pin(self.block("AMP", "amplifier", card=self.other_card), "IN", "in")
        with self.assertRaises(ValidationError):
            self.link(self.voa_out, foreign)


class CrossConnectTestCase(TestCase):
    """A ROADM (device type) with a flex-grid WSS and an OXC; one installed."""

    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="Acme", slug="acme")
        roadm = DeviceType.objects.create(manufacturer=manufacturer, model="ROADM", slug="roadm")
        cls.wss = OpticalBlock.objects.create(device_type=roadm, name="WSS", block_type="wss", grid="itu-flex")
        cls.oxc = OpticalBlock.objects.create(device_type=roadm, name="OXC", block_type="oxc")
        pin = lambda block, name, direction, **kw: DeviceOrModuleTypeOpticalPin.objects.create(  # noqa: E731
            device_type=roadm, optical_block=block, name=name, direction=direction, **kw
        )
        cls.common = pin(cls.wss, "COM", "in")
        cls.out1 = pin(cls.wss, "OUT1", "out", passband_start=191_300_000, passband_end=196_100_000)
        cls.out2 = pin(cls.wss, "OUT2", "out")
        cls.oxc_in = pin(cls.oxc, "IN", "in")
        cls.oxc_out = pin(cls.oxc, "OUT", "out")
        site = Site.objects.create(name="Site", slug="site")
        role = DeviceRole.objects.create(name="ROADM", slug="roadm")
        cls.node = Device.objects.create(name="node", device_type=roadm, site=site, role=role)
        cls.other_type = DeviceType.objects.create(manufacturer=manufacturer, model="Other", slug="other")
        cls.other = Device.objects.create(name="other", device_type=cls.other_type, site=site, role=role)
        cls.owner = owner_service()

    # 193.1 THz ± 25 GHz: a 50 GHz slot on the flexible grid.
    SLOT = (193_075_000, 193_125_000)
    NEXT = (193_125_000, 193_175_000)

    def optical(self, source, target, span=SLOT, device=None):
        xc = valid(OpticalCrossConnect(
            device=device or self.node, source_pin=source, target_pin=target,
            frequency_start=span[0] if span else None, frequency_end=span[1] if span else None,
        ))
        xc.spectrum_services.add(self.owner)
        return xc


class OpticalCrossConnectTest(CrossConnectTestCase):
    def test_a_wss_switches_a_slot_from_an_in_pin_to_an_out_pin(self):
        xc = self.optical(self.common, self.out1)
        self.assertEqual(str(xc), "WSS.COM → WSS.OUT1 193.075–193.125 THz")
        with self.assertRaises(ValidationError):
            self.optical(self.out1, self.common)  # backwards
        with self.assertRaises(ValidationError):
            self.optical(self.common, self.out2, span=None)  # a WSS needs a slot

    def test_the_slot_is_on_the_flex_grid_and_in_the_passband(self):
        with self.assertRaises(ValidationError):
            self.optical(self.common, self.out2, span=(193_080_000, 193_130_000))  # centre off the grid
        with self.assertRaises(ValidationError):
            self.optical(self.common, self.out1, span=(196_075_000, 196_125_000))  # beyond OUT1's passband

    def test_overlapping_slots_on_a_pin_are_refused(self):
        self.optical(self.common, self.out1)
        with self.assertRaisesMessage(ValidationError, "Delete it first"):
            self.optical(self.common, self.out2)  # the same slot from COM again
        self.optical(self.common, self.out2, span=self.NEXT)  # the next slot is free

    def test_the_database_refuses_an_overlap_too(self):
        self.optical(self.common, self.out1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            OpticalCrossConnect.objects.create(
                device=self.node, source_pin=self.common, target_pin=self.out2,
                frequency_start=self.SLOT[0], frequency_end=self.SLOT[1],
            )

    def test_an_oxc_switches_the_whole_fibre(self):
        self.optical(self.oxc_in, self.oxc_out, span=None)
        with self.assertRaises(ValidationError):
            self.optical(self.oxc_in, self.oxc_out, span=self.SLOT)

    def test_pins_of_the_unit_type_and_of_one_switch(self):
        with self.assertRaises(ValidationError):
            self.optical(self.common, self.out1, device=self.other)
        with self.assertRaises(ValidationError):
            self.optical(self.common, self.oxc_out)
        with self.assertRaises(ValidationError):
            valid(OpticalCrossConnect(source_pin=self.common, target_pin=self.out1))  # no unit


class TransceiverTest(HardwareTypeTestCase):
    def test_a_transceiver_is_an_interface(self):
        port = InterfaceTemplate.objects.create(module_type=self.card, name="{module}", type="400gbase-x-qsfpdd")
        zr = valid(Transceiver(interface_template=port, grid="itu-flex", tuning_range_start=191_300_000,
                               tuning_range_end=196_100_000))
        self.assertEqual(str(zr), str(self.card))  # a pluggable's: its module type
        self.assertEqual(zr.hardware_type, self.card)
        with self.assertRaises(ValidationError):  # one per interface
            valid(Transceiver(interface_template=port))
        named = InterfaceTemplate.objects.create(module_type=self.card, name="L1", type="other")
        self.assertEqual(str(valid(Transceiver(interface_template=named))), f"{self.card} L1")

    def test_a_laser_that_tunes_has_a_grid_and_a_range(self):
        port = InterfaceTemplate.objects.create(module_type=self.card, name="L1", type="other")
        with self.assertRaises(ValidationError):
            valid(Transceiver(interface_template=port, tuning_range_start=191_300_000, tuning_range_end=196_100_000))
        with self.assertRaises(ValidationError):
            valid(Transceiver(interface_template=port, grid="itu-flex", tuning_range_start=196_100_000,
                              tuning_range_end=191_300_000))

    def test_modes_say_what_g709_carries(self):
        port = InterfaceTemplate.objects.create(module_type=self.card, name="L1", type="other")
        trx = valid(Transceiver(interface_template=port, grid="itu-flex"))
        mode = valid(TransceiverMode(transceiver=trx, name="400G-16QAM", signal="otuc4", carrier_width=75_000))
        self.assertEqual(mode.signal_summary, "carries ODUC4: 400G, 320 tributary slots of 1.25G, in fours")
        with self.assertRaises(ValidationError):  # names are unique per transceiver
            valid(TransceiverMode(transceiver=trx, name="400G-16QAM", signal="otuc4"))


class OduBlockTest(HardwareTypeTestCase):
    def setUp(self):
        self.line = InterfaceTemplate.objects.create(module_type=self.card, name="L1", type="other")
        valid(Transceiver(interface_template=self.line, grid="itu-flex"))
        self.cages = [ModuleBayTemplate.objects.create(module_type=self.card, name=f"C{n}") for n in (10, 2, 1)]

    def mux(self, name="MUX", **fields):
        return OduBlock(module_type=self.card, name=name, kind="mux", **fields)

    def test_a_mux_has_one_line_and_a_client_signal_a_switch_neither(self):
        with self.assertRaises(ValidationError):
            valid(self.mux())  # no line, no signal
        with self.assertRaises(ValidationError):
            valid(self.mux(line_interface_template=self.line))  # no signal
        valid(self.mux(line_interface_template=self.line, client_signal="100ge"))
        with self.assertRaises(ValidationError):
            valid(OduBlock(module_type=self.card, name="SW", kind="switch", client_signal="100ge"))

    def test_clients_in_natural_order(self):
        mux = valid(self.mux(line_interface_template=self.line, client_signal="100ge"))
        mux.check_ports([], self.cages)
        mux.module_bay_templates.set(self.cages)
        self.assertEqual([p.name for p in mux.ports()], ["C1", "C2", "C10"])

    def test_ports_are_the_types_own_and_in_one_block(self):
        mux = valid(self.mux(line_interface_template=self.line, client_signal="100ge"))
        foreign = ModuleBayTemplate.objects.create(module_type=self.other_card, name="X")
        with self.assertRaisesMessage(ValidationError, "different hardware type"):
            mux.check_ports([], [foreign])
        with self.assertRaisesMessage(ValidationError, "is the line"):
            mux.check_ports([self.line], [])
        mux.module_bay_templates.set(self.cages[:1])
        switch = OduBlock(module_type=self.card, name="SW", kind="switch")
        with self.assertRaisesMessage(ValidationError, "a port of another ODU block"):
            switch.check_ports([], self.cages)

    def test_an_interface_port_has_a_signal(self):
        bare = InterfaceTemplate.objects.create(module_type=self.card, name="C9", type="other")
        mux = valid(self.mux(line_interface_template=self.line, client_signal="100ge"))
        mux.check_ports([bare], [])  # the mux says what its clients carry
        mux.line_interface_template = bare
        with self.assertRaisesMessage(ValidationError, "C9 has no transceiver: describe it first"):
            mux.check_ports([], self.cages)
        OduBlock.objects.all().delete()  # its line is free again
        switch = OduBlock(module_type=self.card, name="SW", kind="switch")
        with self.assertRaisesMessage(ValidationError, "its type in NetBox (Other) names no signal"):
            switch.check_ports([self.line, bare], [])
        bare.type = "100gbase-lr4"
        bare.save()
        switch.check_ports([self.line, bare], [])

    def test_the_clients_say_their_signal(self):
        def port(name, type):
            return InterfaceTemplate.objects.create(module_type=self.card, name=name, type=type)

        lr4, sr10, sr4 = port("E1", "100gbase-lr4"), port("E2", "100gbase-x-cfp"), port("E3", "400gbase-sr4")
        other = port("E4", "other")
        self.assertEqual(OduBlock.client_signal_of([lr4, sr10]), "100ge")
        self.assertEqual(OduBlock.client_signal_of([lr4, sr4]), "")
        self.assertEqual(OduBlock.client_signal_of([lr4, other]), "")
        self.assertEqual(OduBlock.client_signal_of([]), "")
        trx = valid(Transceiver(interface_template=other))
        valid(TransceiverMode(transceiver=trx, name="100GE", signal="100ge"))
        self.assertEqual(OduBlock.client_signal_of([lr4, other]), "100ge")

    def test_a_client_signal_g709_maps(self):
        mux = self.mux(line_interface_template=self.line, client_signal="otuc2")
        with self.assertRaisesMessage(ValidationError, "multiplexes no ODU"):
            mux.check_ports([], self.cages)
        for signal in ("800ge", "1600ge"):  # 1.6TE has no ODU: whole on a 1.6TE line
            mux = self.mux(line_interface_template=self.line, client_signal=signal)
            mux.check_ports([], self.cages[:1])
            self.assertEqual(Digital.mux_slots(mux, 1, signal), g709.WHOLE)
        self.assertIsNone(Digital.mux_slots(mux, 1, "otuc16"))

    def test_mux_slots_follow_the_line_mode(self):
        mux = self.mux(line_interface_template=self.line, client_signal="100ge")
        self.assertEqual(Digital.mux_slots(mux, 1, "otuc2"), tuple(range(1, 81)))
        self.assertEqual(Digital.mux_slots(mux, 2, "otuc2"), tuple(range(81, 161)))
        self.assertIsNone(Digital.mux_slots(mux, 2, "otuc1"))  # one 100GE fills a 100G line
        self.assertEqual(Digital.mux_slots(mux, 1, "otu4"), g709.WHOLE)
        self.assertIsNone(Digital.mux_slots(mux, 2, "otu4"))
        ten = self.mux(line_interface_template=self.line, client_signal="10ge")
        self.assertEqual(Digital.mux_slots(ten, 10, "otu4"), tuple(range(73, 81)))


class DigitalCrossConnectTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.swp = make_switchponder()

    def xc(self, a, z, a_slots=(), z_slots=()):
        return valid(DigitalCrossConnect(
            a_interface=self.swp[a], a_tributary_slots=list(a_slots), z_interface=self.swp[z],
            z_tributary_slots=list(z_slots),
        ))

    def signal(self, line, mode_name):
        from netbox_dwdm.models import OpticalTransportSignal

        mode = TransceiverMode.objects.get(transceiver__interface_template__name=line, name=mode_name)
        other = "L1" if line == "L2" else "L2"
        return OpticalTransportSignal.objects.create(
            name=f"{line} at {mode_name}", spectrum_service=owner_service(f"{line} band"), mode=mode,
            central_frequency=193_100_000, a_interface=self.swp[line], z_interface=self.swp[other],
        )

    def test_a_client_takes_as_many_line_slots_as_g709_says(self):
        xc = self.xc("C1", "L1", (), range(1, 81))  # 100GE: 80 slots of 1.25G in an ODUC2
        self.assertEqual(str(xc), "swp-1 C1 ⇄ swp-1 L1 [1-80]")
        with self.assertRaisesMessage(ValidationError, "takes 80 tributary slots"):
            self.xc("C2", "L1", (), range(81, 101))
        self.xc("C4", "L1", (), range(81, 89))  # a 10GE: an ODU2e, 8 slots
        with self.assertRaisesMessage(ValidationError, "beyond"):
            self.xc("C2", "L2", (), range(161, 241))

    def test_the_line_mode_decides_when_it_has_a_transport_signal(self):
        self.signal("L2", "100G")
        with self.assertRaisesMessage(ValidationError, "beyond"):
            self.xc("C1", "L2", (), range(81, 161))
        with self.assertRaisesMessage(ValidationError, "Whole to whole"):
            self.xc("C4", "L2")  # a 10GE is not an OTU4's ODU
        self.xc("C1", "L2")  # a 100GE in an OTU4: the whole line

    def test_on_an_oducn_slots_go_in_fours(self):
        self.signal("L1", "200G")
        with self.assertRaisesMessage(ValidationError, "go in fours"):
            self.xc("C4", "L1", (), range(3, 11))
        self.xc("C4", "L1", (), (*range(1, 5), *range(9, 13)))  # two 5G slots, not side by side

    def test_slots_and_whole_signals_are_used_once(self):
        self.xc("C1", "L1", (), range(1, 81))
        with self.assertRaisesMessage(ValidationError, "already cross-connected"):
            self.xc("C2", "L1", (), range(41, 121))
        with self.assertRaisesMessage(ValidationError, "already cross-connected"):
            self.xc("C1", "L2", (), range(1, 81))  # C1's whole signal is taken
        self.xc("C2", "L1", (), range(81, 161))

    def test_a_client_split_over_two_lines(self):
        """Reverse multiplexing: each part of the client onto a line, as many slots on each side."""
        self.xc("C1", "L1", range(1, 41), range(1, 41))
        self.xc("C1", "L2", range(41, 81), range(81, 121))
        with self.assertRaisesMessage(ValidationError, "already cross-connected"):
            self.xc("C1", "L2", range(33, 41), range(121, 129))  # a part goes once
        with self.assertRaisesMessage(ValidationError, "already cross-connected"):
            self.xc("C1", "L2")  # the whole of it is already in parts
        with self.assertRaisesMessage(ValidationError, "80 slots of its own"):
            self.xc("C2", "L1", range(81, 89), range(41, 49))
        with self.assertRaisesMessage(ValidationError, "as many"):
            self.xc("C2", "L1", range(1, 41), range(41, 49))
        with self.assertRaisesMessage(ValidationError, "onto a line"):
            self.xc("C2", "C3", range(1, 41), range(1, 41))

    def test_only_ports_of_one_switch(self):
        from dcim.models import Interface

        stray = Interface.objects.create(device=self.swp["device"], name="mgmt", type="1000base-t")
        with self.assertRaisesMessage(ValidationError, "not a port of an ODU block"):
            valid(DigitalCrossConnect(a_interface=self.swp["C1"], z_interface=stray, z_tributary_slots=[1]))

    def test_line_to_line_needs_as_many_slots_each_side(self):
        with self.assertRaisesMessage(ValidationError, "as many"):
            self.xc("L1", "L2", (1, 2), (1,))
        self.xc("L1", "L2", (1, 2), (3, 4))  # an ODU passed between lines: a regenerator


class OpticalLayoutTest(HardwareTypeTestCase):
    def test_one_per_hardware_type_with_well_formed_positions(self):
        positions = {"block:1": [10, 20], "port:dcim.frontport:3": ["left", 40], "connector:0:BP1": ["top", 0]}
        layout = valid(OpticalLayout(module_type=self.card, positions=positions))
        self.assertEqual(str(layout), "Layout of Amplifier card")
        self.assertIn(str(self.card.pk), layout.get_absolute_url())
        with self.assertRaises(ValidationError):
            valid(OpticalLayout(module_type=self.card))
        valid(OpticalLayout(module_type=self.other_card, positions={
            "pin:7": ["top", 0.25], "line:link:3": [[100, 40], [100, 80]], "line:port:7": [],
        }))
        for bad in (
            {"block:1": [10]}, {"wire:1": [1, 2]}, {"block:1": ["a", 2]}, {"block:1": [-5, 2]}, ["x"],
            {"pin:7": ["middle", 0.5]}, {"pin:7": ["left", 2]}, {"line:link:3": [[1, 2], "x"]},
            {"port:dcim.frontport:3": [0, 0]}, {"port:dcim.frontport:3": ["inside", 10]},
            {"connector:0:BP1": ["bottom", -1]}, {"port:dcim.frontport:3": ["left", True]},
        ):
            with self.assertRaises(ValidationError):
                OpticalLayout(module_type=self.card, positions=bad).clean()


class SiteDiagramLayoutTest(TestCase):
    def test_one_per_scope_and_filters_with_well_formed_places(self):
        site = Site.objects.create(name="S", slug="s")
        layout = valid(SiteDiagramLayout(
            name="S as built", site=site,
            positions={"device:1": [10, 20, 90, False], "module:4": [-5, 8.5, 0, True]}, expanded=["device:1"],
        ))
        self.assertEqual(str(layout), "S as built")
        self.assertTrue(layout.get_absolute_url().endswith(f"?view={layout.pk}&site={site.pk}"))
        with self.assertRaises(ValidationError):
            valid(SiteDiagramLayout(name="again", site=site))  # one per site and filters
        with self.assertRaises(ValidationError):
            valid(SiteDiagramLayout(name="S as built", site=Site.objects.create(name="T", slug="t")))  # one name
        # The same scope with other filters is another view; its URL gives them back.
        filtered = valid(SiteDiagramLayout(
            name="S, ROADMs", site=site, filters={"role": ["7", "3"], "hide_empty_bays": ["True"]},
        ))
        self.assertEqual(filtered.filters, {"role": ["3", "7"], "hide_empty_bays": ["True"]})
        self.assertTrue(filtered.get_absolute_url().endswith(
            f"?view={filtered.pk}&site={site.pk}&role=3&role=7&hide_empty_bays=True"
        ))
        with self.assertRaises(ValidationError):
            SiteDiagramLayout(name="x").full_clean()  # no scope
        for bad in ({"colour": ["red"]}, {"role": []}, {"role": "3"}, {"role": [3]}, {"hide_empty_bays": ["False"]}, ["x"]):
            with self.assertRaises(ValidationError, msg=bad):
                SiteDiagramLayout(name="x", site=site, filters=bad).clean()
        for bad in (
            {"rack:1": [0, 0, 0, False]}, {"device:1": [0, 0, 45, False]}, {"device:1": [0, 0, 0, 1]},
            {"device:1": [0, 0, 0]}, {"device:1": ["a", 0, 0, False]}, {"device:1": [0, 0, True, False]}, ["x"],
        ):
            with self.assertRaises(ValidationError, msg=bad):
                SiteDiagramLayout(name="x", site=site, positions=bad).clean()
        with self.assertRaises(ValidationError):
            SiteDiagramLayout(name="x", site=site, expanded=["bay:1"]).clean()

    def test_the_filters_of_a_page(self):
        params = QueryDict("site=1&role=7&role=3&role=&tag=b&hide_empty_bays=False&expand=device:1")
        self.assertEqual(SiteDiagramLayout.filters_of(params), {"role": ["3", "7"], "tag": ["b"]})
        for yes in ("True", "true", "1"):
            self.assertEqual(SiteDiagramLayout.filters_of(QueryDict(f"hide_empty_bays={yes}")), {"hide_empty_bays": ["True"]})


class CrossConnectServicesTest(CrossConnectTestCase):
    """Cross-connects belong to the spectrum services that use them (spectrum claims design §3.4)."""

    def bare(self, source, target, span=CrossConnectTestCase.SLOT):
        return OpticalCrossConnect.objects.create(
            device=self.node, source_pin=source, target_pin=target,
            frequency_start=span[0] if span else None, frequency_end=span[1] if span else None,
        )

    def test_a_cross_connect_without_a_service_is_refused_at_commit(self):
        from .test_installed import at_commit
        from netbox_dwdm.middleware import refusal

        xc = self.bare(self.common, self.out1)
        with self.assertRaises(DatabaseError) as caught:
            at_commit()
        self.assertIn("belongs to no spectrum service", refusal(caught.exception))
        xc.spectrum_services.add(self.owner)
        at_commit()

    def test_it_goes_with_its_last_service(self):
        from .test_installed import at_commit
        from .fixtures import owner_service

        other = owner_service("Other", band=(184_000_000, 185_000_000))
        wss = self.optical(self.common, self.out1)  # the owner's
        oxc = self.optical(self.oxc_in, self.oxc_out, span=None)
        oxc.spectrum_services.add(other)  # an OXC carries both
        self.owner.delete()
        at_commit()
        self.assertFalse(OpticalCrossConnect.objects.filter(pk=wss.pk).exists())
        self.assertEqual(list(OpticalCrossConnect.objects.get(pk=oxc.pk).spectrum_services.all()), [other])

    def test_changing_its_services_keeps_it(self):
        from .test_installed import at_commit
        from .fixtures import owner_service

        other = owner_service("Other", band=(184_000_000, 185_000_000))
        xc = self.optical(self.common, self.out1)
        xc.spectrum_services.set([other])  # the owner's relation goes first, then the other's comes
        at_commit()
        self.assertEqual(list(OpticalCrossConnect.objects.get(pk=xc.pk).spectrum_services.all()), [other])


class SpectrumServiceTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        from .fixtures import line_service, make_line

        cls.line = make_line()
        cls.service = line_service(cls.line, "OSS", (193_000_000, 193_200_000))

    def signal(self, name, centre, **kwargs):
        from netbox_dwdm.models import OpticalTransportSignal

        return OpticalTransportSignal.objects.create(
            name=name, central_frequency=centre, mode=self.line["mode"], spectrum_service=self.service,
            a_interface=self.line["ta_line"], z_interface=self.line["tb_line"], **kwargs,
        )

    def test_a_z_to_a_band_has_both_ends_or_none(self):
        self.service.z_to_a_frequency_start = 193_400_000
        with self.assertRaises(ValidationError):
            self.service.full_clean()
        self.service.z_to_a_frequency_end = 193_600_000
        self.service.full_clean()
        self.assertEqual(self.service.band_z_to_a, (193_400_000, 193_600_000))

    def test_the_database_keeps_carriers_apart_and_in_the_band(self):
        from netbox_dwdm.middleware import refusal

        self.signal("OTS-1", 193_025_000)
        with self.assertRaises(DatabaseError) as caught, transaction.atomic():
            self.signal("OTS-2", 193_050_000)  # 193.025–193.075 overlaps 193.000–193.050
        self.assertIn("overlap those of OTS-1", refusal(caught.exception))
        with self.assertRaises(DatabaseError) as caught, transaction.atomic():
            self.signal("OTS-3", 193_190_000)  # 193.165–193.215 runs past 193.2
        self.assertIn("do not fit", refusal(caught.exception))
        self.signal("OTS-4", 193_075_000)

    def test_a_bidi_signal_sends_each_way_on_its_own_carrier(self):
        from netbox_dwdm.middleware import refusal

        self.service.z_to_a_frequency_start, self.service.z_to_a_frequency_end = 193_400_000, 193_600_000
        self.service.save()
        with self.assertRaises(DatabaseError) as caught, transaction.atomic():
            self.signal("OTS-1", 193_025_000)  # Z→A on the same centre: outside the Z→A band
        self.assertIn("do not fit", refusal(caught.exception))
        signal = self.signal("OTS-2", 193_025_000, z_to_a_central_frequency=193_425_000)
        self.assertEqual(signal.carrier_z_to_a, (193_400_000, 193_450_000))

"""
Spectrum claims (docs/design/spectrum-claims.md §7): the stress cases. Each builds a small piece of
optical hardware, lights services on it, and checks that the database refuses (R) or accepts (A).
"""

import threading
import time

from dcim.models import (
    Cable,
    Device,
    DeviceRole,
    DeviceType,
    FrontPort,
    FrontPortTemplate,
    Manufacturer,
    Module,
    ModuleBay,
    ModuleBayTemplate,
    ModuleType,
    PortMapping,
    RearPort,
    Site,
)
from django.db import DatabaseError, connections, transaction
from django.test import TestCase, TransactionTestCase

from netbox_dwdm.middleware import refusal
from netbox_dwdm.models import (
    DeviceOrModuleOpticalPin,
    DeviceOrModuleTypeOpticalPin,
    InternalOpticalLink,
    OpticalBlock,
    OpticalCrossConnect,
    OpticalSpectrumService,
    SpectrumClaim,
)
from netbox_dwdm.services import state_of

from .fixtures import line_service, make_line
from .test_installed import at_commit

BAND = (193_000_000, 193_100_000)
OTHER = (193_100_000, 193_200_000)


class Lab:
    """Builds hardware types, devices and cables in a few lines."""

    @classmethod
    def lab(cls):
        cls.manufacturer, _ = Manufacturer.objects.get_or_create(name="Lab", slug="lab")
        cls.site, _ = Site.objects.get_or_create(name="Lab", slug="lab")
        cls.role, _ = DeviceRole.objects.get_or_create(name="Lab", slug="lab")
        # Far ends for services: ports where the A→Z light would leave, cabled to nothing.
        ends_type = DeviceType.objects.create(manufacturer=cls.manufacturer, model="Ends", slug="ends")
        cls.ends = cls.device("ends", ends_type)
        for i in range(1, 9):
            FrontPort.objects.create(device=cls.ends, name=f"E{i}", type="lc", positions=1)

    @classmethod
    def end(cls, i):
        return (cls.ends, f"E{i}")

    @classmethod
    def device_type(cls, model, ports, blocks=(), links=()):
        """
        `ports`: names (1 position each). `blocks`: (name, type, [(pin, direction, port or None,
        passband or None)]). `links`: ("BLOCK.PIN", "BLOCK.PIN"). Returns the type and its pins by
        "BLOCK.PIN".
        """
        dtype = DeviceType.objects.create(manufacturer=cls.manufacturer, model=model, slug=model.lower())
        templates = {
            name: FrontPortTemplate.objects.create(device_type=dtype, name=name, type="lc", positions=1)
            for name in ports
        }
        pins = {}
        for name, block_type, block_pins in blocks:
            grid = "free" if block_type == "wss" else ""
            block = OpticalBlock.objects.create(device_type=dtype, name=name, block_type=block_type, grid=grid)
            for pin, direction, port, passband in block_pins:
                pins[f"{name}.{pin}"] = DeviceOrModuleTypeOpticalPin.objects.create(
                    device_type=dtype, optical_block=block, name=pin, direction=direction,
                    front_port_template=templates[port] if port else None, port_position=1 if port else None,
                    passband_start=passband[0] if passband else None, passband_end=passband[1] if passband else None,
                )
        for source, target in links:
            InternalOpticalLink.objects.create(source_pin=pins[source], target_pin=pins[target])
        return dtype, pins

    @classmethod
    def device(cls, name, dtype):
        return Device.objects.create(name=name, device_type=dtype, site=cls.site, role=cls.role)

    @staticmethod
    def port(device, name):
        return FrontPort.objects.get(device=device, name=name)

    @classmethod
    def cable(cls, a, port_a, b, port_b):
        cable = Cable(a_terminations=[cls.port(a, port_a)], b_terminations=[cls.port(b, port_b)])
        cable.save()
        return cable

    @classmethod
    def service(cls, name, band, a, z, z_to_a=None):
        return OpticalSpectrumService.objects.create(
            name=name, frequency_start=band[0], frequency_end=band[1],
            z_to_a_frequency_start=z_to_a[0] if z_to_a else None, z_to_a_frequency_end=z_to_a[1] if z_to_a else None,
            a_front_port=cls.port(*a), z_front_port=cls.port(*z),
        )

    def refused(self, build):
        """The refusal sentence of `build`, run in a savepoint."""
        with self.assertRaises(DatabaseError) as caught, transaction.atomic():
            build()
        return refusal(caught.exception)

    @staticmethod
    def claims(service, device=None, port=None):
        found = SpectrumClaim.objects.filter(spectrum_service=service)
        if port is not None:
            found = found.filter(pin__front_port=port)
        elif device is not None:
            found = found.filter(pin__device=device)
        return found


class SinkTestCase(Lab, TestCase):
    """A receiver to end services on: its RX port takes light into a detector, where it ends."""

    @classmethod
    def setUpTestData(cls):
        cls.lab()
        cls.sink_type, _ = cls.device_type("Sink", ["RX"], [("DET", "amplifier", [("RX", "in", "RX", None)])])
        cls.sinks = [cls.device(f"sink-{i}", cls.sink_type) for i in range(4)]


class PassiveMergesTest(SinkTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # A combiner shelf: IN1, IN2 into one OUT.
        combiner_type, _ = cls.device_type("Combiner shelf", ["IN1", "IN2", "OUT"], [
            ("CMB", "combiner", [("IN1", "in", "IN1", None), ("IN2", "in", "IN2", None), ("OUT", "out", "OUT", None)]),
        ])
        cls.combiner = cls.device("combiner", combiner_type)
        cls.cable(cls.combiner, "OUT", cls.sinks[0], "RX")
        # A 2x2 coupler (MMI): each input's light on both outputs.
        mmi_type, _ = cls.device_type("MMI shelf", ["IN1", "IN2", "OUT1", "OUT2"], [
            ("MMI", "splitter", [("IN1", "in", "IN1", None), ("IN2", "in", "IN2", None),
                                 ("OUT1", "out", "OUT1", None), ("OUT2", "out", "OUT2", None)]),
        ])
        cls.mmi = cls.device("mmi", mmi_type)
        cls.cable(cls.mmi, "OUT1", cls.sinks[1], "RX")
        cls.cable(cls.mmi, "OUT2", cls.sinks[2], "RX")
        # Split then combine again: one light by two ways.
        loop_type, _ = cls.device_type("Split and combine", ["IN", "OUT"], [
            ("SPL", "splitter", [("IN", "in", "IN", None), ("A", "out", None, None), ("B", "out", None, None)]),
            ("CMB", "combiner", [("A", "in", None, None), ("B", "in", None, None), ("OUT", "out", "OUT", None)]),
        ], links=[("SPL.A", "CMB.A"), ("SPL.B", "CMB.B")])
        cls.split_combine = cls.device("split-combine", loop_type)

    def test_two_inputs_of_a_combiner_on_one_frequency_are_refused(self):
        self.service("S1", BAND, (self.combiner, "IN1"), self.end(1))
        sentence = self.refused(lambda: self.service("S2", BAND, (self.combiner, "IN2"), self.end(2)))
        self.assertIn("combiner", sentence)
        self.assertIn("already carries S1; S2 cannot use it", sentence)
        self.service("S3", OTHER, (self.combiner, "IN2"), self.end(3))  # another frequency: fine

    def test_a_coupler_puts_each_input_on_every_output(self):
        s1 = self.service("S1", BAND, (self.mmi, "IN1"), self.end(1))
        self.assertTrue(self.claims(s1, port=self.port(self.sinks[1], "RX")).exists())
        self.assertTrue(self.claims(s1, port=self.port(self.sinks[2], "RX")).exists())
        self.refused(lambda: self.service("S2", BAND, (self.mmi, "IN2"), self.end(2)))

    def test_one_light_by_two_ways_is_refused(self):
        sentence = self.refused(
            lambda: self.service("S1", BAND, (self.split_combine, "IN"), self.end(1))
        )
        self.assertIn("reaches", sentence)
        self.assertIn("twice", sentence)


class LoopTest(SinkTestCase):
    def test_light_coming_back_to_a_pin_it_crossed_is_refused(self):
        amp_type, _ = self.device_type("Amp", ["IN", "OUT"], [("AMP", "amplifier", [("IN", "in", "IN", None), ("OUT", "out", "OUT", None)])])
        amp = self.device("amp", amp_type)
        self.cable(amp, "OUT", amp, "IN")  # its output into its own input
        self.assertIn("twice", self.refused(lambda: self.service("S", BAND, (amp, "IN"), self.end(1))))


class BidiTest(Lab, TestCase):
    """
    Two circulator shelves on one fibre: a duplex client port CL (circulator IN and OUT) and the
    single fibre COM between them.
    """

    @classmethod
    def setUpTestData(cls):
        cls.lab()
        shelf, _ = cls.device_type("Circulator shelf", ["CL", "COM"], [
            ("CIRC", "circulator", [("IN", "in", "CL", None), ("OUT", "out", "CL", None), ("COM", "bidi", "COM", None)]),
        ])
        cls.x = cls.device("x", shelf)
        cls.y = cls.device("y", shelf)
        cls.cable(cls.x, "COM", cls.y, "COM")

    def test_one_band_both_ways_on_one_fibre_is_refused(self):
        sentence = self.refused(lambda: self.service("S", BAND, (self.x, "CL"), (self.y, "CL")))
        self.assertIn("twice", sentence)

    def test_a_band_each_way_is_complete(self):
        service = self.service("S", BAND, (self.x, "CL"), (self.y, "CL"), z_to_a=OTHER)
        state = state_of(service)
        self.assertTrue(state.complete, state.issues)
        com = self.port(self.x, "COM")
        self.assertEqual(sorted(self.claims(service, port=com).values_list("from_a", "heading")),
                         [(False, "in"), (True, "out")])


class SwitchTest(SinkTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        oxc_type, cls.oxc_pins = cls.device_type("OXC shelf", ["IN", "OUT"], [
            ("OXC", "oxc", [("IN", "in", "IN", None), ("OUT", "out", "OUT", None)]),
        ])
        cls.oxc = cls.device("oxc", oxc_type)
        cls.cable(cls.oxc, "OUT", cls.sinks[0], "RX")

    def cross_connect(self, owner):
        xc = OpticalCrossConnect.objects.create(
            device=self.oxc, source_pin=self.oxc_pins["OXC.IN"], target_pin=self.oxc_pins["OXC.OUT"]
        )
        xc.spectrum_services.add(owner)
        return xc

    def test_light_follows_a_cross_connect_set_after_the_service(self):
        service = self.service("S1", BAND, (self.oxc, "IN"), self.end(1))
        self.assertFalse(self.claims(service, port=self.port(self.sinks[0], "RX")).exists())
        self.cross_connect(service)
        self.assertTrue(self.claims(service, port=self.port(self.sinks[0], "RX")).exists())

    def test_a_service_arriving_through_another_ones_cross_connect_is_not_complete(self):
        owner = self.service("S1", BAND, (self.oxc, "IN"), (self.oxc, "OUT"))
        xc = self.cross_connect(owner)
        self.assertNotIn("which belongs to", " ".join(state_of(owner).issues))
        # S2 enters the same OXC pin on another band, and arrives through S1's cross-connect.
        other = self.service("S2", OTHER, (self.oxc, "IN"), (self.oxc, "OUT"))
        self.assertIn("arrives through", " ".join(state_of(other).issues))
        self.assertIn("which belongs to S1", " ".join(state_of(other).issues))
        xc.spectrum_services.add(other)  # an OXC cross-connect is shared
        self.assertNotIn("which belongs to", " ".join(state_of(other).issues))


class ChangesTest(Lab, TestCase):
    """The duplex line of make_line, with a patch panel in its span: things removed and put back."""

    @classmethod
    def setUpTestData(cls):
        cls.lab()
        cls.line = make_line()
        cls.service_ = line_service(cls.line, "OSS", BAND)

    def far_end(self):
        return self.claims(self.service_, port=self.line["drop"]).filter(from_a=True)

    def test_a_cut_span_takes_the_light_away_and_a_new_one_brings_it_back(self):
        self.assertTrue(self.far_end().exists())
        self.assertTrue(state_of(self.service_).complete)
        a, b = self.line["span"].a_terminations[0], self.line["span"].b_terminations[0]
        self.line["span"].delete()
        self.assertFalse(self.far_end().exists())
        self.assertFalse(state_of(self.service_).complete)
        Cable(a_terminations=[FrontPort.objects.get(pk=a.pk)], b_terminations=[FrontPort.objects.get(pk=b.pk)]).save()
        self.assertTrue(self.far_end().exists())
        at_commit()

    def test_a_passband_narrowed_on_the_type_narrows_the_light(self):
        mux_out = DeviceOrModuleTypeOpticalPin.objects.get(device_type=self.line["roadm_a"].device_type,
                                                          optical_block__name="MUX", name="OUT")
        mux_out.passband_start, mux_out.passband_end = OTHER  # the band no longer passes
        mux_out.save()
        at_commit()
        self.assertFalse(self.far_end().exists())
        mux_out.passband_start, mux_out.passband_end = (BAND[0], OTHER[1])
        mux_out.save()
        at_commit()
        self.assertTrue(self.far_end().exists())

    def test_a_band_changed_moves_the_light(self):
        self.service_.frequency_start, self.service_.frequency_end = OTHER
        self.service_.save()
        self.assertEqual(set(self.far_end().values_list("frequency_start", "frequency_end")), {OTHER})


class PatchPanelAndModuleTest(SinkTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # A source shelf whose OUT goes into a patch panel, mapped to its rear, cabled to a sink.
        src_type, _ = cls.device_type("Source", ["IN", "OUT"], [("AMP", "amplifier", [("IN", "in", "IN", None), ("OUT", "out", "OUT", None)])])
        cls.source = cls.device("source", src_type)
        panel_type = DeviceType.objects.create(manufacturer=cls.manufacturer, model="Panel", slug="panel")
        cls.panel = cls.device("panel", panel_type)
        cls.front = FrontPort.objects.create(device=cls.panel, name="F1", type="lc", positions=1)
        cls.rear = RearPort.objects.create(device=cls.panel, name="R1", type="lc", positions=1)
        cls.mapping = PortMapping.objects.create(
            device=cls.panel, front_port=cls.front, front_port_position=1, rear_port=cls.rear, rear_port_position=1
        )
        cls.cable(cls.source, "OUT", cls.panel, "F1")
        Cable(a_terminations=[cls.rear], b_terminations=[cls.port(cls.sinks[0], "RX")]).save()
        # A chassis with a slot; a card with an amplifier from its connector to its front port.
        chassis_type, _ = cls.device_type("Chassis", ["LINE"])
        slot = ModuleBayTemplate.objects.create(device_type=chassis_type, name="Slot 1", position="1")
        DeviceOrModuleTypeOpticalPin.objects.create(
            device_type=chassis_type, name="LINE-IN", direction="in",
            front_port_template=FrontPortTemplate.objects.get(device_type=chassis_type, name="LINE"), port_position=1,
        )
        DeviceOrModuleTypeOpticalPin.objects.create(
            device_type=chassis_type, name="S1-OUT", direction="out", module_bay_template=slot, connector="BP1"
        )
        InternalOpticalLink.objects.create(
            source_pin=DeviceOrModuleTypeOpticalPin.objects.get(device_type=chassis_type, name="LINE-IN"),
            target_pin=DeviceOrModuleTypeOpticalPin.objects.get(device_type=chassis_type, name="S1-OUT"),
        )
        cls.card_type = ModuleType.objects.create(manufacturer=cls.manufacturer, model="Amp card")
        out = FrontPortTemplate.objects.create(module_type=cls.card_type, name="{module}/OUT", type="lc", positions=1)
        amp = OpticalBlock.objects.create(module_type=cls.card_type, name="AMP", block_type="amplifier")
        DeviceOrModuleTypeOpticalPin.objects.create(module_type=cls.card_type, optical_block=amp, name="IN", direction="in", connector="BP1")
        DeviceOrModuleTypeOpticalPin.objects.create(module_type=cls.card_type, optical_block=amp, name="OUT", direction="out",
                                                    front_port_template=out, port_position=1)
        cls.chassis = cls.device("chassis", chassis_type)

    def test_through_a_patch_panel_and_back_without_its_mapping(self):
        service = self.service("S", BAND, (self.source, "IN"), self.end(1))
        sink_rx = self.port(self.sinks[0], "RX")
        self.assertTrue(self.claims(service, port=sink_rx).exists())
        self.assertTrue(SpectrumClaim.objects.filter(spectrum_service=service, via_port_mapping=self.mapping).exists())
        self.mapping.delete()
        self.assertFalse(self.claims(service, port=sink_rx).exists())

    def test_light_enters_a_card_installed_later_and_leaves_with_it(self):
        service = self.service("S", BAND, (self.chassis, "LINE"), self.end(1))
        bay = ModuleBay.objects.get(device=self.chassis, name="Slot 1")
        card = Module.objects.create(device=self.chassis, module_bay=bay, module_type=self.card_type)
        at_commit()  # the card's light is laid at commit, once it has all its pins
        self.assertTrue(SpectrumClaim.objects.filter(spectrum_service=service, pin__module=card).exists())
        card_id = card.pk
        card.delete()
        self.assertFalse(SpectrumClaim.objects.filter(spectrum_service=service, pin__module_id=card_id).exists())


class TwoWritersTest(Lab, TransactionTestCase):
    """
    One connection cables the line's span while another creates a service whose light needs it: the
    service's light must cross the new cable, whichever commits first.
    """

    def test_no_claim_is_missed(self):
        # Devices are created inside a transaction, as NetBox's pages, API and scripts do: the check at
        # commit wants a unit's components with it.
        with transaction.atomic():
            self.lab()
            line = make_line()
        a, b = line["span"].a_terminations[0], line["span"].b_terminations[0]
        a, b = FrontPort.objects.get(pk=a.pk), FrontPort.objects.get(pk=b.pk)
        with transaction.atomic():
            line["span"].delete()

        cabled, started = threading.Event(), threading.Event()
        errors = []

        def cable_the_span():
            try:
                with transaction.atomic():
                    Cable(a_terminations=[a], b_terminations=[b]).save()  # locks the span's fibres
                    cabled.set()
                    started.wait(5)
                    time.sleep(1)  # the other writer is waiting on the lock
            except Exception as error:  # noqa: BLE001
                errors.append(error)
            finally:
                connections.close_all()

        def create_the_service():
            try:
                cabled.wait(5)
                started.set()
                with transaction.atomic():
                    line_service(line, "OSS", BAND)
            except Exception as error:  # noqa: BLE001
                errors.append(error)
            finally:
                connections.close_all()

        threads = [threading.Thread(target=cable_the_span), threading.Thread(target=create_the_service)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        self.assertEqual(errors, [])
        service = OpticalSpectrumService.objects.get(name="OSS")
        self.assertTrue(
            SpectrumClaim.objects.filter(spectrum_service=service, pin__front_port=line["drop"], from_a=True).exists()
        )
        self.assertTrue(state_of(service).complete)


class SpectrumPagesTest(Lab, TestCase):
    """What a port, an installed pin and the API say about the light on them and the free spectrum."""

    @classmethod
    def setUpTestData(cls):
        cls.lab()
        cls.line = make_line()
        cls.service_ = line_service(cls.line, "OSS", BAND)

    def setUp(self):
        from utilities.testing import create_test_user

        self.user = create_test_user("viewer")
        self.user.is_superuser = True
        self.user.save()
        self.client.force_login(self.user)

    def test_a_port_page_shows_what_its_fibres_carry(self):
        response = self.client.get(self.line["drop"].get_absolute_url())
        self.assertContains(response, "Spectrum")
        self.assertContains(response, "OSS")

    def test_free_spectrum_is_the_rest(self):
        from netbox_dwdm.spectrum import free

        row = DeviceOrModuleOpticalPin.objects.get(front_port=self.line["drop"], direction="out")
        bands = [band.as_dict() for band in free(row.pk)]
        self.assertEqual(bands, [{"start": None, "end": BAND[0]}, {"start": BAND[1], "end": None}])
        response = self.client.get(row.get_absolute_url())
        self.assertContains(response, "Light on it")
        api = self.client.get(f"/api/plugins/dwdm/device-or-module-optical-pins/{row.pk}/", HTTP_ACCEPT="application/json")
        self.assertEqual(api.json()["free_spectrum"], bands)


class WssSlotTest(SinkTestCase):
    """
    A WSS slot belongs to its services, guard band included (docs/design/path-computation.md,
    decision 10); light that spills through an OXC breaks nobody (decision 12).
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        wss_type, _ = cls.device_type("WSS shelf", ["IN", "OUT"], [
            ("W", "wss", [("IN", "in", "IN", None), ("OUT", "out", "OUT", None)]),
        ])
        OpticalBlock.objects.filter(device_type=wss_type).update(grid="itu-flex")
        cls.wss = cls.device("wss", wss_type)
        cls.cable(cls.wss, "OUT", cls.sinks[0], "RX")

    def slot(self, *services, slot=(193_075_000, 193_175_000)):
        xc = OpticalCrossConnect.objects.create(
            device=self.wss, source_pin=DeviceOrModuleTypeOpticalPin.objects.get(device_type=self.wss.device_type, name="IN"),
            target_pin=DeviceOrModuleTypeOpticalPin.objects.get(device_type=self.wss.device_type, name="OUT"),
            frequency_start=slot[0], frequency_end=slot[1],
        )
        xc.spectrum_services.add(*services)
        return xc

    def test_a_new_slot_never_takes_in_another_services_light(self):
        x = self.service("X", BAND, (self.wss, "IN"), self.end(1))
        y = self.service("Y", OTHER, (self.wss, "IN"), self.end(2))
        # Y's slot (193.075–193.175 THz) would let X's band (193.0–193.1) through, in part.
        sentence = self.refused(lambda: (self.slot(y), at_commit()))
        self.assertIn("of X would go through the WSS slot", sentence)
        self.assertIn("guard band included", sentence)
        self.slot(x, y)  # a slot given to both of them, said so
        at_commit()

    def test_light_reaching_a_slot_of_other_services_is_refused(self):
        x = self.service("X", (193_090_000, 193_110_000), (self.wss, "IN"), self.end(1))
        self.slot(x, slot=(193_087_500, 193_112_500))
        at_commit()
        # Y's band is in X's guard band: the light would go through X's slot.
        sentence = self.refused(lambda: self.service("Y", (193_110_000, 193_112_500), (self.wss, "IN"), self.end(2)))
        self.assertIn("would go through the WSS slot", sentence)
        self.assertIn("of X: a slot belongs to its services", sentence)


class SpillThroughAnMcsDropTest(Lab, TestCase):
    """
    Two services dropped at one multicast-switch CDC: each one's light reaches the other's drop
    port through the other's OXC cross-connect. Both are complete: spill is claims, nothing more.
    """

    def test_both_complete(self):
        from .kits import Kit

        kit = Kit("mcs")
        t = kit.roadm(1, 2, kind="mcs")
        p, q = kit.device("p", t, kit.site("p")), kit.device("q", t, kit.site("q"))
        kit.cable(p, "L1", q, "L1")
        services = []
        for j, band in ((1, BAND), (2, OTHER)):
            s = self.service(f"S{j}", band, (p, f"AD{j}"), (q, f"AD{j}"))
            for here, there in ((p, q), (q, p)):
                kit.cross_connect(here, f"ADD{j}", "IN", "O1", s)
                kit.cross_connect(here, "MUX1", "A1", "OUT", s, slot=band)
                kit.cross_connect(there, f"DRP{j}", "I1", "OUT", s)
            services.append(s)
        at_commit()
        for s, other in ((services[0], "AD2"), (services[1], "AD1")):
            state = state_of(s)
            self.assertTrue(state.complete, state.issues)
            # its light reaches the other's client port at q, through the other's OXC cross-connect
            self.assertTrue(self.claims(s, port=self.port(q, other)).filter(from_a=True).exists())

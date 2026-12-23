"""Routing digital services (docs/design/path-computation.md §8)."""

from dcim.models import Cable, DeviceType, FrontPort, FrontPortTemplate, Interface, InterfaceTemplate, RearPort
from django.test import TestCase

from netbox_dwdm.models import (
    DeviceOrModuleTypeOpticalPin, DigitalCrossConnect, OduBlock, OpticalBlock, OpticalDigitalService,
    OpticalTransportSignal, TransceiverMode,
)
from netbox_dwdm.routing_digital import candidates, write
from netbox_dwdm.services import state_of

from .fixtures import make_line, transceiver
from .kits import Kit
from .test_installed import at_commit


class TransponderTest(TestCase):
    """Two transponders on a line of passive ROADMs (fixtures.make_line)."""

    @classmethod
    def setUpTestData(cls):
        cls.line = make_line()

    def test_a_new_transport_signal_and_spectrum_service(self):
        line = self.line
        [plan, *_] = candidates(line["ta_c1"], line["tb_c1"], "100ge")
        self.assertIsNone(plan.transport_signal)
        service = write(plan, "ODS-1", "100ge", line["ta_c1"], line["tb_c1"])
        at_commit()
        self.assertTrue(state_of(service).complete, state_of(service).issues)
        [ts] = service.transport_signals.all()
        self.assertTrue(state_of(ts).complete, state_of(ts).issues)
        self.assertTrue(state_of(ts.spectrum_service).complete)
        # The line is taken: a second client on the same transponder line has no route.
        self.assertEqual(candidates(line["ta_c1"], line["tb_c1"], "100ge"), [])

    def test_an_existing_transport_signal_with_no_client_is_used(self):
        line = self.line
        [plan, *_] = candidates(line["ta_c1"], line["tb_c1"], "100ge")
        first = write(plan, "ODS-1", "100ge", line["ta_c1"], line["tb_c1"])
        ts = first.transport_signals.get()
        first.delete()
        [plan] = candidates(line["ta_c1"], line["tb_c1"], "100ge")
        self.assertEqual(plan.transport_signal, ts.pk)
        self.assertTrue(state_of(write(plan, "ODS-2", "100ge", line["ta_c1"], line["tb_c1"])).complete)


class MuxponderTest(TestCase):
    """
    Muxponders with an ODU switch between four 100GE clients and an OTUC2 line, on route-and-select
    ROADMs: digital cross-connects on the lowest free tributary slots, the line shared.
    """

    @classmethod
    def setUpTestData(cls):
        kit = Kit("mxp")
        mxp = DeviceType.objects.create(manufacturer=kit.mf, model="MXP", slug="mxp")
        line_if = InterfaceTemplate.objects.create(device_type=mxp, name="line", type="other")
        transceiver(line_if, ("200G", "otuc2", 75_000), tuning=(191_000_000, 196_500_000))
        switch = OduBlock.objects.create(device_type=mxp, name="SW", kind="switch")
        ports = [line_if]
        for i in range(1, 5):
            client_if = InterfaceTemplate.objects.create(device_type=mxp, name=f"c{i}", type="100gbase-x-qsfp28")
            transceiver(client_if, ("100GE", "100ge", None))
            ports.append(client_if)
        switch.interface_templates.set(ports)
        roadm = kit.roadm(1, 2)
        cls.x, cls.y = kit.device("mx", mxp, kit.site("x")), kit.device("my", mxp, kit.site("y"))
        rx, ry = kit.device("rx", roadm, kit.site("x")), kit.device("ry", roadm, kit.site("y"))
        kit.cable(rx, "L1", ry, "L1")
        for device, roadm_device in ((cls.x, rx), (cls.y, ry)):
            Cable(a_terminations=[Interface.objects.get(device=device, name="line")],
                  b_terminations=[FrontPort.objects.get(device=roadm_device, name="AD1")]).save()

    def client_of(self, device, n):
        return Interface.objects.get(device=device, name=f"c{n}")

    def test_clients_share_the_line(self):
        a, z = self.client_of(self.x, 1), self.client_of(self.y, 1)
        [plan, *_] = candidates(a, z, "100ge")
        self.assertIsNone(plan.transport_signal)
        self.assertEqual([x.z_slots for x in plan.digital], [tuple(range(1, 81))] * 2)  # ODU4 in ODUC2: 80 of 1.25G
        first = write(plan, "ODS-1", "100ge", a, z)
        at_commit()
        self.assertTrue(state_of(first).complete, state_of(first).issues)
        # The second client: the same transport signal, the next 80 slots.
        a, z = self.client_of(self.x, 2), self.client_of(self.y, 2)
        [plan] = candidates(a, z, "100ge")
        self.assertEqual(plan.transport_signal, first.transport_signals.get().pk)
        self.assertEqual(plan.digital[0].z_slots, tuple(range(81, 161)))
        second = write(plan, "ODS-2", "100ge", a, z)
        at_commit()
        self.assertTrue(state_of(second).complete, state_of(second).issues)
        # The line is full: its 160 slots used, and its transceiver sends one carrier.
        self.assertEqual(candidates(self.client_of(self.x, 3), self.client_of(self.y, 3), "100ge"), [])
        self.assertEqual(OpticalTransportSignal.objects.count(), 1)
        self.assertEqual(OpticalDigitalService.objects.count(), 2)


class RouterTest(TestCase):
    """Coherent pluggables in routers (client and line at once) and a transponder, on ROADMs with three add/drops."""

    @classmethod
    def setUpTestData(cls):
        kit = Kit("ip")
        router = DeviceType.objects.create(manufacturer=kit.mf, model="IP router", slug="ip-router")
        zr = InterfaceTemplate.objects.create(device_type=router, name="et-0/0/0", type="other")
        modes = ("400G", "400ge", 75_000), ("100G", "100ge", 50_000), ("OTUC4", "otuc4", 75_000)
        transceiver(zr, *modes, tuning=(191_000_000, 196_500_000))
        txp = DeviceType.objects.create(manufacturer=kit.mf, model="IP TXP", slug="ip-txp")
        line_if = InterfaceTemplate.objects.create(device_type=txp, name="line", type="other")
        client_if = InterfaceTemplate.objects.create(device_type=txp, name="c1", type="other")
        transceiver(line_if, *modes, tuning=(191_000_000, 196_500_000))
        transceiver(client_if, ("400GE", "400ge", None))
        OduBlock.objects.create(device_type=txp, name="SW", kind="switch").interface_templates.set([line_if, client_if])
        roadm = kit.roadm(1, 2)
        rx, ry = kit.device("rx", roadm, kit.site("x")), kit.device("ry", roadm, kit.site("y"))
        kit.cable(rx, "L1", ry, "L1")
        cls.x, cls.y = kit.device("router-x", router, kit.site("x")), kit.device("router-y", router, kit.site("y"))
        txp_y = kit.device("txp-y", txp, kit.site("y"))
        for device, name, roadm_device, port in (
            (cls.x, "et-0/0/0", rx, "AD1"), (cls.y, "et-0/0/0", ry, "AD1"), (txp_y, "line", ry, "AD2"),
        ):
            Cable(a_terminations=[Interface.objects.get(device=device, name=name)],
                  b_terminations=[FrontPort.objects.get(device=roadm_device, name=port)]).save()
        cls.a, cls.z = (Interface.objects.get(device=d, name="et-0/0/0") for d in (cls.x, cls.y))
        cls.txp_client = Interface.objects.get(device=txp_y, name="c1")

    def test_between_routers(self):
        for signal, mode in (("400ge", "400G"), ("100ge", "100G")):  # on the mode that carries it whole
            with self.subTest(signal=signal):
                plans = candidates(self.a, self.z, signal)
                self.assertTrue(plans)
                service = write(plans[0], f"ODS {signal}", signal, self.a, self.z)
                at_commit()
                self.assertTrue(state_of(service).complete, state_of(service).issues)
                ts = service.transport_signals.get()
                self.assertEqual(ts.mode.name, mode)
                self.assertEqual({ts.a_interface, ts.z_interface}, {self.a, self.z})
                # The port carries one client: taken. Free again, its transport signal is used first.
                self.assertEqual(candidates(self.a, self.z, signal), [])
                service.delete()
                self.assertEqual([p.transport_signal for p in candidates(self.a, self.z, signal)], [ts.pk])
                other = "100ge" if signal == "400ge" else "400ge"
                self.assertEqual(candidates(self.a, self.z, other), [])  # it runs at another signal
                spectrum = ts.spectrum_service
                ts.delete()
                spectrum.delete()

    def test_to_a_transponder_either_way_round(self):
        for a, z in ((self.a, self.txp_client), (self.txp_client, self.a)):
            with self.subTest(a=a):
                plans = candidates(a, z, "400ge")
                self.assertTrue(plans)
                self.assertEqual({p.mode for p in plans if p.mode}, {
                    TransceiverMode.objects.get(
                        name="400G", transceiver__interface_template__name="et-0/0/0" if a == self.a else "line").pk})
                service = write(plans[0], "ODS mixed", "400ge", a, z)
                at_commit()
                self.assertTrue(state_of(service).complete, state_of(service).issues)
                [xc] = plans[0].digital  # on the transponder's switch only
                self.assertEqual((xc.a_interface_id, xc.a_slots, xc.z_slots), (self.txp_client.pk, (), ()))
                ts = service.transport_signals.get()
                spectrum = ts.spectrum_service
                service.delete()
                ts.delete()
                spectrum.delete()
                DigitalCrossConnect.objects.all().delete()


class MultiPositionPortTest(TestCase):
    """
    Transponders on the second position of a two-position add/drop port, through a patch panel:
    the spectrum service enters where the line's light does, not at position 1.
    """

    @classmethod
    def setUpTestData(cls):
        kit = Kit("mpo")
        txp = DeviceType.objects.create(manufacturer=kit.mf, model="TXP", slug="mpo-txp")
        client_if = InterfaceTemplate.objects.create(device_type=txp, name="c1", type="100gbase-x-qsfp28")
        line_if = InterfaceTemplate.objects.create(device_type=txp, name="line", type="other")
        transceiver(client_if, ("100GE", "100ge", None))
        transceiver(line_if, ("100G", "otuc1", 50_000), tuning=(191_000_000, 196_500_000))
        OduBlock.objects.create(device_type=txp, name="MUX", kind="mux", line_interface_template=line_if,
                                client_signal="100ge").interface_templates.set([client_if])

        degree = DeviceType.objects.create(manufacturer=kit.mf, model="MPO degree", slug="mpo-degree")
        ad = FrontPortTemplate.objects.create(device_type=degree, name="AD", type="mpo", positions=2)
        out = FrontPortTemplate.objects.create(device_type=degree, name="LINE", type="lc", positions=1)
        for name, kind, inside, outside in (("MUX", "mux", "in", "out"), ("DEMUX", "demux", "out", "in")):
            block = OpticalBlock.objects.create(device_type=degree, name=name, block_type=kind)
            for position in (1, 2):
                DeviceOrModuleTypeOpticalPin.objects.create(
                    device_type=degree, optical_block=block, name=f"C{position}", direction=inside,
                    front_port_template=ad, port_position=position,
                )
            DeviceOrModuleTypeOpticalPin.objects.create(
                device_type=degree, optical_block=block, name="COM", direction=outside,
                front_port_template=out, port_position=1,
            )

        cls.clients, degrees = [], []
        for end in ("a", "z"):
            site = kit.site(end)
            transponder, panel = kit.device(f"t{end}", txp, site), kit.odf(site, f"p{end}", 2)
            degrees.append(kit.device(f"d{end}", degree, site))
            Cable(a_terminations=[Interface.objects.get(device=transponder, name="line")],
                  b_terminations=[FrontPort.objects.get(device=panel, name="F2")]).save()
            Cable(a_terminations=[RearPort.objects.get(device=panel, name="R")],
                  b_terminations=[FrontPort.objects.get(device=degrees[-1], name="AD")]).save()
            cls.clients.append(Interface.objects.get(device=transponder, name="c1"))
        kit.cable(degrees[0], "LINE", degrees[1], "LINE")

    def test_the_position_the_line_is_on(self):
        [plan, *_] = candidates(*self.clients, "100ge")
        self.assertEqual((plan.spectrum["a_position"], plan.spectrum["z_position"]), (2, 2))
        service = write(plan, "ODS-1", "100ge", *self.clients)
        at_commit()
        self.assertTrue(state_of(service).complete, state_of(service).issues)
        spectrum = service.transport_signals.get().spectrum_service
        self.assertEqual((spectrum.a_position, spectrum.z_position), (2, 2))
        self.assertTrue(state_of(spectrum).complete, state_of(spectrum).issues)


class DigitalRouteApiAndViewsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.line = make_line()

    def setUp(self):
        from utilities.testing import create_test_user

        user = create_test_user("router")
        user.is_superuser = True
        user.save()
        self.client.force_login(user)

    def test_rest_api(self):
        import json

        line = self.line
        base = "/api/plugins/dwdm/optical-digital-services/"
        asked = {"a_interface": line["ta_c1"].pk, "z_interface": line["tb_c1"].pk}  # the signal: 100GE, both ends
        response = self.client.post(f"{base}routes/", json.dumps(asked), content_type="application/json",
                                    HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        [plan, *_] = response.json()
        self.assertIn("new_transport_signal", plan)
        response = self.client.post(f"{base}routes/create/", json.dumps({**asked, "name": "API-ODS", "plan": plan["plan"]}),
                                    content_type="application/json", HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        at_commit()
        self.assertTrue(state_of(OpticalDigitalService.objects.get(name="API-ODS")).complete)

    def test_route_finder_page(self):
        from django.urls import reverse

        line = self.line
        url = reverse("plugins:netbox_dwdm:opticaldigitalservice_route")
        self.assertContains(self.client.get(url), "Find routes")
        form = {"name": "UI-ODS", "signal": "100ge", "a_device": line["ta"].pk, "a_interface": line["ta_c1"].pk,
                "z_device": line["tb"].pk, "z_interface": line["tb_c1"].pk}
        response = self.client.post(url, {**form, "find": ""})
        plans = response.context["plans"]
        self.assertTrue(plans)
        response = self.client.post(url, {**form, "choose": plans[0]["choice"]})
        service = OpticalDigitalService.objects.get(name="UI-ODS")
        self.assertRedirects(response, service.get_absolute_url(), fetch_redirect_response=False)
        at_commit()
        self.assertTrue(state_of(service).complete)

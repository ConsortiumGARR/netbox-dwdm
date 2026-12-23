from decimal import Decimal

import yaml
from dcim.models import Device, InterfaceTemplate, RearPortTemplate, VirtualChassis
from django.urls import reverse
from utilities.testing import TestCase, ViewTestCases

from netbox_dwdm import forms
from netbox_dwdm.models import (
    DigitalCrossConnect,
    InternalOpticalLink,
    OpticalBlock,
    OpticalCrossConnect,
    OpticalDigitalService,
    OpticalLayout,
    DeviceOrModuleOpticalPin,
    DeviceOrModuleTypeOpticalPin,
    OpticalSpectrumService,
    OduBlock,
    OpticalTransportSignal,
    Transceiver,
    TransceiverMode,
)

from netbox_dwdm.units import mhz_to_thz

from .fixtures import (
    flex_slot, line_service, make_hardware_types, make_line, make_roadm, make_switchponder, owner_service, transceiver,
)


class PluginViews:
    """Points NetBox's view tests at the plugin's URLs."""

    def _get_base_url(self):
        return f"plugins:netbox_dwdm:{self.model._meta.model_name}_{{}}"

    def test_export_objects(self):
        """All data exports as YAML in the shape of the import form, so it can be imported again."""
        self.add_permissions(f"netbox_dwdm.view_{self.model._meta.model_name}")
        response = self.client.get(f"{self._get_url('list')}?export")
        self.assertHttpStatus(response, 200)
        self.assertEqual(response.get("Content-Type"), "text/yaml")
        documents = list(yaml.safe_load_all(response.content))
        self.assertEqual(len(documents), self.model.objects.count())
        import_fields = set(getattr(forms, f"{self.model.__name__}ImportForm")().fields)
        for document in documents:
            self.assertEqual(document["module_type"], "Amplifier card")
            self.assertLessEqual(set(document), import_fields)

        response = self.client.get(f"{self._get_url('list')}?export=table")
        self.assertHttpStatus(response, 200)
        self.assertEqual(response.get("Content-Type"), "text/csv; charset=utf-8")


class OpticalBlockViewTest(PluginViews, ViewTestCases.PrimaryObjectViewTestCase):
    model = OpticalBlock

    @classmethod
    def setUpTestData(cls):
        _, _, card, _, _ = make_hardware_types()
        OpticalBlock.objects.bulk_create([
            OpticalBlock(module_type=card, name="AMP1", block_type="amplifier"),
            OpticalBlock(module_type=card, name="AMP2", block_type="amplifier"),
            OpticalBlock(module_type=card, name="WSS1", block_type="wss", grid="itu-flex"),
        ])
        blocks = list(OpticalBlock.objects.order_by("pk"))

        cls.form_data = {"module_type": card.pk, "name": "VOA1", "block_type": "voa", "grid": "", "tags": []}
        cls.csv_data = (
            "module_type,name,block_type,grid",
            f"{card.model},VOA2,voa,",
            f"{card.model},WSS2,wss,free",
            f"{card.model},SPL1,splitter,",
        )
        cls.csv_update_data = (
            "id,description",
            *(f"{block.pk},updated" for block in blocks),
        )
        cls.bulk_edit_data = {"description": "bulk edited"}


class DeviceOrModuleTypeOpticalPinViewTest(PluginViews, ViewTestCases.PrimaryObjectViewTestCase):
    model = DeviceOrModuleTypeOpticalPin

    @classmethod
    def setUpTestData(cls):
        _, _, card, line_in, _ = make_hardware_types()
        tap = OpticalBlock.objects.create(module_type=card, name="TAP", block_type="splitter")
        client = InterfaceTemplate.objects.create(module_type=card, name="c1", type="100gbase-x-qsfp28")
        DeviceOrModuleTypeOpticalPin.objects.bulk_create([
            DeviceOrModuleTypeOpticalPin(module_type=card, optical_block=tap, name="IN", direction="in"),
            DeviceOrModuleTypeOpticalPin(module_type=card, optical_block=tap, name="OUT", direction="out"),
            DeviceOrModuleTypeOpticalPin(module_type=card, optical_block=tap, name="MON", direction="out"),
        ])
        pins = list(DeviceOrModuleTypeOpticalPin.objects.order_by("pk"))

        cls.form_data = {
            "module_type": card.pk,
            "optical_block": tap.pk,
            "name": "MON2",
            "direction": "out",
            "insertion_loss_db": Decimal("20.00"),
            "tags": [],
        }
        cls.csv_data = (
            "module_type,optical_block,name,direction,front_port_template,port_position,connector,"
            "interface_template",
            f"{card.model},TAP,LINE-IN,in,{line_in.name},1,,",  # on the faceplate
            f"{card.model},TAP,MON3,out,,,,",  # inside the card
            f"{card.model},,BP-OUT,out,,,BP1,",  # on the backplane connector, no block
            f"{card.model},,C1-RX,in,,,,{client.name}",  # on an interface: towards its transceiver
        )
        cls.csv_update_data = (
            "id,description",
            *(f"{pin.pk},updated" for pin in pins),
        )
        cls.bulk_edit_data = {"description": "bulk edited"}


class InternalOpticalLinkViewTest(PluginViews, ViewTestCases.PrimaryObjectViewTestCase):
    model = InternalOpticalLink

    @classmethod
    def setUpTestData(cls):
        _, _, card, _, _ = make_hardware_types()
        # A chain of eight VOAs, each with an IN and an OUT pin.
        voas = [OpticalBlock.objects.create(module_type=card, name=f"VOA{i}", block_type="voa") for i in range(1, 9)]
        pins = {}
        for voa in voas:
            pins[voa.name, "IN"] = DeviceOrModuleTypeOpticalPin.objects.create(module_type=card, optical_block=voa, name="IN", direction="in")
            pins[voa.name, "OUT"] = DeviceOrModuleTypeOpticalPin.objects.create(module_type=card, optical_block=voa, name="OUT", direction="out")

        def chain(i):
            return pins[f"VOA{i}", "OUT"], pins[f"VOA{i + 1}", "IN"]

        InternalOpticalLink.objects.bulk_create([
            InternalOpticalLink(source_pin=source, target_pin=target) for source, target in map(chain, (1, 2, 3))
        ])
        links = list(InternalOpticalLink.objects.order_by("pk"))

        source, target = chain(4)
        cls.form_data = {"source_pin": source.pk, "target_pin": target.pk, "tags": []}
        cls.csv_data = (
            "module_type,source_block,source_pin,target_block,target_pin",
            *(f"{card.model},VOA{i},OUT,VOA{i + 1},IN" for i in (5, 6, 7)),
        )
        cls.csv_update_data = (
            "id,description",
            *(f"{link.pk},updated" for link in links),
        )
        cls.bulk_edit_data = {"description": "bulk edited"}


class TransceiverViewTest(PluginViews, ViewTestCases.PrimaryObjectViewTestCase):
    model = Transceiver
    # The form takes THz, the row keeps MHz; the hardware type only narrows the interface picker.
    validation_excluded_fields = ["tuning_range_start", "tuning_range_end", "module_type"]

    @classmethod
    def setUpTestData(cls):
        _, _, card, _, _ = make_hardware_types()
        ports = [InterfaceTemplate.objects.create(module_type=card, name=f"p{n}", type="other") for n in range(7)]
        for port in ports[:3]:
            transceiver(port, ("100GE", "100ge", None))
        cls.form_data = {
            "module_type": card.pk, "interface_template": ports[3].pk, "grid": "itu-flex",
            "tuning_range_start": "191.3", "tuning_range_end": "196.1", "tags": [],
        }
        cls.csv_data = (
            "module_type,interface_template,grid,tuning_range_start,tuning_range_end",
            f"{card.model},p4,itu-flex,191.3,196.1",
            f"{card.model},p5,,,",
            f"{card.model},p6,free,,",
        )
        cls.csv_update_data = (
            "id,description",
            *(f"{t.pk},updated" for t in Transceiver.objects.all()),
        )
        cls.bulk_edit_data = {"description": "bulk edited"}


class TransceiverModeViewTest(PluginViews, ViewTestCases.PrimaryObjectViewTestCase):
    model = TransceiverMode

    @classmethod
    def setUpTestData(cls):
        _, _, card, _, _ = make_hardware_types()
        port = InterfaceTemplate.objects.create(module_type=card, name="{module}", type="other")
        trx = transceiver(port, ("100G-QPSK", "otu4", 37_500), ("200G-16QAM", "otuc2", 37_500),
                          ("400G-16QAM", "otuc4", 75_000), tuning=(191_300_000, 196_100_000))
        modes = list(TransceiverMode.objects.order_by("pk"))

        cls.form_data = {
            "transceiver": trx.pk, "name": "300G-8QAM", "signal": "otuc3", "carrier_width": 62_500, "tags": [],
        }
        cls.csv_data = (
            "module_type,interface_template,name,signal,carrier_width",
            f"{card.model},{{module}},500G,otuc5,87500",
            f"{card.model},{{module}},600G,otuc6,100000",
            f"{card.model},{{module}},800G,otuc8,112500",
        )
        cls.csv_update_data = (
            "id,description",
            *(f"{mode.pk},updated" for mode in modes),
        )
        cls.bulk_edit_data = {"description": "bulk edited"}


class OduBlockViewTest(PluginViews, ViewTestCases.PrimaryObjectViewTestCase):
    model = OduBlock

    @classmethod
    def setUpTestData(cls):
        from dcim.models import ModuleBayTemplate

        _, _, card, _, _ = make_hardware_types()
        bays = [ModuleBayTemplate.objects.create(module_type=card, name=f"B{n}") for n in range(16)]
        for n in range(3):
            switch = OduBlock.objects.create(module_type=card, name=f"SW{n}", kind="switch")
            switch.module_bay_templates.set(bays[2 * n:2 * n + 2])
        cls.form_data = {
            "module_type": card.pk, "name": "MUX", "kind": "mux", "line_module_bay_template": bays[6].pk,
            "client_signal": "100ge", "module_bay_templates": [bays[7].pk, bays[8].pk], "interface_templates": [],
            "tags": [],
        }
        cls.csv_data = (
            "module_type,name,kind,line_module_bay_template,client_signal,module_bay_templates",
            f'{card.model},MUX1,mux,B9,100ge,"B10,B11"',
            f"{card.model},MUX2,mux,B12,10ge,B13",
            f'{card.model},SW9,switch,,,"B14,B15"',
        )
        cls.csv_update_data = (
            "id,description",
            *(f"{b.pk},updated" for b in OduBlock.objects.all()),
        )
        cls.bulk_edit_data = {"description": "bulk edited"}

    def test_a_mux_takes_its_client_signal_from_its_interfaces(self):
        from netbox_dwdm.forms import OduBlockForm, OduBlockImportForm

        card = OduBlock.objects.first().module_type
        client = card.interfacetemplates.create(name="E1", type="100gbase-lr4")
        bays = {b.name: b for b in card.modulebaytemplates.all()}
        data = {"module_type": card.pk, "name": "M1", "kind": "mux", "line_module_bay_template": bays["B6"].pk}
        self.assertFalse(OduBlockForm({**data, "module_bay_templates": [bays["B7"].pk]}).is_valid())
        form = OduBlockForm({**data, "interface_templates": [client.pk]})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().client_signal, "100ge")
        OduBlock.objects.get(name="M1").delete()
        form = OduBlockImportForm({"module_type": card.model, "name": "M2", "kind": "mux",
                                   "line_module_bay_template": "B6", "interface_templates": "E1"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().client_signal, "100ge")

    def test_the_mux_page_shows_the_slots_g709_gives(self):
        self.add_permissions("netbox_dwdm.view_odublock")
        card = OduBlock.objects.first().module_type
        line = card.interfacetemplates.create(name="L", type="other")
        transceiver(line, ("200G", "otuc2", 75_000), tuning=(191_300_000, 196_100_000))
        mux = OduBlock.objects.create(module_type=card, name="M", kind="mux", line_interface_template=line,
                                      client_signal="100ge")
        mux.module_bay_templates.set(card.modulebaytemplates.filter(name__in=["B7", "B8"]))
        response = self.client.get(mux.get_absolute_url())
        self.assertContains(response, "Slots at OTUC2 (200G)")
        self.assertContains(response, "81-160 (100G)")


class OpticalTabTest(TestCase):
    """The Optical Internals tab shows a hardware type's whole description on its own page."""

    user_permissions = (
        "dcim.view_devicetype",
        "dcim.view_moduletype",
        "dcim.view_frontporttemplate",
        "dcim.view_rearporttemplate",
        "dcim.view_interfacetemplate",
        "netbox_dwdm.view_opticalblock",
        "netbox_dwdm.view_deviceormoduletypeopticalpin",
        "netbox_dwdm.view_internalopticallink",
        "netbox_dwdm.view_transceivermode",
        "netbox_dwdm.view_transceiver",
        "netbox_dwdm.view_odublock",
    )

    @classmethod
    def setUpTestData(cls):
        cls.chassis, _, cls.card, line_in, _ = make_hardware_types()
        amp = OpticalBlock.objects.create(module_type=cls.card, name="AMP", block_type="amplifier")
        entry = DeviceOrModuleTypeOpticalPin.objects.create(
            module_type=cls.card, name="LINE", direction="in", front_port_template=line_in, port_position=1,
        )
        amp_in = DeviceOrModuleTypeOpticalPin.objects.create(module_type=cls.card, optical_block=amp, name="IN", direction="in")
        InternalOpticalLink.objects.create(source_pin=entry, target_pin=amp_in)
        RearPortTemplate.objects.create(module_type=cls.card, name="MPO", type="mpo", positions=2)
        InterfaceTemplate.objects.create(module_type=cls.card, name="sfp", type="10gbase-x-sfpp")

    def test_module_type_tab(self):
        response = self.client.get(reverse("dcim:moduletype_optical_internals", kwargs={"pk": self.card.pk}))
        self.assertHttpStatus(response, 200)
        for title in ("Blocks", "Pins", "Internal links", "Transceivers", "ODU muxes and switches"):
            self.assertContains(response, title)

    def test_device_type_tab(self):
        response = self.client.get(reverse("dcim:devicetype_optical_internals", kwargs={"pk": self.chassis.pk}))
        self.assertHttpStatus(response, 200)

    def diagram(self, response):
        return response.context["diagram"] if "diagram" in response.context else self.fail("no diagram")

    def test_diagram_draws_the_rows_of_the_type(self):
        response = self.client.get(reverse("dcim:moduletype_optical_internals", kwargs={"pk": self.card.pk}))
        self.assertContains(response, 'id="dwdm-diagram-data"')
        self.assertContains(response, "netbox_dwdm/optical-diagram.js")
        diagram = self.diagram(response)
        self.assertEqual([b["name"] for b in diagram["blocks"]], ["AMP"])
        pins = {p["name"]: p for p in diagram["pins"]}
        self.assertEqual(pins["LINE"]["surface"], "LINE-IN")
        self.assertTrue(pins["LINE"]["sends"])
        self.assertFalse(pins["IN"]["sends"])
        self.assertEqual(
            [(link["source"], link["target"]) for link in diagram["links"]], [(pins["LINE"]["id"], pins["IN"]["id"])]
        )

    def test_diagram_links_only_with_permission(self):
        response = self.client.get(reverse("dcim:moduletype_optical_internals", kwargs={"pk": self.card.pk}))
        self.assertIsNone(self.diagram(response)["links_api"])
        self.add_permissions("netbox_dwdm.add_internalopticallink")
        response = self.client.get(reverse("dcim:moduletype_optical_internals", kwargs={"pk": self.card.pk}))
        self.assertEqual(self.diagram(response)["links_api"], "/api/plugins/dwdm/internal-optical-links/")

    def tab(self):
        return self.client.get(reverse("dcim:moduletype_optical_internals", kwargs={"pk": self.card.pk}))

    def test_diagram_draws_ports_rear_ports_and_interfaces(self):
        diagram = self.diagram(self.tab())
        self.assertEqual(
            [(e["kind"], e["name"], e["positions"], e["side"]) for e in diagram["elements"]],
            [("dcim.frontport", "LINE-IN", 1, "front"), ("dcim.frontport", "LINE-OUT", 1, "front"),
             ("dcim.rearport", "MPO", 2, "rear"), ("dcim.interface", "sfp", 1, "front")],
        )
        pins = {p["name"]: p for p in diagram["pins"]}
        self.assertEqual((pins["LINE"]["element"], pins["LINE"]["position"]), (diagram["elements"][0]["key"], 1))
        self.assertIsNone(pins["IN"]["element"])

    def test_diagram_layout_is_saved_with_permission(self):
        diagram = self.diagram(self.tab())
        self.assertIsNone(diagram["layout"])
        self.assertFalse(diagram["can_save_layout"])
        self.add_permissions("netbox_dwdm.add_opticallayout")
        self.assertTrue(self.diagram(self.tab())["can_save_layout"])
        OpticalLayout.objects.create(module_type=self.card, positions={"block:1": [40, 60]})
        self.add_permissions("netbox_dwdm.view_opticallayout")
        diagram = self.diagram(self.tab())
        self.assertEqual(diagram["layout"]["positions"], {"block:1": [40, 60]})
        self.assertFalse(diagram["can_save_layout"])  # changing it needs change_opticallayout
        self.assertFalse(diagram["can_reset_layout"])

    def test_diagram_moves_pins_only_with_permission(self):
        response = self.client.get(reverse("dcim:moduletype_optical_internals", kwargs={"pk": self.card.pk}))
        self.assertIsNone(self.diagram(response)["pins_api"])
        self.add_permissions("netbox_dwdm.change_deviceormoduletypeopticalpin")
        response = self.client.get(reverse("dcim:moduletype_optical_internals", kwargs={"pk": self.card.pk}))
        self.assertEqual(self.diagram(response)["pins_api"], "/api/plugins/dwdm/device-or-module-type-optical-pins/")

    def test_ports_panel_lists_every_slot(self):
        self.add_permissions("netbox_dwdm.add_deviceormoduletypeopticalpin")
        response = self.tab()
        self.assertContains(response, "Ports")
        rows = [
            (row["element"]["name"], row["position"], [slot["pin"] and slot["pin"].name for slot in row["slots"]])
            for row in response.context["rows"]
        ]
        self.assertEqual(rows, [
            ("LINE-IN", 1, ["LINE", None]), ("LINE-OUT", 1, [None, None]),
            ("MPO", 1, [None, None]), ("MPO", 2, [None, None]), ("sfp", 1, [None, None]),
        ])
        free = response.context["rows"][0]["slots"][1]["add_url"]
        self.assertIn("port_position=1", free)
        self.assertIn("direction=out", free)
        rear = response.context["rows"][3]["slots"][0]["add_url"]
        self.assertIn("rear_port_template=", rear)
        self.assertIn("port_position=2", rear)
        interface = response.context["rows"][4]["slots"][0]["add_url"]
        self.assertIn("interface_template=", interface)
        self.assertNotIn("port_position", interface)



class CrossConnectViews(PluginViews):
    def test_export_objects(self):
        """All data exports as YAML in the shape of the import form, so it can be imported again."""
        self.add_permissions(f"netbox_dwdm.view_{self.model._meta.model_name}")
        response = self.client.get(f"{self._get_url('list')}?export")
        self.assertHttpStatus(response, 200)
        documents = list(yaml.safe_load_all(response.content))
        self.assertEqual(len(documents), self.model.objects.count())
        import_fields = set(getattr(forms, f"{self.model.__name__}ImportForm")().fields)
        for document in documents:
            self.assertEqual(document["device"], "roadm-1")
            self.assertLessEqual(set(document), import_fields)


class OpticalCrossConnectViewTest(CrossConnectViews, ViewTestCases.PrimaryObjectViewTestCase):
    model = OpticalCrossConnect
    # The form takes THz; the row keeps MHz (test_frequencies_in_thz).
    validation_excluded_fields = ["frequency_start", "frequency_end"]

    @classmethod
    def setUpTestData(cls):
        roadm = make_roadm()
        device = roadm["device"]
        cls.owner = owner = owner_service()
        for n in range(3):
            start, end = flex_slot(n)
            OpticalCrossConnect.objects.create(
                device=device, source_pin=roadm["COM"], target_pin=roadm[f"OUT{n + 1}"],
                frequency_start=start, frequency_end=end,
            ).spectrum_services.add(owner)
        start, end = flex_slot(10)
        cls.form_data = {
            "device": device.pk, "source_pin": roadm["COM"].pk, "target_pin": roadm["OUT4"].pk,
            "frequency_start": mhz_to_thz(start), "frequency_end": mhz_to_thz(end),
            "spectrum_services": [owner.pk], "tags": [],
        }
        rows = [
            f"roadm-1,,WSS,COM,OUT4,{mhz_to_thz(start)},{mhz_to_thz(end)},{owner.name}"
            for start, end in (flex_slot(20), flex_slot(21), flex_slot(22))
        ]
        cls.csv_data = (
            "device,module_bay,optical_block,source_pin,target_pin,frequency_start,frequency_end,spectrum_services",
            *rows,
        )
        cls.csv_update_data = (
            "id,description",
            *(f"{xc.pk},updated" for xc in OpticalCrossConnect.objects.all()),
        )
        cls.bulk_edit_data = {"description": "bulk edited"}
        cls.roadm = roadm

    def test_bulk_edit_frequencies(self):
        """The same channel on two ROADMs moves to another slot at once."""
        first = OpticalCrossConnect.objects.get(target_pin=self.roadm["OUT1"])
        device = self.roadm["device"]
        other = Device.objects.create(name="roadm-2", device_type=device.device_type, site=device.site, role=device.role)
        second = OpticalCrossConnect.objects.create(
            device=other, source_pin=self.roadm["COM"], target_pin=self.roadm["OUT1"],
            frequency_start=first.frequency_start, frequency_end=first.frequency_end,
        )
        second.spectrum_services.add(self.owner)
        self.add_permissions("netbox_dwdm.view_opticalcrossconnect", "netbox_dwdm.change_opticalcrossconnect")
        start, end = flex_slot(30)
        response = self.client.post(self._get_url("bulk_edit"), {
            "pk": [first.pk, second.pk], "frequency_start": mhz_to_thz(start), "frequency_end": mhz_to_thz(end),
            "_apply": True,
        })
        self.assertHttpStatus(response, 302)
        for xc in (first, second):
            xc.refresh_from_db()
            self.assertEqual((xc.frequency_start, xc.frequency_end), (start, end))

    def test_bulk_edit_frequencies_refuses_overlap(self):
        """Three cross-connects on COM cannot all take one slot: none of them changes."""
        before = list(OpticalCrossConnect.objects.values_list("pk", "frequency_start").order_by("pk"))
        self.add_permissions("netbox_dwdm.view_opticalcrossconnect", "netbox_dwdm.change_opticalcrossconnect")
        start, end = flex_slot(30)
        response = self.client.post(self._get_url("bulk_edit"), {
            "pk": [pk for pk, _ in before], "frequency_start": mhz_to_thz(start), "frequency_end": mhz_to_thz(end),
            "_apply": True,
        })
        self.assertHttpStatus(response, 200)
        self.assertEqual(list(OpticalCrossConnect.objects.values_list("pk", "frequency_start").order_by("pk")), before)

    def test_frequencies_in_thz(self):
        """People type and read THz, to the MHz; the row keeps whole MHz."""
        form = forms.OpticalCrossConnectForm(data={
            **self.form_data, "frequency_start": "193.80625", "frequency_end": "193.84375",
        })
        self.assertTrue(form.is_valid(), form.errors)
        xc = form.save()
        xc.spectrum_services.set(form.cleaned_data["spectrum_services"])
        self.assertEqual((xc.frequency_start, xc.frequency_end), (193_806_250, 193_843_750))
        # Its edit form, and the add form a Clone link opens (the link carries MHz), show THz.
        for form in (
            forms.OpticalCrossConnectForm(instance=xc),
            forms.OpticalCrossConnectForm(initial={"frequency_start": str(xc.frequency_start)}),
        ):
            self.assertIn('value="193.80625"', str(form["frequency_start"]))
        self.add_permissions("netbox_dwdm.view_opticalcrossconnect")
        self.assertContains(self.client.get(xc.get_absolute_url()), "193.80625")
        # Finer than a MHz is refused.
        form = forms.OpticalCrossConnectForm(data={
            **self.form_data, "frequency_start": "193.0000001", "frequency_end": "193.1",
        })
        self.assertIn("frequency_start", form.errors)

    def test_clone(self):
        """Clone fills in the unit and the slot; only the pins are left to choose."""
        xc = OpticalCrossConnect.objects.get(target_pin=self.roadm["OUT1"])
        self.assertEqual(xc.clone(), {
            "device": xc.device_id, "frequency_start": xc.frequency_start, "frequency_end": xc.frequency_end,
            "tags": [],
        })
        self.add_permissions("netbox_dwdm.view_opticalcrossconnect", "netbox_dwdm.add_opticalcrossconnect")
        response = self.client.get(xc.get_absolute_url())
        self.assertContains(response, f"frequency_start={xc.frequency_start}")
        # Each row of the list has a Clone button next to the pencil.
        response = self.client.get(self._get_url("list"))
        self.assertContains(response, f'href="{self._get_url("add")}?device={xc.device_id}&amp;frequency_start=', count=3)


class DigitalCrossConnectViewTest(CrossConnectViews, ViewTestCases.PrimaryObjectViewTestCase):
    model = DigitalCrossConnect
    validation_excluded_fields = ["device"]  # it only narrows the interface pickers

    @classmethod
    def setUpTestData(cls):
        swp = make_switchponder()
        swp["device"].name = "roadm-1"  # the name the export tests look for
        swp["device"].save()
        DigitalCrossConnect.objects.create(a_interface=swp["C1"], z_interface=swp["L1"], z_tributary_slots=list(range(1, 81)))
        DigitalCrossConnect.objects.create(a_interface=swp["C3"], z_interface=swp["L2"], z_tributary_slots=list(range(1, 81)))
        DigitalCrossConnect.objects.create(a_interface=swp["L1"], a_tributary_slots=list(range(81, 89)),
                                           z_interface=swp["L2"], z_tributary_slots=list(range(81, 89)))
        cls.form_data = {
            "device": swp["device"].pk, "a_interface": swp["C4"].pk, "a_tributary_slots": "",
            "z_interface": swp["L2"].pk, "z_tributary_slots": ",".join(str(n) for n in range(89, 97)), "tags": [],
        }
        cls.csv_data = (
            "device,a_interface,a_tributary_slots,z_interface,z_tributary_slots",
            "roadm-1,C4,,L2,89-96",
            "roadm-1,L1,97-104,L2,97-104",
            "roadm-1,L1,105-112,L2,105-112",
        )
        cls.csv_update_data = (
            "id,description",
            *(f"{xc.pk},updated" for xc in DigitalCrossConnect.objects.all()),
        )
        cls.bulk_edit_data = {"description": "bulk edited"}

    def test_slots_as_runs(self):
        """Slots read as runs with their rate, `1-80 (100G)`, and a side without slots as the whole signal."""
        self.add_permissions("netbox_dwdm.view_digitalcrossconnect")
        response = self.client.get(self._get_url("list"))
        self.assertContains(response, "81-88 (10G)")
        self.assertNotContains(response, "81, 82")
        response = self.client.get(DigitalCrossConnect.objects.get(a_interface__name="C1").get_absolute_url())
        self.assertContains(response, "1-80 (100G)")
        self.assertContains(response, "whole")


class ServiceViews(PluginViews):
    def test_export_objects(self):
        """All data exports, and the detail page shows the derived state."""
        self.add_permissions(f"netbox_dwdm.view_{self.model._meta.model_name}")
        response = self.client.get(f"{self._get_url('list')}?export=table")
        self.assertHttpStatus(response, 200)

    def test_state_panel(self):
        # The trace reads what the user may view: all of it here.
        self.add_permissions(
            f"netbox_dwdm.view_{self.model._meta.model_name}", "netbox_dwdm.view_opticalspectrumservice",
            "netbox_dwdm.view_deviceormoduletypeopticalpin", "netbox_dwdm.view_opticalblock", "netbox_dwdm.view_internalopticallink",
            "netbox_dwdm.view_opticalcrossconnect", "netbox_dwdm.view_digitalcrossconnect",
            "dcim.view_device", "dcim.view_module", "dcim.view_frontport", "dcim.view_rearport",
            "dcim.view_interface", "dcim.view_modulebay", "dcim.view_cable",
        )
        response = self.client.get(self.model.objects.first().get_absolute_url())
        self.assertHttpStatus(response, 200)
        self.assertContains(response, "Complete")

    def test_end_devices(self):
        """Each end shows its device, linked, after the virtual chassis it is a member of."""
        self.add_permissions(f"netbox_dwdm.view_{self.model._meta.model_name}")
        service = self.model.objects.first()
        end = "a_front_port" if hasattr(service, "a_front_port") else "a_interface"
        device = getattr(service, end).device
        chassis = VirtualChassis.objects.create(name="VC-A")
        Device.objects.filter(pk=device.pk).update(virtual_chassis=chassis, vc_position=1)
        response = self.client.get(service.get_absolute_url())
        self.assertHttpStatus(response, 200)
        self.assertContains(response, "A device")
        self.assertContains(response, chassis.get_absolute_url())
        self.assertContains(response, device.get_absolute_url())


def band(i):
    """The i-th 400 GHz band from 193 THz: services side by side on one line never overlap."""
    return 193_000_000 + 400_000 * i, 193_400_000 + 400_000 * i


def centre(i, service=0):
    """The i-th 50 GHz carrier of the `service`-th band."""
    return band(service)[0] + 25_000 + 50_000 * i


def _line_services(n=3, signals=True):
    line = make_line()
    spectra = [line_service(line, f"OSS-{i}", band(i)) for i in range(n)]
    if not signals:  # a spectrum service with signals on it may not be deleted
        return line, spectra, []
    signals = [
        OpticalTransportSignal.objects.create(
            name=f"OTS-{i}", central_frequency=centre(i), mode=line["mode"], spectrum_service=spectra[0],
            a_interface=line["ta_line"], z_interface=line["tb_line"],
        )
        for i in range(n)
    ]
    for i, signal in enumerate(signals):
        OpticalDigitalService.objects.create(
            name=f"ODS-{i}", signal="100ge", a_interface=line["ta_c1"], z_interface=line["tb_c1"]
        )
    return line, spectra, signals


class OpticalSpectrumServiceViewTest(ServiceViews, ViewTestCases.PrimaryObjectViewTestCase):
    model = OpticalSpectrumService
    validation_excluded_fields = ["frequency_start", "frequency_end"]  # THz in the form, MHz in the row

    @classmethod
    def setUpTestData(cls):
        line, _, _ = _line_services(signals=False)
        cls.form_data = {
            "name": "OSS-new", "frequency_start": "191", "frequency_end": "191.1", "a_front_port": line["add"].pk,
            "a_position": 1, "z_front_port": line["drop"].pk, "z_position": 1, "tags": [],
        }
        cls.csv_data = (
            "name,frequency_start,frequency_end,a_device,a_front_port,a_position,z_device,z_front_port,z_position",
            "OSS-a,191.1,191.2,roadm-a,AD,1,roadm-b,AD,1",
            "OSS-b,191.2,191.3,roadm-a,AD,1,roadm-b,AD,1",
            "OSS-c,191.3,191.4,roadm-a,AD,1,roadm-b,AD,1",
        )
        cls.csv_update_data = ("id,description", *(f"{o.pk},updated" for o in OpticalSpectrumService.objects.all()))
        cls.bulk_edit_data = {"description": "bulk edited"}


class OpticalTransportSignalViewTest(ServiceViews, ViewTestCases.PrimaryObjectViewTestCase):
    model = OpticalTransportSignal
    validation_excluded_fields = ["central_frequency"]  # THz in the form, MHz in the row

    @classmethod
    def setUpTestData(cls):
        line, spectra, _ = _line_services()
        cls.form_data = {
            "name": "OTS-new", "spectrum_service": spectra[0].pk, "mode": line["mode"].pk,
            "central_frequency": mhz_to_thz(centre(5)), "a_interface": line["ta_line"].pk,
            "z_interface": line["tb_line"].pk,
            "tags": [],
        }
        cls.csv_data = (
            "name,spectrum_service,mode,central_frequency,a_device,a_interface,z_device,z_interface",
            *(f"OTS-{c},OSS-1,100G-QPSK,{mhz_to_thz(centre(i, service=1))},ta,line,tb,line" for i, c in enumerate("abc")),
        )
        cls.csv_update_data = ("id,description", *(f"{o.pk},updated" for o in OpticalTransportSignal.objects.all()))
        cls.bulk_edit_data = {"description": "bulk edited"}

    def test_filter_by_digital_service(self):
        """A digital service's page lists the transport signals its walk crosses (here, every one on its line)."""
        self.add_permissions("netbox_dwdm.view_opticaltransportsignal")
        service = OpticalDigitalService.objects.get(name="ODS-1")
        OpticalTransportSignal.objects.filter(name="OTS-2").update(a_interface=service.a_interface)  # off its line
        response = self.client.get(f"{self._get_url('list')}?digital_service_id={service.pk}")
        self.assertHttpStatus(response, 200)
        self.assertContains(response, "OTS-0")
        self.assertContains(response, "OTS-1")
        self.assertNotContains(response, "OTS-2")


class OpticalDigitalServiceViewTest(ServiceViews, ViewTestCases.PrimaryObjectViewTestCase):
    model = OpticalDigitalService

    @classmethod
    def setUpTestData(cls):
        line, _, signals = _line_services()
        cls.form_data = {
            "name": "ODS-new", "signal": "100ge", "a_interface": line["ta_c1"].pk, "z_interface": line["tb_c1"].pk,
            "tags": [],
        }
        cls.csv_data = (
            "name,signal,a_device,a_interface,z_device,z_interface",
            *(f"ODS-{c},,ta,c1,tb,c1" for c in "abc"),  # the signal: the one both ends have
        )
        cls.csv_update_data = ("id,description", *(f"{o.pk},updated" for o in OpticalDigitalService.objects.all()))
        cls.bulk_edit_data = {"description": "bulk edited"}


class DeviceOrModuleOpticalPinViewTest(ViewTestCases.GetObjectViewTestCase, ViewTestCases.ListObjectsViewTestCase):
    """Listed, shown and exported; nothing to add, edit or delete."""

    model = DeviceOrModuleOpticalPin

    def _get_base_url(self):
        return "plugins:netbox_dwdm:deviceormoduleopticalpin_{}"

    @classmethod
    def setUpTestData(cls):
        make_roadm()

    def test_no_add_or_edit_pages(self):
        from django.urls import NoReverseMatch

        for action in ("add", "edit", "delete", "bulk_import", "bulk_edit", "bulk_delete"):
            with self.assertRaises(NoReverseMatch):
                reverse(f"plugins:netbox_dwdm:deviceormoduleopticalpin_{action}", kwargs={"pk": 1} if action in ("edit", "delete") else {})

from dcim.models import InterfaceTemplate, ModuleType, Site
from django.core.exceptions import ValidationError
from utilities.testing import APIViewTestCases

from netbox_dwdm.graphql.types import (
    DigitalCrossConnectType,
    InternalOpticalLinkType,
    OpticalBlockType,
    OpticalCrossConnectType,
    OpticalDigitalServiceType,
    OpticalLayoutType,
    DeviceOrModuleOpticalPinType,
    DeviceOrModuleTypeOpticalPinType,
    OpticalSpectrumServiceType,
    OpticalTransportSignalType,
    OduBlockType,
    SiteDiagramLayoutType,
    TransceiverModeType,
    TransceiverType,
)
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
    OpticalTransportSignal,
    OduBlock,
    SiteDiagramLayout,
    Transceiver,
    TransceiverMode,
)

from .fixtures import (
    flex_slot, line_service, make_hardware_types, make_line, make_roadm, make_switchponder, owner_service, transceiver,
)


class PluginAPI:
    """Points NetBox's API tests at the plugin's API."""

    view_namespace = "plugins-api:netbox_dwdm"
    bulk_update_data = {"description": "updated over the API"}
    bulk_update_invalid_data = {"description": "x" * 201}  # longer than the 200 allowed


class OpticalBlockAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = OpticalBlock
    type_class = OpticalBlockType
    graphql_base_name = "netbox_dwdm_optical_block"
    brief_fields = ["block_type", "description", "display", "id", "name", "url"]

    @classmethod
    def setUpTestData(cls):
        _, _, card, _, _ = make_hardware_types()
        OpticalBlock.objects.bulk_create([
            OpticalBlock(module_type=card, name="AMP1", block_type="amplifier"),
            OpticalBlock(module_type=card, name="AMP2", block_type="amplifier"),
            OpticalBlock(module_type=card, name="WSS1", block_type="wss", grid="itu-flex"),
        ])
        cls.create_data = [
            {"module_type": card.pk, "name": "VOA1", "block_type": "voa"},
            {"module_type": card.pk, "name": "WSS2", "block_type": "wss", "grid": "free"},
            {"module_type": card.pk, "name": "SPL1", "block_type": "splitter"},
        ]


class DeviceOrModuleTypeOpticalPinAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = DeviceOrModuleTypeOpticalPin
    type_class = DeviceOrModuleTypeOpticalPinType
    graphql_base_name = "netbox_dwdm_device_or_module_type_optical_pin"
    brief_fields = ["description", "direction", "display", "id", "name", "url"]

    @classmethod
    def setUpTestData(cls):
        _, _, card, line_in, _ = make_hardware_types()
        amp = OpticalBlock.objects.create(module_type=card, name="AMP-TAP", block_type="splitter")
        client = InterfaceTemplate.objects.create(module_type=card, name="c1", type="100gbase-x-qsfp28")
        DeviceOrModuleTypeOpticalPin.objects.bulk_create([
            DeviceOrModuleTypeOpticalPin(module_type=card, optical_block=amp, name="IN", direction="in"),
            DeviceOrModuleTypeOpticalPin(module_type=card, optical_block=amp, name="OUT", direction="out"),
            DeviceOrModuleTypeOpticalPin(module_type=card, optical_block=amp, name="OUT2", direction="out"),
        ])
        cls.create_data = [
            {"module_type": card.pk, "optical_block": amp.pk, "name": "MON", "direction": "out",
             "insertion_loss_db": 20},
            {"module_type": card.pk, "name": "LINE-IN", "direction": "in",
             "front_port_template": line_in.pk, "port_position": 1},
            {"module_type": card.pk, "name": "C1-RX", "direction": "in", "interface_template": client.pk},
        ]


class InternalOpticalLinkAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = InternalOpticalLink
    type_class = InternalOpticalLinkType
    graphql_base_name = "netbox_dwdm_internal_optical_link"
    user_permissions = ["netbox_dwdm.view_deviceormoduletypeopticalpin"]  # a link always shows its pins
    brief_fields = ["description", "display", "id", "url"]

    @classmethod
    def setUpTestData(cls):
        _, _, card, _, _ = make_hardware_types()
        voas = [OpticalBlock.objects.create(module_type=card, name=f"VOA{i}", block_type="voa") for i in range(1, 8)]
        ins = [DeviceOrModuleTypeOpticalPin.objects.create(module_type=card, optical_block=v, name="IN", direction="in") for v in voas]
        outs = [DeviceOrModuleTypeOpticalPin.objects.create(module_type=card, optical_block=v, name="OUT", direction="out") for v in voas]
        # VOA1 → VOA2 → VOA3 → VOA4 exist; VOA4 → … → VOA7 are created over the API.
        InternalOpticalLink.objects.bulk_create([
            InternalOpticalLink(source_pin=outs[i], target_pin=ins[i + 1]) for i in (0, 1, 2)
        ])
        cls.create_data = [{"source_pin": outs[i].pk, "target_pin": ins[i + 1].pk} for i in (3, 4, 5)]


class TransceiverAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = Transceiver
    type_class = TransceiverType
    graphql_base_name = "netbox_dwdm_transceiver"
    user_permissions = ["dcim.view_interfacetemplate", "dcim.view_moduletype"]
    brief_fields = ["description", "display", "id", "url"]

    @classmethod
    def setUpTestData(cls):
        _, _, card, _, _ = make_hardware_types()
        ports = [InterfaceTemplate.objects.create(module_type=card, name=f"p{n}", type="other") for n in range(6)]
        for port in ports[:3]:
            transceiver(port, ("100GE", "100ge", None))
        cls.create_data = [
            {"interface_template": ports[3].pk},
            {"interface_template": ports[4].pk, "grid": "itu-flex", "tuning_range_start": 191_300_000,
             "tuning_range_end": 196_100_000},
            {"interface_template": ports[5].pk, "grid": "free"},
        ]


class TransceiverModeAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = TransceiverMode
    type_class = TransceiverModeType
    graphql_base_name = "netbox_dwdm_transceiver_mode"
    user_permissions = ["netbox_dwdm.view_transceiver", "dcim.view_interfacetemplate"]
    brief_fields = ["description", "display", "id", "name", "signal", "url"]

    @classmethod
    def setUpTestData(cls):
        _, _, card, _, _ = make_hardware_types()
        port = InterfaceTemplate.objects.create(module_type=card, name="{module}", type="other")
        trx = transceiver(port, ("100G", "otu4", 37_500), ("200G", "otuc2", 37_500), ("400G", "otuc4", 75_000),
                          tuning=(191_300_000, 196_100_000))
        cls.create_data = [
            {"transceiver": trx.pk, "name": "300G", "signal": "otuc3", "carrier_width": 62_500},
            {"transceiver": trx.pk, "name": "500G", "signal": "otuc5", "carrier_width": 87_500},
            {"transceiver": trx.pk, "name": "client 100GE", "signal": "100ge"},
        ]


class OduBlockAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = OduBlock
    type_class = OduBlockType
    graphql_base_name = "netbox_dwdm_odu_block"
    user_permissions = ["dcim.view_interfacetemplate", "dcim.view_modulebaytemplate", "dcim.view_moduletype"]
    brief_fields = ["description", "display", "id", "kind", "name", "url"]

    @classmethod
    def setUpTestData(cls):
        from dcim.models import ModuleBayTemplate

        _, _, card, _, _ = make_hardware_types()
        bays = [ModuleBayTemplate.objects.create(module_type=card, name=f"B{n}") for n in range(13)]
        for n in range(3):
            switch = OduBlock.objects.create(module_type=card, name=f"SW{n}", kind="switch")
            switch.module_bay_templates.set(bays[2 * n:2 * n + 2])
        cls.create_data = [
            {"module_type": card.pk, "name": "MUX", "kind": "mux", "line_module_bay_template": bays[6].pk,
             "client_signal": "100ge", "module_bay_templates": [bays[7].pk, bays[8].pk]},
            {"module_type": card.pk, "name": "SW3", "kind": "switch", "module_bay_templates": [bays[9].pk, bays[10].pk]},
            {"module_type": card.pk, "name": "MUX2", "kind": "mux", "line_module_bay_template": bays[11].pk,
             "client_signal": "10ge", "module_bay_templates": [bays[12].pk]},
        ]

    def test_a_mux_takes_its_client_signal_from_its_interfaces(self):
        from dcim.models import ModuleBayTemplate

        self.add_permissions("netbox_dwdm.add_odublock", "netbox_dwdm.change_odublock")
        card = OduBlock.objects.first().module_type
        client = card.interfacetemplates.create(name="E1", type="100gbase-lr4")
        cage = ModuleBayTemplate.objects.get(module_type=card, name="B7")
        data = {"module_type": card.pk, "name": "MUX", "kind": "mux",
                "line_module_bay_template": ModuleBayTemplate.objects.get(module_type=card, name="B6").pk}
        response = self.client.post(self._get_list_url(), {**data, "module_bay_templates": [cage.pk]}, format="json",
                                    **self.header)
        self.assertHttpStatus(response, 400)  # a cage says nothing
        response = self.client.post(self._get_list_url(), {**data, "interface_templates": [client.pk]}, format="json",
                                    **self.header)
        self.assertHttpStatus(response, 201)
        mux = OduBlock.objects.get(name="MUX")
        self.assertEqual(mux.client_signal, "100ge")
        mux.client_signal = "10ge"
        mux.save()
        response = self.client.patch(self._get_detail_url(mux), {"kind": "mux", "description": "x"}, format="json",
                                     **self.header)
        self.assertHttpStatus(response, 200)
        mux.refresh_from_db()
        self.assertEqual(mux.client_signal, "10ge")  # what people chose stays

    def test_a_port_is_in_one_block(self):
        self.add_permissions("netbox_dwdm.add_odublock")
        taken = OduBlock.objects.get(name="SW0").module_bay_templates.first()
        data = {"module_type": taken.module_type_id, "name": "SWX", "kind": "switch",
                "module_bay_templates": [taken.pk, OduBlock.objects.get(name="SW1").module_bay_templates.first().pk]}
        response = self.client.post(self._get_list_url(), data, format="json", **self.header)
        self.assertHttpStatus(response, 400)


class OpticalCrossConnectAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = OpticalCrossConnect
    type_class = OpticalCrossConnectType
    graphql_base_name = "netbox_dwdm_optical_cross_connect"
    user_permissions = ["netbox_dwdm.view_deviceormoduletypeopticalpin", "dcim.view_device"]
    brief_fields = ["description", "display", "frequency_end", "frequency_start", "id", "url"]

    @classmethod
    def setUpTestData(cls):
        roadm = make_roadm()
        device = roadm["device"]
        owner = owner_service()
        for n in range(3):
            start, end = flex_slot(n)
            OpticalCrossConnect.objects.create(
                device=device, source_pin=roadm["COM"], target_pin=roadm[f"OUT{n + 1}"],
                frequency_start=start, frequency_end=end,
            ).spectrum_services.add(owner)
        cls.create_data = []
        for n in range(3, 6):
            start, end = flex_slot(n)
            cls.create_data.append({
                "device": device.pk, "source_pin": roadm["COM"].pk, "target_pin": roadm["OUT4"].pk,
                "frequency_start": start, "frequency_end": end, "spectrum_services": [owner.pk],
            })


class DigitalCrossConnectAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = DigitalCrossConnect
    type_class = DigitalCrossConnectType
    graphql_base_name = "netbox_dwdm_digital_cross_connect"
    user_permissions = ["dcim.view_interface", "dcim.view_device"]
    brief_fields = ["description", "display", "id", "url"]

    @classmethod
    def setUpTestData(cls):
        swp = make_switchponder()
        DigitalCrossConnect.objects.create(a_interface=swp["C1"], z_interface=swp["L1"], z_tributary_slots=list(range(1, 81)))
        DigitalCrossConnect.objects.create(a_interface=swp["C3"], z_interface=swp["L2"], z_tributary_slots=list(range(1, 81)))
        DigitalCrossConnect.objects.create(a_interface=swp["L1"], a_tributary_slots=list(range(81, 89)),
                                           z_interface=swp["L2"], z_tributary_slots=list(range(81, 89)))
        cls.create_data = [
            {"a_interface": swp["C4"].pk, "z_interface": swp["L2"].pk, "z_tributary_slots": list(range(89, 97))},
            {"a_interface": swp["L1"].pk, "a_tributary_slots": list(range(97, 105)), "z_interface": swp["L2"].pk,
             "z_tributary_slots": list(range(97, 105))},
            {"a_interface": swp["L1"].pk, "a_tributary_slots": list(range(105, 113)), "z_interface": swp["L2"].pk,
             "z_tributary_slots": list(range(105, 113))},
        ]

    def test_g709_decides_the_slots(self):
        self.add_permissions("netbox_dwdm.add_digitalcrossconnect")
        data = {**self.create_data[0], "z_tributary_slots": [97]}  # a 10GE takes 8 slots of 1.25G
        response = self.client.post(self._get_list_url(), data, format="json", **self.header)
        self.assertHttpStatus(response, 400)


# What a service's nested ends show; never the model under test, which its own tests grant.
ENDS_VIEW = ["dcim.view_frontport", "dcim.view_interface", "netbox_dwdm.view_transceivermode"]


def band(i):
    """The i-th 400 GHz band from 193 THz: services side by side on one line never overlap."""
    return 193_000_000 + 400_000 * i, 193_400_000 + 400_000 * i


def centre(i, service=0):
    """The i-th 50 GHz carrier of the `service`-th band."""
    return band(service)[0] + 25_000 + 50_000 * i


def _services(n=3, signals=True):
    """A line, `n` spectrum services on it, and (with `signals`) `n` transport signals on the first."""
    line = make_line()
    spectra = [line_service(line, f"OSS-{i}", band(i)) for i in range(n)]
    if not signals:
        return line, spectra, []
    signals = [
        OpticalTransportSignal.objects.create(
            name=f"OTS-{i}", central_frequency=centre(i), mode=line["mode"], spectrum_service=spectra[0],
            a_interface=line["ta_line"], z_interface=line["tb_line"],
        )
        for i in range(n)
    ]
    return line, spectra, signals


class OpticalSpectrumServiceAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = OpticalSpectrumService
    type_class = OpticalSpectrumServiceType
    graphql_base_name = "netbox_dwdm_optical_spectrum_service"
    brief_fields = ["description", "display", "id", "name", "url"]
    user_permissions = ["dcim.view_frontport"]

    @classmethod
    def setUpTestData(cls):
        line, _, _ = _services(signals=False)  # a spectrum service with signals on it may not be deleted
        cls.create_data = [
            {"name": f"NEW-{i}", "frequency_start": band(10 + i)[0], "frequency_end": band(10 + i)[1],
             "a_front_port": line["add"].pk, "z_front_port": line["drop"].pk}
            for i in range(3)
        ]


class OpticalTransportSignalAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = OpticalTransportSignal
    type_class = OpticalTransportSignalType
    graphql_base_name = "netbox_dwdm_optical_transport_signal"
    user_permissions = [*ENDS_VIEW, "netbox_dwdm.view_opticalspectrumservice"]
    brief_fields = ["description", "display", "id", "name", "url"]

    @classmethod
    def setUpTestData(cls):
        line, spectra, _ = _services()
        cls.create_data = [
            {"name": f"NEW-{i}", "central_frequency": centre(i, service=1), "mode": line["mode"].pk,
             "spectrum_service": spectra[1].pk, "a_interface": line["ta_line"].pk, "z_interface": line["tb_line"].pk}
            for i in range(3)
        ]


class OpticalDigitalServiceAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = OpticalDigitalService
    type_class = OpticalDigitalServiceType
    graphql_base_name = "netbox_dwdm_optical_digital_service"
    user_permissions = [*ENDS_VIEW, "netbox_dwdm.view_opticaltransportsignal"]
    brief_fields = ["description", "display", "id", "name", "url"]

    @classmethod
    def setUpTestData(cls):
        line, _, _ = _services()
        for i in range(3):
            OpticalDigitalService.objects.create(
                name=f"ODS-{i}", signal="100ge", a_interface=line["ta_c1"], z_interface=line["tb_c1"]
            )
        cls.create_data = [
            {"name": f"NEW-{i}", "signal": "100ge", "a_interface": line["ta_c1"].pk, "z_interface": line["tb_c1"].pk}
            for i in range(3)
        ]

    def test_the_signal_and_the_transport_signals_are_worked_out(self):
        self.add_permissions("netbox_dwdm.add_opticaldigitalservice")
        data = {k: v for k, v in self.create_data[0].items() if k != "signal"}
        response = self.client.post(self._get_list_url(), data, format="json", **self.header)
        self.assertHttpStatus(response, 201)
        self.assertEqual(response.data["signal"]["value"], "100ge")
        self.assertEqual([s["name"] for s in response.data["transport_signals"]], ["OTS-0", "OTS-1", "OTS-2"])


class OpticalLayoutAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = OpticalLayout
    type_class = OpticalLayoutType
    graphql_base_name = "netbox_dwdm_optical_layout"
    brief_fields = ["display", "id", "url"]
    bulk_update_data = {"positions": {"block:1": [5, 5]}}
    bulk_update_invalid_data = {"positions": {"block:1": "here"}}

    @classmethod
    def setUpTestData(cls):
        _, _, card, _, _ = make_hardware_types()
        manufacturer = card.manufacturer
        types = [ModuleType.objects.create(manufacturer=manufacturer, model=f"Card {n}") for n in range(6)]
        for module_type in types[:3]:
            OpticalLayout.objects.create(module_type=module_type, positions={"block:1": [10, 10]})
        cls.create_data = [
            {"module_type": module_type.pk, "positions": {"block:2": [100, 40], "port:dcim.frontport:1": ["left", 0]}}
            for module_type in types[3:]
        ]


class SiteDiagramLayoutAPITest(PluginAPI, APIViewTestCases.APIViewTestCase):
    model = SiteDiagramLayout
    type_class = SiteDiagramLayoutType
    graphql_base_name = "netbox_dwdm_site_diagram_layout"
    brief_fields = ["display", "display_url", "id", "name", "url"]
    bulk_update_data = {"positions": {"device:1": [5, 5, 180, True]}}
    bulk_update_invalid_data = {"positions": {"device:1": [5, 5, 45, True]}}

    @classmethod
    def setUpTestData(cls):
        sites = [Site.objects.create(name=f"Site {n}", slug=f"site-{n}") for n in range(6)]
        for site in sites[:3]:
            SiteDiagramLayout.objects.create(name=site.name, site=site, positions={"device:1": [10, 10, 0, False]})
        cls.create_data = [
            {
                "name": f"{site.name} view", "site": site.pk, "filters": {"role": ["1"]},
                "positions": {"device:2": [100, 40, 90, False], "cable:3": [240, -60]}, "expanded": ["device:2"],
            }
            for site in sites[3:]
        ]

    def test_cable_points(self):
        """A cable people moved is a point on the page, [x, y]; a unit's place is refused for it."""
        layout = SiteDiagramLayout.objects.first()
        layout.positions = {"device:1": [10, 10, 0, False], "cable:7": [-40, 120.5]}
        layout.full_clean()
        for bad in ([10, 10, 0, False], [10], [True, 3], ["10", 3], [10, 200_000]):
            layout.positions = {"cable:7": bad}
            with self.assertRaises(ValidationError):
                layout.full_clean()


class DeviceOrModuleOpticalPinAPITest(
    PluginAPI,
    APIViewTestCases.GetObjectViewTestCase,
    APIViewTestCases.ListObjectsViewTestCase,
    APIViewTestCases.GraphQLTestCase,
):
    """Read only: the database keeps these rows."""

    model = DeviceOrModuleOpticalPin
    type_class = DeviceOrModuleOpticalPinType
    graphql_base_name = "netbox_dwdm_device_or_module_optical_pin"
    brief_fields = ["direction", "display", "id", "position", "url"]
    user_permissions = ["netbox_dwdm.view_deviceormoduletypeopticalpin", "dcim.view_device"]

    @classmethod
    def setUpTestData(cls):
        make_roadm()  # a device with a WSS: a row per pin

    def test_nobody_writes_them(self):
        self.add_permissions("netbox_dwdm.add_deviceormoduleopticalpin", "netbox_dwdm.change_deviceormoduleopticalpin")
        row = DeviceOrModuleOpticalPin.objects.first()
        response = self.client.post(self._get_list_url(), {"direction": "in"}, format="json", **self.header)
        self.assertHttpStatus(response, 405)
        response = self.client.patch(self._get_detail_url(row), {"direction": "out"}, format="json", **self.header)
        self.assertHttpStatus(response, 405)

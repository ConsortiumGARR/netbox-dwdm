from dcim.models import (
    Cable,
    Device,
    DeviceRole,
    DeviceType,
    FrontPort,
    FrontPortTemplate,
    Location,
    Manufacturer,
    Module,
    ModuleBay,
    ModuleBayTemplate,
    ModuleType,
    PortMapping,
    Rack,
    RearPort,
    Site,
    VirtualChassis,
)
from django.urls import reverse
from utilities.testing import TestCase

from netbox_dwdm.models import OpticalBlock, DeviceOrModuleTypeOpticalPin, SiteDiagramLayout

VIEW = (
    "dcim.view_site", "dcim.view_location", "dcim.view_rack", "dcim.view_virtualchassis", "dcim.view_device",
    "dcim.view_module", "dcim.view_modulebay", "dcim.view_frontport", "dcim.view_rearport", "dcim.view_interface",
    "dcim.view_consoleport", "dcim.view_consoleserverport", "dcim.view_powerport", "dcim.view_poweroutlet",
    "dcim.view_cable", "dcim.view_devicetype", "dcim.view_moduletype",
    "dcim.view_frontporttemplate", "dcim.view_rearporttemplate", "dcim.view_interfacetemplate", "dcim.view_modulebaytemplate",
    "netbox_dwdm.view_opticalblock", "netbox_dwdm.view_deviceormoduletypeopticalpin", "netbox_dwdm.view_internalopticallink",
    "netbox_dwdm.view_opticallayout", "netbox_dwdm.view_sitediagramlayout",
)


class SiteDiagramTest(TestCase):
    """
    A site with a rack of two amplifiers, cabled one after the other and on to an amplifier at
    another site, and a virtual chassis of two chassis, one holding a card.
    """

    user_permissions = VIEW

    @staticmethod
    def port(device, name):
        return FrontPort.objects.get(device=device, name=name)

    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="Acme", slug="acme")
        cls.site = Site.objects.create(name="Site", slug="site")
        far_site = Site.objects.create(name="Far", slug="far")
        cls.location = Location.objects.create(site=cls.site, name="Room", slug="room")
        cls.rack = Rack.objects.create(site=cls.site, location=cls.location, name="R1")
        cls.role = DeviceRole.objects.create(name="Optical", slug="optical")
        cls.other_role = DeviceRole.objects.create(name="Other", slug="other")

        amp_type = DeviceType.objects.create(manufacturer=manufacturer, model="Amplifier", slug="amplifier")
        cls.line_in = line_in = FrontPortTemplate.objects.create(device_type=amp_type, name="IN", type="lc", positions=1)
        line_out = FrontPortTemplate.objects.create(device_type=amp_type, name="OUT", type="lc", positions=1)
        amp = OpticalBlock.objects.create(device_type=amp_type, name="AMP", block_type="amplifier")
        cls.amp_in = DeviceOrModuleTypeOpticalPin.objects.create(
            device_type=amp_type, optical_block=amp, name="IN", direction="in", front_port_template=line_in,
            port_position=1,
        )
        DeviceOrModuleTypeOpticalPin.objects.create(
            device_type=amp_type, optical_block=amp, name="OUT", direction="out", front_port_template=line_out,
            port_position=1,
        )

        def device(name, device_type, site=None, **kwargs):
            return Device.objects.create(
                name=name, device_type=device_type, site=site or cls.site, role=kwargs.pop("role", cls.role), **kwargs
            )

        cls.amp1 = device("amp-1", amp_type, location=cls.location, rack=cls.rack, position=10, face="front")
        cls.amp2 = device("amp-2", amp_type, location=cls.location, rack=cls.rack, position=12, face="front")
        cls.amp3 = device("amp-3", amp_type, site=far_site)
        Cable(a_terminations=[cls.port(cls.amp1, "OUT")], b_terminations=[cls.port(cls.amp2, "IN")]).save()
        Cable(a_terminations=[cls.port(cls.amp2, "OUT")], b_terminations=[cls.port(cls.amp3, "IN")]).save()

        chassis_type = DeviceType.objects.create(manufacturer=manufacturer, model="Chassis", slug="chassis")
        cls.slot = ModuleBayTemplate.objects.create(device_type=chassis_type, name="Slot 1")
        card_type = ModuleType.objects.create(manufacturer=manufacturer, model="Card")
        cls.card_line = FrontPortTemplate.objects.create(module_type=card_type, name="LINE", type="lc", positions=1)
        cls.vc = VirtualChassis.objects.create(name="vc")
        cls.chassis1 = device("chassis-1", chassis_type, location=cls.location, role=cls.other_role,
                              virtual_chassis=cls.vc, vc_position=1)
        cls.chassis2 = device("chassis-2", chassis_type, location=cls.location, virtual_chassis=cls.vc, vc_position=2)
        cls.card = Module.objects.create(
            device=cls.chassis1, module_bay=ModuleBay.objects.get(device=cls.chassis1, name="Slot 1"),
            module_type=card_type,
        )

    def data(self, **params):
        response = self.client.get(reverse("plugins:netbox_dwdm:site_diagram_data"), params)
        self.assertHttpStatus(response, 200)
        return response.json()

    def units(self, data):
        return {u["name"]: u for u in data["units"]}

    def test_page(self):
        response = self.client.get(reverse("plugins:netbox_dwdm:site_diagram"), {"site": self.site.pk})
        self.assertHttpStatus(response, 200)
        self.assertContains(response, "data-dwdm-site-diagram")
        # Without permission to change anything, the page offers no editing.
        config = response.context["config"]
        self.assertEqual(config["can"], dict.fromkeys(config["can"], False))
        self.assertNotIn("optical_cross_connects_api", config)
        # The types and profiles a cable's label offers, in NetBox's groups.
        groups = {g["group"]: dict(g["choices"]) for g in config["cable_profiles"]}
        self.assertEqual(groups["Single"]["single-1c1p"], "1C1P")
        self.assertIn("trunk-2c1p", groups["Trunk"])
        types = {value for g in config["cable_types"] for value, _ in g["choices"]}
        self.assertTrue({"smf", "smf-os2", "mmf-om4"} <= types)

    def test_page_offers_what_the_user_may_change(self):
        self.add_permissions("dcim.add_cable", "dcim.delete_module", "netbox_dwdm.add_opticalcrossconnect")
        config = self.client.get(reverse("plugins:netbox_dwdm:site_diagram")).context["config"]
        self.assertTrue(config["can"]["add_cable"])
        self.assertTrue(config["can"]["delete_module"])
        self.assertFalse(config["can"]["add_module"])
        self.add_permissions("netbox_dwdm.add_sitediagramlayout")
        config = self.client.get(reverse("plugins:netbox_dwdm:site_diagram")).context["config"]
        self.assertTrue(config["can"]["add_layout"])
        self.assertFalse(config["can"]["change_layout"])
        self.assertEqual(config["layouts_api"], "/api/plugins/dwdm/site-diagram-layouts/")
        self.assertNotIn("optical_cross_connects_api", config)  # they come with their spectrum service

    def test_a_service_lights_up(self):
        from netbox_dwdm.models import OpticalSpectrumService

        service = OpticalSpectrumService.objects.create(
            name="OSS", frequency_start=191_000_000, frequency_end=196_000_000,
            a_front_port=self.port(self.amp1, "IN"), z_front_port=self.port(self.amp2, "OUT"),
        )
        self.add_permissions("netbox_dwdm.view_opticalspectrumservice", "dcim.view_frontport")
        response = self.client.get(
            reverse("plugins:netbox_dwdm:site_diagram_trace"),
            {"service": f"opticalspectrumservice:{service.pk}"},
        )
        self.assertHttpStatus(response, 200)
        data = response.json()
        # Amplifiers carry light one way: A→Z lights the chain, Z→A never arrives.
        self.assertEqual(data["service"]["state"], "broken")
        self.assertIn(["device:%d" % self.amp2.pk, self.amp_in.pk], data["pins"])

    def test_no_scope(self):
        self.assertEqual(self.data(), {"scope": None})

    def test_site(self):
        data = self.data(site=self.site.pk)
        units = self.units(data)
        self.assertEqual(set(units), {"amp-1", "amp-2", "chassis-1", "chassis-2", "Slot 1: Card"})
        self.assertEqual(units["Slot 1: Card"]["parent"], f"device:{self.chassis1.pk}")
        self.assertEqual(units["amp-1"]["group"], f"rack:{self.rack.pk}")
        self.assertEqual(units["chassis-1"]["group"], f"vc:{self.vc.pk}")
        groups = {g["key"]: g for g in data["groups"]}
        self.assertEqual(groups[f"rack:{self.rack.pk}"]["parent"], f"location:{self.location.pk}")
        self.assertEqual(groups[f"vc:{self.vc.pk}"]["parent"], f"location:{self.location.pk}")
        self.assertEqual(groups[f"location:{self.location.pk}"]["parent"], f"site:{self.site.pk}")
        self.assertEqual(len(data["cables"]), 2)
        self.assertEqual({(c["type_value"], c["profile_value"]) for c in data["cables"]}, {("", "")})
        # The cable to the other site ends on amp-3, outside the scope.
        far = f"dcim.frontport:{self.port(self.amp3, 'IN').pk}"
        external = {x["key"]: x for x in data["external"]}
        self.assertEqual(external[far]["device"]["name"], "amp-3")
        self.assertEqual(external[far]["site"]["name"], "Far")
        components = {c["key"]: c for c in data["components"]}
        self.assertIn(f"dcim.frontport:{self.card.frontports.get().pk}", components)
        # Which way light crosses a port, so the page can lay devices out left to right.
        self.assertEqual(components[f"dcim.frontport:{self.port(self.amp1, 'OUT').pk}"]["flow"], "out")
        self.assertEqual(components[f"dcim.frontport:{self.port(self.amp2, 'IN').pk}"]["flow"], "in")

    def test_units_are_drawn_as_their_types(self):
        data = self.data(site=self.site.pk)
        units = self.units(data)
        amp_type = self.amp1.device_type
        self.assertEqual(units["amp-1"]["hardware_type"], f"device_type:{amp_type.pk}")
        self.assertEqual(units["Slot 1: Card"]["hardware_type"], f"module_type:{self.card.module_type_id}")
        # Each type in the scope once, as its Optical Internals tab draws it.
        types = {t["key"]: t for t in data["types"]}
        self.assertEqual(
            set(types),
            {f"device_type:{amp_type.pk}", f"device_type:{self.chassis1.device_type_id}", f"module_type:{self.card.module_type_id}"},
        )
        amp = types[f"device_type:{amp_type.pk}"]
        self.assertEqual([b["name"] for b in amp["blocks"]], ["AMP"])
        self.assertIn(f"port:dcim.frontport:{self.line_in.pk}", {e["key"] for e in amp["elements"]})
        self.assertIsNone(amp["layout"])
        # A component knows the element it is drawn as; a bay, the template it comes from.
        components = {c["key"]: c for c in data["components"]}
        self.assertEqual(
            components[f"dcim.frontport:{self.port(self.amp1, 'IN').pk}"]["element"], f"port:dcim.frontport:{self.line_in.pk}"
        )
        self.assertEqual(
            components[f"dcim.frontport:{self.card.frontports.get().pk}"]["element"], f"port:dcim.frontport:{self.card_line.pk}"
        )
        [bay] = [b for b in data["bays"] if b["unit"] == f"device:{self.chassis1.pk}"]
        self.assertEqual(bay["template"], self.slot.pk)
        self.assertEqual(bay["installed"], f"module:{self.card.pk}")

    def test_a_component_not_from_the_type_has_no_element(self):
        extra = FrontPort.objects.create(device=self.amp1, name="EXTRA", type="lc", positions=1)
        components = {c["key"]: c for c in self.data(site=self.site.pk)["components"]}
        self.assertIsNone(components[f"dcim.frontport:{extra.pk}"]["element"])

    def test_a_renamed_component_is_still_drawn_as_its_element(self):
        # Swapped names: the ports are still the ones NetBox created from each template.
        port_in, port_out = self.port(self.amp1, "IN"), self.port(self.amp1, "OUT")
        FrontPort.objects.filter(pk=port_in.pk).update(name="PORT-2")
        FrontPort.objects.filter(pk=port_out.pk).update(name="PORT-1")
        components = {c["key"]: c for c in self.data(site=self.site.pk)["components"]}
        self.assertEqual(components[f"dcim.frontport:{port_in.pk}"]["element"], f"port:dcim.frontport:{self.line_in.pk}")
        line_out = FrontPortTemplate.objects.get(device_type=self.amp1.device_type, name="OUT")
        self.assertEqual(components[f"dcim.frontport:{port_out.pk}"]["element"], f"port:dcim.frontport:{line_out.pk}")

    def test_the_saved_view_says_which_units_are_open(self):
        data = self.data(site=self.site.pk)
        self.assertIsNone(data["view"])
        self.assertEqual(data["expanded"], [])
        amp1 = f"device:{self.amp1.pk}"
        view = SiteDiagramLayout.objects.create(
            name="As built", site=self.site, positions={amp1: [40, 60, 90, True]}, expanded=[amp1]
        )
        data = self.data(site=self.site.pk)
        self.assertEqual(data["view"], {
            "id": view.pk, "name": "As built", "positions": {amp1: [40, 60, 90, True]}, "expanded": [amp1],
            "url": view.get_absolute_url(), "refiltered": False,
        })
        self.assertEqual(data["expanded"], [amp1])
        self.assertEqual([h["unit"] for h in data["hardware"]], [amp1])
        # Once the page says which units are open, it is those.
        data = self.data(site=self.site.pk, expand_set=1)
        self.assertEqual((data["expanded"], data["hardware"]), ([], []))
        # The view of another scope does not apply, nor of other filters.
        self.assertIsNone(self.data(rack=self.rack.pk)["view"])
        self.assertIsNone(self.data(site=self.site.pk, role=self.role.pk)["view"])
        self.assertEqual(self.data(site=self.site.pk, role=self.role.pk)["view_filters"], {"role": [str(self.role.pk)]})
        roles = SiteDiagramLayout.objects.create(name="Roles", site=self.site, filters={"role": [str(self.role.pk)]})
        self.assertEqual(self.data(site=self.site.pk, role=self.role.pk)["view"]["id"], roles.pk)
        self.assertEqual(self.data(site=self.site.pk)["view"]["id"], view.pk)

    def test_filters_apply_to_the_view_the_page_names(self):
        amp1 = f"device:{self.amp1.pk}"
        view = SiteDiagramLayout.objects.create(name="As built", site=self.site, positions={amp1: [40, 60, 0, False]})
        roles = SiteDiagramLayout.objects.create(name="Roles", site=self.site, filters={"role": [str(self.role.pk)]})
        # Named, it is the one opened whatever the filters, even those of another view.
        data = self.data(view=view.pk, site=self.site.pk, role=self.role.pk)
        self.assertEqual((data["view"]["id"], data["view"]["refiltered"]), (view.pk, True))
        self.assertEqual(data["view"]["positions"], {amp1: [40, 60, 0, False]})
        self.assertEqual(data["view_filters"], {"role": [str(self.role.pk)]})
        self.assertTrue(data["filtered"])
        data = self.data(view=roles.pk, site=self.site.pk)
        self.assertEqual((data["view"]["id"], data["view"]["refiltered"]), (roles.pk, True))
        # Its own address opens it as it was saved.
        data = self.client.get(roles.get_absolute_url().replace("/diagram/", "/diagram/data/")).json()
        self.assertEqual((data["view"]["id"], data["view"]["refiltered"]), (roles.pk, False))
        # Another scope's does not apply, nor one that is not there.
        self.assertIsNone(self.data(view=view.pk, rack=self.rack.pk)["view"])
        for gone in (999999, "x"):
            self.assertEqual(self.data(view=gone, site=self.site.pk)["view"]["id"], view.pk)
        # The page's picker and bar say so.
        response = self.client.get(
            reverse("plugins:netbox_dwdm:site_diagram"), {"view": view.pk, "site": self.site.pk, "role": self.role.pk}
        )
        self.assertEqual(response.context["form"]["view"].value(), str(view.pk))
        self.assertEqual(response.context["form"].summary(), ["View: As built", str(self.site), "1 filter"])

    def test_the_page_shows_the_view_it_matches(self):
        view = SiteDiagramLayout.objects.create(name="As built", site=self.site)
        response = self.client.get(reverse("plugins:netbox_dwdm:site_diagram"), {"site": self.site.pk, "view": 999})
        self.assertEqual(response.context["form"]["view"].value(), str(view.pk))
        response = self.client.get(reverse("plugins:netbox_dwdm:site_diagram"), {"site": self.site.pk, "role": self.role.pk})
        self.assertIsNone(response.context["form"]["view"].value())

    def test_the_bar_says_what_the_page_draws(self):
        # The scope and filters fold into the bar; with nothing chosen, they are open.
        response = self.client.get(reverse("plugins:netbox_dwdm:site_diagram"))
        self.assertEqual(response.context["form"].summary(), [])
        self.assertContains(response, 'id="dwdm-site-filters" class="card-body border-bottom"')
        response = self.client.get(reverse("plugins:netbox_dwdm:site_diagram"), {"site": self.site.pk, "role": self.role.pk, "status": ["active"]})
        self.assertEqual(response.context["form"].summary(), [str(self.site), "2 filters"])
        self.assertContains(response, 'id="dwdm-site-filters" class="card-body border-bottom d-none"')

    def test_the_narrowest_scope_wins(self):
        self.assertEqual(set(self.units(self.data(site=self.site.pk, rack=self.rack.pk))), {"amp-1", "amp-2"})
        vc = self.units(self.data(site=self.site.pk, virtual_chassis=self.vc.pk))
        self.assertEqual(set(vc), {"chassis-1", "chassis-2", "Slot 1: Card"})
        whole_site = set(self.units(self.data(site=self.site.pk)))
        self.assertEqual(set(self.units(self.data(location=self.location.pk))), whole_site)

    def test_filters_mark_what_passes(self):
        units = self.units(self.data(site=self.site.pk, role=self.role.pk))
        self.assertTrue(units["amp-1"]["match"])
        self.assertFalse(units["chassis-1"]["match"])
        self.assertFalse(units["Slot 1: Card"]["match"])  # a module has its device's role
        units = self.units(self.data(site=self.site.pk, device_type=self.amp1.device_type_id))
        self.assertFalse(units["chassis-1"]["match"])
        self.assertTrue(units["Slot 1: Card"]["match"])  # a device type filter does not apply to modules

    def test_an_expanded_unit_has_its_hardware(self):
        data = self.data(site=self.site.pk, expand=f"device:{self.amp1.pk}")
        [hardware] = data["hardware"]
        self.assertEqual(hardware["unit"], f"device:{self.amp1.pk}")
        pins = {p["name"]: p for p in hardware["pins"]}
        line_in = self.port(self.amp1, "IN")
        self.assertEqual(pins["IN"]["surface"], {"key": f"dcim.frontport:{line_in.pk}", "position": 1})
        self.assertEqual([b["name"] for b in hardware["blocks"]], ["AMP"])

    def test_port_mappings_within_the_scope(self):
        panel = Device.objects.create(
            name="panel", device_type=self.chassis1.device_type, site=self.site, role=self.role
        )
        rear = RearPort.objects.create(device=panel, name="R", type="mpo", positions=1)
        front = FrontPort.objects.create(device=panel, name="F", type="lc", positions=1)
        PortMapping.objects.create(device=panel, front_port=front, rear_port=rear)
        [mapping] = self.data(site=self.site.pk)["mappings"]
        self.assertEqual(mapping["front"], f"dcim.frontport:{front.pk}")
        self.assertEqual(mapping["rear"], f"dcim.rearport:{rear.pk}")

    def test_trace(self):
        url = reverse("plugins:netbox_dwdm:site_diagram_trace")
        out = self.port(self.amp1, "OUT")
        response = self.client.get(url, {"component": f"dcim.frontport:{out.pk}"})
        self.assertHttpStatus(response, 200)
        lanes = {(kind, pk) for kind, pk, _ in response.json()["lanes"]}
        self.assertIn(("dcim.frontport", self.port(self.amp2, "IN").pk), lanes)

        response = self.client.get(url, {"unit": f"device:{self.amp2.pk}", "pin": self.amp_in.pk})
        self.assertHttpStatus(response, 200)
        self.assertIn([f"device:{self.amp1.pk}", self.amp_in.pk], response.json()["pins"])

        self.assertHttpStatus(self.client.get(url, {"unit": f"module:{self.card.pk}", "pin": self.amp_in.pk}), 404)
        self.assertHttpStatus(self.client.get(url), 400)


    # The service viewer: the same fixture.

    def viewer_service(self):
        """A spectrum service from amp-2 through amp-3 to the card in chassis-1, amp-2 named last."""
        from netbox_dwdm.models import OpticalSpectrumService

        Device.objects.filter(pk=self.amp2.pk).update(name="zz-amp-2")
        Cable(a_terminations=[self.port(self.amp3, "OUT")], b_terminations=[self.card.frontports.get()]).save()
        self.add_permissions("netbox_dwdm.view_opticalspectrumservice")
        return OpticalSpectrumService.objects.create(
            name="OSS", frequency_start=191_000_000, frequency_end=192_000_000,
            z_to_a_frequency_start=195_000_000, z_to_a_frequency_end=196_000_000,  # the card's port is one fibre
            a_front_port=self.port(self.amp2, "IN"), z_front_port=self.card.frontports.get(),
        )

    def test_service_viewer_page(self):
        response = self.client.get(reverse("plugins:netbox_dwdm:service_viewer"))
        self.assertHttpStatus(response, 200)
        self.assertContains(response, "<title>Service viewer")
        self.assertContains(response, "Choose a service")
        config = response.context["config"]
        self.assertEqual(config["data_url"], reverse("plugins:netbox_dwdm:service_viewer_data"))
        self.assertIsNone(config["layouts_api"])  # a chain has no saved view
        self.add_permissions("netbox_dwdm.add_sitediagramlayout")
        config = self.client.get(reverse("plugins:netbox_dwdm:service_viewer")).context["config"]
        self.assertFalse(config["can"]["add_layout"])

    def test_service_viewer_draws_the_chain(self):
        service = self.viewer_service()
        response = self.client.get(reverse("plugins:netbox_dwdm:service_viewer_data"),
                                   {"opticalspectrumservice": service.pk})
        self.assertHttpStatus(response, 200)
        data = response.json()
        self.assertEqual(data["scope"]["name"], "OSS")
        # In the order the light goes, not by name; amp-1 and chassis-2 are not on its way.
        self.assertEqual(data["chain"], [f"device:{self.amp2.pk}", f"device:{self.amp3.pk}", f"device:{self.chassis1.pk}"])
        units = self.units(data)
        self.assertEqual({name for name, u in units.items() if u["match"]},
                         {"zz-amp-2", "amp-3", "chassis-1", "Slot 1: Card"})
        self.assertEqual(data["groups"], [])
        self.assertTrue(data["filtered"])
        # Its own cables only: amp-1's, into amp-2, is not.
        self.assertEqual(len(data["cables"]), 2)
        self.assertEqual(data["external"], [])
        # Every unit on its way drawn open, with its blocks and pins.
        self.assertEqual({h["unit"] for h in data["hardware"]}, {units[name]["key"] for name in (
            "zz-amp-2", "amp-3", "chassis-1", "Slot 1: Card")})

    def test_service_viewer_without_a_service(self):
        response = self.client.get(reverse("plugins:netbox_dwdm:service_viewer_data"))
        self.assertEqual(response.json(), {"scope": None})


class SiteDiagramPermissionsTest(TestCase):
    """What the user may not view is left out."""

    user_permissions = ("dcim.view_site",)

    def test_devices_the_user_may_not_view_are_left_out(self):
        manufacturer = Manufacturer.objects.create(name="Acme", slug="acme")
        site = Site.objects.create(name="Site", slug="site")
        device_type = DeviceType.objects.create(manufacturer=manufacturer, model="Box", slug="box")
        role = DeviceRole.objects.create(name="Role", slug="role")
        Device.objects.create(name="hidden", device_type=device_type, site=site, role=role)
        response = self.client.get(reverse("plugins:netbox_dwdm:site_diagram_data"), {"site": site.pk})
        self.assertHttpStatus(response, 200)
        self.assertEqual(response.json()["units"], [])

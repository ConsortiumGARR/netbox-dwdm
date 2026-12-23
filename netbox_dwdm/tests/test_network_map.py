from copy import deepcopy

from core.models import ObjectType
from dcim.models import (
    Cable,
    Device,
    DeviceRole,
    DeviceType,
    FrontPort,
    FrontPortTemplate,
    Interface,
    Manufacturer,
    Site,
)
from django.conf import settings
from django.test import override_settings
from django.urls import reverse
from users.models import ObjectPermission
from utilities.testing import TestCase

from netbox_dwdm.models import DeviceOrModuleTypeOpticalPin, OpticalBlock, OpticalSpectrumService

VIEW = ("dcim.view_site", "dcim.view_device", "dcim.view_cable", "netbox_dwdm.view_opticalspectrumservice")


def plugin_settings(**values):
    config = deepcopy(settings.PLUGINS_CONFIG)
    config.setdefault("netbox_dwdm", {}).update(values)
    return override_settings(PLUGINS_CONFIG=config)


class NetworkMapTest(TestCase):
    """
    Amplifiers at Milan and Rome, joined through a patch panel at Florence, which has no
    coordinates; a server at Turin, which has no optical hardware.
    """

    user_permissions = VIEW

    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="Acme", slug="acme")
        cls.role = DeviceRole.objects.create(name="Amplifier", slug="amplifier", color="009688")
        cls.milan = Site.objects.create(name="Milan", slug="milan", latitude="45.464200", longitude="9.190000")
        cls.rome = Site.objects.create(name="Rome", slug="rome", latitude="41.902800", longitude="12.496400")
        cls.florence = Site.objects.create(name="Florence", slug="florence")
        cls.turin = Site.objects.create(name="Turin", slug="turin", latitude="45.070300", longitude="7.686900")

        amp_type = DeviceType.objects.create(manufacturer=manufacturer, model="Amplifier", slug="amplifier")
        amp = OpticalBlock.objects.create(device_type=amp_type, name="AMP", block_type="amplifier")
        for name, direction in (("IN", "in"), ("OUT", "out")):
            DeviceOrModuleTypeOpticalPin.objects.create(
                device_type=amp_type, optical_block=amp, name=name, direction=direction, port_position=1,
                front_port_template=FrontPortTemplate.objects.create(
                    device_type=amp_type, name=name, type="lc", positions=1),
            )
        panel_type = DeviceType.objects.create(manufacturer=manufacturer, model="Panel", slug="panel")
        for name in ("1", "2", "3", "4"):
            FrontPortTemplate.objects.create(device_type=panel_type, name=name, type="lc", positions=1)
        server_type = DeviceType.objects.create(manufacturer=manufacturer, model="Server", slug="server")

        def device(name, device_type, site):
            return Device.objects.create(name=name, device_type=device_type, site=site, role=cls.role)

        cls.amp_milan = device("amp-milan", amp_type, cls.milan)
        cls.amp_rome = device("amp-rome", amp_type, cls.rome)
        cls.panel = device("panel-florence", panel_type, cls.florence)
        cls.server = device("server-turin", server_type, cls.turin)
        cls.fibre = cls.cable(cls.port(cls.amp_milan, "OUT"), cls.port(cls.amp_rome, "IN"), type="smf-os2",
                              length=600, length_unit="km")
        cls.service = OpticalSpectrumService.objects.create(
            name="OSS", frequency_start=193_000_000, frequency_end=193_100_000,
            a_front_port=cls.port(cls.amp_milan, "IN"), z_front_port=cls.port(cls.amp_rome, "OUT"),
        )

    @staticmethod
    def port(device, name):
        return FrontPort.objects.get(device=device, name=name)

    @staticmethod
    def cable(a, b, **kwargs):
        cable = Cable(a_terminations=[a], b_terminations=[b], **kwargs)
        cable.save()
        return cable

    def map(self, **params):
        response = self.client.get(reverse("plugins:netbox_dwdm:network_map"), params)
        self.assertHttpStatus(response, 200)
        return response.context["map"]

    def pairs(self, data):
        names = {s["id"]: s["name"] for s in data["sites"]}
        return {tuple(sorted(names[i] for i in line["sites"])): line for line in data["lines"]}

    def test_page(self):
        response = self.client.get(reverse("plugins:netbox_dwdm:network_map"))
        self.assertHttpStatus(response, 200)
        self.assertContains(response, "data-dwdm-network-map")
        self.assertContains(response, "vendor/leaflet/leaflet.js")
        self.assertContains(response, "Light up a service")

    def test_sites_with_optical_hardware(self):
        sites = {s["name"]: s for s in self.map()["sites"]}
        self.assertEqual(set(sites), {"Milan", "Rome"})  # no server room, no panel nothing is joined to
        self.assertEqual(sites["Milan"]["position"], [45.4642, 9.19])
        self.assertEqual([d["name"] for d in sites["Milan"]["devices"]], ["amp-milan"])
        self.assertEqual(sites["Milan"]["diagram_url"],
                         f"{reverse('plugins:netbox_dwdm:site_diagram')}?site={self.milan.pk}")

    def test_a_line_and_what_it_carries(self):
        data = self.map()
        (line,) = data["lines"]
        self.assertEqual(set(line["sites"]), {self.milan.pk, self.rome.pk})
        (cable,) = line["cables"]
        self.assertEqual((cable["a"], cable["b"]), ("amp-milan OUT", "amp-rome IN"))
        self.assertEqual((cable["length"], cable["status"]), ("600 km", ""))
        self.assertEqual([s["name"] for s in cable["services"]], ["OSS"])
        self.assertIsNone(data["service"])

    def test_cables_between_the_same_sites_are_one_line(self):
        self.cable(self.port(self.amp_rome, "OUT"), self.port(self.amp_milan, "IN"), status="planned")
        (line,) = self.map()["lines"]
        self.assertEqual(sorted(c["status"] for c in line["cables"]), ["", "Planned"])

    def test_a_patch_panel_joins_a_line_and_needs_coordinates(self):
        self.cable(self.port(self.amp_rome, "OUT"), self.port(self.panel, "1"))
        data = self.map()
        self.assertEqual(set(self.pairs(data)), {("Milan", "Rome"), ("Florence", "Rome")})
        florence = next(s for s in data["sites"] if s["name"] == "Florence")
        self.assertIsNone(florence["position"])
        self.assertEqual(florence["devices"], [])
        self.assertEqual(florence["place_url"], self.florence.get_absolute_url())
        self.add_permissions("dcim.change_site")
        florence = next(s for s in self.map()["sites"] if s["name"] == "Florence")
        self.assertIn(reverse("dcim:site_edit", args=[self.florence.pk]), florence["place_url"])

    def test_cables_that_are_not_optical_are_left_out(self):
        other = Device.objects.create(name="panel-turin", device_type=self.panel.device_type, site=self.turin, role=self.role)
        near = Device.objects.create(name="amp-milan-2", device_type=self.amp_milan.device_type, site=self.milan, role=self.role)
        self.cable(self.port(self.panel, "2"), self.port(other, "2"), type="cat6")
        a, b = (Interface.objects.create(device=d, name="eth0", type="1000base-t") for d in (self.server, self.panel))
        self.cable(a, b)
        self.cable(self.port(self.amp_milan, "IN"), self.port(near, "OUT"))  # inside a site
        self.assertEqual(set(self.pairs(self.map())), {("Milan", "Rome")})

    def test_a_service_lit_up(self):
        service = self.map(opticalspectrumservice=self.service.pk)["service"]
        self.assertEqual(service["name"], "OSS")
        self.assertEqual(service["cables"], [self.fibre.pk])
        self.assertEqual(set(service["sites"]), {self.milan.pk, self.rome.pk})
        self.assertIn(f"opticalspectrumservice={self.service.pk}", service["viewer_url"])

    def test_what_the_user_may_not_view_is_left_out(self):
        self.remove_permissions("netbox_dwdm.view_opticalspectrumservice")
        data = self.map(opticalspectrumservice=self.service.pk)
        self.assertIsNone(data["service"])
        self.assertEqual(data["lines"][0]["cables"][0]["services"], [])
        self.remove_permissions("dcim.view_cable")
        self.assertEqual(self.map()["lines"], [])
        self.remove_permissions("dcim.view_site")
        self.assertEqual(self.map()["sites"], [])

    def test_a_line_needs_both_its_sites(self):
        self.remove_permissions("dcim.view_site")
        permission = ObjectPermission.objects.create(name="Milan only", actions=["view"], constraints={"slug": "milan"})
        permission.object_types.add(ObjectType.objects.get_for_model(Site))
        permission.users.add(self.user)
        data = self.map()
        self.assertEqual([s["name"] for s in data["sites"]], ["Milan"])
        self.assertEqual(data["lines"], [])

    def test_names_are_escaped_in_the_page(self):
        Site.objects.filter(pk=self.milan.pk).update(name="</script><script>alert(1)</script>")
        self.assertNotContains(self.client.get(reverse("plugins:netbox_dwdm:network_map")), "<script>alert(1)")

    def test_background(self):
        self.assertIn("openstreetmap.org", self.map()["tiles"]["url"])
        with plugin_settings(map_tile_url="https://tiles.example.org/{z}/{x}/{y}.png", map_tile_attribution="Us"):
            self.assertEqual(self.map()["tiles"],
                             {"url": "https://tiles.example.org/{z}/{x}/{y}.png", "attribution": "Us"})
        with plugin_settings(map_tile_url="https://tiles.example.org/{z}/{x}/{y}.png"):
            self.assertEqual(self.map()["tiles"]["attribution"], "")  # not OpenStreetMap's
        with plugin_settings(map_tile_url=None):
            self.assertIsNone(self.map()["tiles"])

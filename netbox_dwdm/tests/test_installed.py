"""
Installed pins (docs/design/spectrum-claims.md §3.1): kept by the database and the plugin's
signals, refused at commit when a unit's rows do not match its type.

A test that expects the check at commit to refuse runs SET CONSTRAINTS ALL IMMEDIATE inside a
savepoint (Django's TestCase runs it itself after every test, so every other test is checked too),
then puts things right.
"""

from dcim.models import (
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
    RearPort,
    Site,
)
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase

from netbox_dwdm.middleware import refusal
from netbox_dwdm.models import DeviceOrModuleOpticalPin, DeviceOrModuleTypeOpticalPin, OpticalBlock

Pins = DeviceOrModuleOpticalPin.objects


def at_commit():
    """
    Run the checks deferred to commit now, inside a savepoint, then defer them again.

    PostgreSQL saves the constraint mode in a savepoint at the first SET CONSTRAINTS run in it, and
    the test case's savepoint restores what it saved: so the first SET CONSTRAINTS at the test's
    level must find the mode untouched, or the next test starts with checks that do not wait.
    """
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


class InstalledPinsTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manufacturer = Manufacturer.objects.create(name="Acme", slug="acme")
        cls.site = Site.objects.create(name="Site", slug="site")
        cls.role = DeviceRole.objects.create(name="Optical", slug="optical")

        # A chassis: an amplifier on its faceplate (LINE-IN, LINE-OUT), a BiDi optic on SC-1 and a
        # monitor port with 2 positions, a slot facing its cards on connector BP1.
        cls.chassis = DeviceType.objects.create(manufacturer=cls.manufacturer, model="Chassis", slug="chassis")
        ports = {
            name: FrontPortTemplate.objects.create(device_type=cls.chassis, name=name, type="lc", positions=positions)
            for name, positions in (("LINE-IN", 1), ("LINE-OUT", 1), ("SC-1", 1), ("MON", 2))
        }
        cls.slot = ModuleBayTemplate.objects.create(device_type=cls.chassis, name="Slot 1", position="1")
        amp = OpticalBlock.objects.create(device_type=cls.chassis, name="AMP", block_type="amplifier")
        cls.amp_in = cls.type_pin(cls.chassis, amp, "IN", "in", front_port_template=ports["LINE-IN"], port_position=1)
        cls.type_pin(cls.chassis, amp, "OUT", "out", front_port_template=ports["LINE-OUT"], port_position=1)
        cls.type_pin(cls.chassis, None, "LINE", "bidi", front_port_template=ports["SC-1"], port_position=1)
        cls.type_pin(cls.chassis, None, "S1-OUT", "out", module_bay_template=cls.slot, connector="BP1")

        # A card: a front port {module}/A, an interface {module}/eth with a grey optic, and a pin on BP1.
        cls.card = ModuleType.objects.create(manufacturer=cls.manufacturer, model="Card")
        cls.card_port = FrontPortTemplate.objects.create(module_type=cls.card, name="{module}/A", type="lc", positions=1)
        eth = InterfaceTemplate.objects.create(module_type=cls.card, name="{module}/eth", type="10gbase-x-sfpp")
        cls.type_pin(cls.card, None, "RX", "in", interface_template=eth)
        cls.type_pin(cls.card, None, "TX", "out", interface_template=eth)
        cls.type_pin(cls.card, None, "BP1-IN", "in", connector="BP1")
        cls.type_pin(cls.card, None, "A-OUT", "out", front_port_template=cls.card_port, port_position=1)

        cls.device = Device.objects.create(name="chassis-1", device_type=cls.chassis, site=cls.site, role=cls.role)
        cls.bay = ModuleBay.objects.get(device=cls.device, name="Slot 1")
        cls.module = Module.objects.create(device=cls.device, module_bay=cls.bay, module_type=cls.card)

    @staticmethod
    def type_pin(hardware_type, block, name, direction, **kwargs):
        field = "device_type" if isinstance(hardware_type, DeviceType) else "module_type"
        pin = DeviceOrModuleTypeOpticalPin(
            **{field: hardware_type}, optical_block=block, name=name, direction=direction, **kwargs
        )
        pin.full_clean()
        pin.save()
        return pin

    def row(self, **where):
        return Pins.get(**where)


class CreatingUnitsTest(InstalledPinsTestCase):
    def test_every_port_position_has_its_fibres(self):
        mon = FrontPort.objects.get(device=self.device, name="MON")
        self.assertEqual(
            sorted(Pins.filter(front_port=mon).values_list("position", "direction")),
            [(1, "in"), (1, "out"), (2, "in"), (2, "out")],
        )

    def test_a_pin_of_the_type_is_its_port_fibre(self):
        line_in = FrontPort.objects.get(device=self.device, name="LINE-IN")
        row = self.row(front_port=line_in, direction="in")
        self.assertEqual(row.pin, self.amp_in)
        self.assertEqual(row.device, self.device)
        self.assertIsNone(row.module)
        self.assertEqual(self.row(front_port=line_in, direction="out").pin, None)

    def test_a_bidi_pin_makes_its_position_one_fibre(self):
        sc = FrontPort.objects.get(device=self.device, name="SC-1")
        self.assertEqual(list(Pins.filter(front_port=sc).values_list("direction", "pin__name")), [("bidi", "LINE")])

    def test_a_chassis_pin_faces_the_bay_and_a_card_pin_is_on_the_card(self):
        self.assertEqual(self.row(device=self.device, pin__name="S1-OUT").module_bay, self.bay)
        self.assertEqual(self.row(module=self.module, pin__name="BP1-IN").module_bay, None)

    def test_a_card_in_a_bay_has_its_pins_where_its_templates_resolve(self):
        port = FrontPort.objects.get(module=self.module, name="1/A")
        self.assertEqual(self.row(front_port=port, direction="out").module, self.module)
        eth = Interface.objects.get(module=self.module, name="1/eth")
        self.assertEqual(
            sorted(Pins.filter(interface=eth).values_list("pin__name", "direction")),
            [("RX", "in"), ("TX", "out")],
        )

    def test_the_whole_thing_passes_the_check(self):
        at_commit()

    def test_a_patch_panel_without_pins_has_fibres_only(self):
        panel_type = DeviceType.objects.create(manufacturer=self.manufacturer, model="Panel", slug="panel")
        FrontPortTemplate.objects.create(device_type=panel_type, name="F1", type="lc", positions=3)
        panel = Device.objects.create(name="panel-1", device_type=panel_type, site=self.site, role=self.role)
        rear = RearPort.objects.create(device=panel, name="R1", type="mpo", positions=3)
        self.assertEqual(Pins.filter(front_port__device=panel).count(), 6)
        self.assertEqual(Pins.filter(rear_port=rear).count(), 6)
        self.assertFalse(Pins.filter(device=panel, pin__isnull=False).exists())
        at_commit()


class ChangingUnitsTest(InstalledPinsTestCase):
    def test_more_positions_more_fibres(self):
        mon = FrontPort.objects.get(device=self.device, name="MON")
        mon.positions = 3
        mon.save()
        self.assertEqual(Pins.filter(front_port=mon).count(), 6)
        mon.positions = 1
        mon.save()
        self.assertEqual(Pins.filter(front_port=mon).count(), 2)
        at_commit()

    def test_a_module_adopting_a_port_takes_its_fibres_and_its_pin(self):
        slot2 = ModuleBayTemplate.objects.create(device_type=self.chassis, name="Slot 2", position="2")
        bay2 = ModuleBay.objects.create(device=self.device, name="Slot 2", position="2")
        FrontPort.objects.create(device=self.device, name="2/A", type="lc", positions=1)
        adopting = Module(device=self.device, module_bay=bay2, module_type=self.card)
        adopting._adopt_components = True
        adopting.save()
        port = FrontPort.objects.get(name="2/A", device=self.device)
        self.assertEqual(port.module, adopting)
        row = self.row(front_port=port, direction="out")
        self.assertEqual((row.module, row.device, row.pin.name), (adopting, None, "A-OUT"))
        self.assertTrue(slot2.pk)

    def test_removing_the_unit_removes_its_rows(self):
        module_id = self.module.pk
        self.module.delete()
        self.assertFalse(Pins.filter(module_id=module_id).exists())
        device_id = self.device.pk
        self.device.delete()
        self.assertFalse(Pins.filter(device_id=device_id).exists())
        at_commit()

    def test_removing_a_component_that_carries_a_pin_of_the_type_is_refused(self):
        FrontPort.objects.get(device=self.device, name="LINE-IN").delete()
        with self.assertRaises(DatabaseError) as caught:
            at_commit()
        self.assertIn("Missing: IN", refusal(caught.exception))
        self.assertIn("chassis-1", refusal(caught.exception))
        FrontPort.objects.create(device=self.device, name="LINE-IN", type="lc", positions=1)  # put it back

    def test_rows_tampered_with_are_refused(self):
        line_in = FrontPort.objects.get(device=self.device, name="LINE-IN")
        Pins.filter(front_port=line_in, direction="in").update(pin=None)
        with self.assertRaises(DatabaseError):
            at_commit()
        Pins.filter(front_port=line_in, direction="in").update(pin=self.amp_in)
        Pins.filter(front_port=line_in, direction="out").delete()
        with self.assertRaises(DatabaseError) as caught:
            at_commit()
        self.assertIn("LINE-IN #1", refusal(caught.exception))
        Pins.create(device=self.device, front_port=line_in, position=1, direction="out")


class ChangingTypesTest(InstalledPinsTestCase):
    def test_a_new_pin_of_the_type_is_installed_on_every_unit(self):
        other = Device.objects.create(name="chassis-2", device_type=self.chassis, site=self.site, role=self.role)
        mon = FrontPortTemplate.objects.get(device_type=self.chassis, name="MON")
        self.type_pin(self.chassis, None, "MON-1", "out", front_port_template=mon, port_position=2)
        for unit in (self.device, other):
            port = FrontPort.objects.get(device=unit, name="MON")
            self.assertEqual(self.row(front_port=port, position=2, direction="out").pin.name, "MON-1")
        voa = OpticalBlock.objects.create(device_type=self.chassis, name="VOA", block_type="voa")
        self.type_pin(self.chassis, voa, "IN", "in")
        self.assertEqual(Pins.filter(pin__optical_block=voa).count(), 2)
        at_commit()

    def test_a_pin_moved_moves_on_every_unit(self):
        mon = FrontPortTemplate.objects.get(device_type=self.chassis, name="MON")
        self.amp_in.front_port_template, self.amp_in.port_position = mon, 2
        self.amp_in.full_clean()
        self.amp_in.save()
        port = FrontPort.objects.get(device=self.device, name="MON")
        self.assertEqual(self.row(front_port=port, position=2, direction="in").pin, self.amp_in)
        line_in = FrontPort.objects.get(device=self.device, name="LINE-IN")
        self.assertIsNone(self.row(front_port=line_in, direction="in").pin)
        at_commit()

    def test_a_pin_removed_leaves_the_fibres_of_its_port(self):
        DeviceOrModuleTypeOpticalPin.objects.get(device_type=self.chassis, name="LINE").delete()
        sc = FrontPort.objects.get(device=self.device, name="SC-1")
        self.assertEqual(sorted(Pins.filter(front_port=sc).values_list("direction", flat=True)), ["in", "out"])
        at_commit()

    def test_a_unit_whose_component_was_renamed_refuses_the_change(self):
        FrontPort.objects.filter(device=self.device, name="MON").update(name="MONITOR")
        mon = FrontPortTemplate.objects.get(device_type=self.chassis, name="MON")
        with self.assertRaisesMessage(ValidationError, "chassis-1"):
            self.type_pin(self.chassis, None, "MON-1", "out", front_port_template=mon, port_position=1)

    def test_editing_a_pin_elsewhere_leaves_renamed_components_alone(self):
        FrontPort.objects.filter(device=self.device, name="LINE-IN").update(name="IN-RENAMED")
        self.amp_in.description = "edited"
        self.amp_in.full_clean()
        self.amp_in.save()
        port = FrontPort.objects.get(device=self.device, name="IN-RENAMED")
        self.assertEqual(self.row(front_port=port, direction="in").pin, self.amp_in)
        at_commit()

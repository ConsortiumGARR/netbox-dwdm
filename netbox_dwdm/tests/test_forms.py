from django.test import TestCase

from netbox_dwdm.forms import OpticalBlockForm
from netbox_dwdm.models import OpticalBlock

from .fixtures import make_hardware_types


class OpticalBlockFormTest(TestCase):
    """Adding a block creates its optical pins: the type gives the shape, the counts fill it in."""

    @classmethod
    def setUpTestData(cls):
        _, _, cls.card, _, _ = make_hardware_types()

    def add(self, block_type, grid="", name="B", **counts):
        data = {"module_type": self.card.pk, "name": name, "block_type": block_type, "grid": grid, **counts}
        form = OpticalBlockForm(data=data)
        return form, (form.save() if form.is_valid() else None)

    def pins(self, block):
        return sorted((pin.direction, pin.name) for pin in block.pins.all())

    def test_one_by_one_block_gets_in_and_out(self):
        _, amp = self.add("amplifier")
        self.assertEqual(self.pins(amp), [("in", "IN"), ("out", "OUT")])

    def test_demux_gets_one_in_and_the_outputs_asked(self):
        _, demux = self.add("demux", outputs=3)
        self.assertEqual(self.pins(demux), [("in", "IN"), ("out", "OUT1"), ("out", "OUT2"), ("out", "OUT3")])

    def test_wss_gets_the_pins_asked(self):
        _, wss = self.add("wss", grid="itu-flex", outputs=20)
        self.assertEqual(wss.pins.filter(direction="out").count(), 20)
        self.assertFalse(wss.pins.filter(direction="in").exists())  # left empty: no in pins
        _, wss2 = self.add("wss", grid="itu-flex", name="B2", inputs=1, outputs=2)
        self.assertEqual(self.pins(wss2), [("in", "IN"), ("out", "OUT1"), ("out", "OUT2")])

    def test_counts_must_fit_the_shape(self):
        form, _ = self.add("amplifier", outputs=2)
        self.assertIn("outputs", form.errors)
        form, _ = self.add("mux", outputs=2)
        self.assertIn("outputs", form.errors)
        form, _ = self.add("circulator", inputs=1)
        self.assertIn("inputs", form.errors)
        self.assertFalse(OpticalBlock.objects.exists())

    def test_counts_are_only_asked_when_adding(self):
        _, amp = self.add("amplifier")
        form = OpticalBlockForm(instance=amp)
        self.assertNotIn("inputs", form.fields)
        self.assertNotIn("outputs", form.fields)

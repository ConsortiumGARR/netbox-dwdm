from django.test import SimpleTestCase

from netbox_dwdm import g709


class PayloadTest(SimpleTestCase):
    def test_client_signals(self):
        self.assertEqual(g709.payload_odu("100ge"), "ODU4")
        self.assertEqual(g709.payload_odu("10ge"), "ODU2e")
        self.assertEqual(g709.payload_odu("400ge"), g709.ODUFLEX)
        self.assertEqual(g709.payload_odu("otu4"), "ODU4")

    def test_line_signals(self):
        self.assertEqual(g709.payload_odu("otuc2"), "ODUC2")
        self.assertEqual(g709.payload_odu("otuc16"), "ODUC16")

    def test_unknown_signal(self):
        self.assertIsNone(g709.payload_odu("carrier-pigeon"))


class TributarySlotsTest(SimpleTestCase):
    """Every tributary slot is 1.25G (docs/design/tributary-slots.md)."""

    def test_odu4_has_80_slots(self):
        self.assertEqual(g709.tributary_slots("ODU4"), 80)
        self.assertEqual(g709.line_slots("otu4"), 80)
        self.assertEqual(g709.step("otu4"), 1)

    def test_oducn_has_80n_slots_in_fours(self):
        self.assertEqual(g709.tributary_slots("ODUC2"), 160)
        self.assertEqual(g709.line_slots("otuc4"), 320)
        self.assertEqual(g709.step("otuc4"), 4)
        self.assertTrue(g709.in_steps(range(5, 13), "otuc4"))
        self.assertFalse(g709.in_steps(range(3, 11), "otuc4"))  # G.709's 5G slots are 1-4, 5-8…
        self.assertTrue(g709.in_steps([3], "otu4"))

    def test_lower_order_odus_are_not_multiplexed(self):
        self.assertIsNone(g709.tributary_slots("ODU2e"))
        self.assertIsNone(g709.line_slots("100ge"))
        self.assertIsNone(g709.step("100ge"))

    def test_slots_needed(self):
        self.assertEqual(g709.slots_needed("ODU2e", "ODU4"), 8)
        self.assertEqual(g709.slots_needed("ODU3", "ODU4"), 31)
        self.assertEqual(g709.slots_needed("ODU4", "ODUC2"), 80)
        self.assertEqual(g709.slots_needed("ODU2", "ODUC4"), 8)
        self.assertEqual(g709.slots_needed("ODU3", "ODUC4"), 32)  # eight 5G slots
        self.assertEqual(g709.slots_needed("ODU0", "ODUC1"), 4)  # one 5G slot

    def test_oduflex_is_sized_by_its_client_in_an_oducn(self):
        self.assertIsNone(g709.slots_needed(g709.ODUFLEX, "ODUC4"))
        self.assertEqual(g709.slots_needed(g709.ODUFLEX, "ODUC4", "400ge"), 320)
        self.assertEqual(g709.slots_needed(g709.ODUFLEX, "ODUC2", "25ge"), 20)
        self.assertIsNone(g709.slots_needed(g709.ODUFLEX, "ODU4", "25ge"))

    def test_a_clients_own_slots(self):
        self.assertEqual(g709.client_slots("100ge"), 80)
        self.assertEqual(g709.client_slots("400ge"), 320)
        self.assertEqual(g709.client_slots("10ge"), 8)
        self.assertEqual(g709.client_slots("otu4"), 80)
        self.assertEqual(g709.client_slots("otuc2"), 160)

    def test_rate(self):
        self.assertEqual(g709.rate(80), "100G")
        self.assertEqual(g709.rate(31), "38.75G")


class CarriedTest(SimpleTestCase):
    def test_a_client_in_the_lines_own_odu_takes_the_whole_line(self):
        self.assertEqual(g709.carried("100ge", "otu4"), g709.WHOLE)
        self.assertEqual(g709.carried("otu4", "otu4"), g709.WHOLE)
        self.assertEqual(g709.carried("400ge", "400ge"), g709.WHOLE)
        self.assertEqual(g709.clients_in("100ge", "otu4"), 1)

    def test_tributary_slots_of_the_line(self):
        self.assertEqual(g709.carried("100ge", "otuc2"), 80)
        self.assertEqual(g709.carried("10ge", "otu4"), 8)
        self.assertEqual(g709.carried("10ge", "otuc2"), 8)
        self.assertEqual(g709.carried("400ge", "otuc4"), 320)
        self.assertEqual(g709.clients_in("100ge", "otuc2"), 2)
        self.assertEqual(g709.clients_in("10ge", "otu4"), 10)
        self.assertEqual(g709.clients_in("100ge", "otuc1"), 1)

    def test_what_a_line_cannot_carry(self):
        self.assertIsNone(g709.carried("100ge", "400ge"))  # a 400ZR line carries Ethernet, no ODUs
        self.assertIsNone(g709.carried("25ge", "400ge"))
        self.assertEqual(g709.carried("400ge", "otuc2"), 320)  # it takes 320 slots, and the line has 160
        self.assertEqual(g709.clients_in("400ge", "otuc2"), 0)


class DescribeTest(SimpleTestCase):
    def test_describe(self):
        self.assertEqual(g709.describe("100ge"), "carried in ODU4")
        self.assertEqual(g709.describe("otu4"), "carries ODU4: 100G, 80 tributary slots of 1.25G")
        self.assertEqual(g709.describe("otuc2"), "carries ODUC2: 200G, 160 tributary slots of 1.25G, in fours")
        self.assertEqual(g709.describe("otu2"), "carries ODU2")

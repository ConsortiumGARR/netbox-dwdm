from types import SimpleNamespace

from dcim.choices import InterfaceTypeChoices
from django.test import SimpleTestCase
from utilities.choices import unpack_grouped_choices

from netbox_dwdm import g709
from netbox_dwdm.choices import SignalChoices, signal_of_type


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
        # G.709 Table 7-9: 154 slots of 5G for an 800GE, not eight times a 100GE's 20.
        self.assertEqual(g709.slots_needed(g709.ODUFLEX, "ODUC8", "800ge"), 154 * 4)

    def test_a_clients_own_slots(self):
        self.assertEqual(g709.client_slots("100ge"), 80)
        self.assertEqual(g709.client_slots("400ge"), 320)
        self.assertEqual(g709.client_slots("800ge"), 616)
        self.assertIsNone(g709.client_slots("1600ge"))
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


    def test_800ge(self):
        self.assertEqual(g709.carried("800ge", "800ge"), g709.WHOLE)
        self.assertEqual(g709.clients_in("800ge", "otuc8"), 1)
        self.assertEqual(g709.clients_in("800ge", "otuc16"), 2)
        self.assertEqual(g709.clients_in("800ge", "otuc7"), 0)

    def test_1_6te_is_carried_by_no_odu(self):
        """G.709 has no mapping for it (Amendment 4, 07/2025): whole on a 1.6TE line, on no other."""
        self.assertEqual(g709.carried("1600ge", "1600ge"), g709.WHOLE)
        self.assertIsNone(g709.carried("1600ge", "otuc16"))
        self.assertIsNone(g709.carried("800ge", "1600ge"))
        self.assertEqual(g709.clients_in("1600ge", "otuc16"), 0)

    def test_no_signal(self):
        self.assertIsNone(g709.carried("", ""))


class SignalChoicesTest(SimpleTestCase):
    def test_every_signal_is_described(self):
        for signal in SignalChoices.values():
            with self.subTest(signal=signal):
                self.assertTrue(g709.describe(signal))
                self.assertEqual(g709.carried(signal, signal), g709.WHOLE)


class DescribeTest(SimpleTestCase):
    def test_describe(self):
        self.assertEqual(g709.describe("100ge"), "carried in ODU4")
        self.assertEqual(g709.describe("otu4"), "carries ODU4: 100G, 80 tributary slots of 1.25G")
        self.assertEqual(g709.describe("otuc2"), "carries ODUC2: 200G, 160 tributary slots of 1.25G, in fours")
        self.assertEqual(g709.describe("otu2"), "carries ODU2")
        self.assertEqual(g709.describe("800ge"), "carried in ODUflex")
        self.assertEqual(g709.describe("1600ge"), "no mapping in G.709 yet")


class SignalOfTypeTest(SimpleTestCase):
    def signal(self, type, mgmt_only=False, channels=None):
        return signal_of_type(SimpleNamespace(type=type, mgmt_only=mgmt_only, channels=channels))

    def test_the_speed_in_the_type(self):
        for type, signal in (
            ("1000base-lx", "1ge"), ("10gbase-x-sfpp", "10ge"), ("25gbase-sr", "25ge"), ("40gbase-lr4", "40ge"),
            ("100gbase-lr4", "100ge"), ("100gbase-x-qsfp28", "100ge"), ("200gbase-fr4", "200ge"), ("400gbase-sr4", "400ge"),
            ("800gbase-x-osfp", "800ge"), ("1.6tbase-dr8", "1600ge"),
        ):
            self.assertEqual(self.signal(type), signal, type)

    def test_every_ethernet_type_of_netbox_has_its_speed(self):
        """Each of NetBox's Ethernet types gives a signal, but the speeds no signal has."""
        for type, _label in unpack_grouped_choices(InterfaceTypeChoices.CHOICES):
            if "base-" in type and not type.startswith(("100base-", "2.5gbase-", "5gbase-", "50gbase-")):
                self.assertIsNotNone(self.signal(type), type)

    def test_no_signal(self):
        for type in ("other", "channel", "lag", "virtual", "100base-tx", "2.5gbase-t", "50gbase-sr", "32gfc-sfp28", "10g-epon", "", None):
            self.assertIsNone(self.signal(type), type)
        self.assertIsNone(self.signal("1000base-t", mgmt_only=True))
        self.assertIsNone(self.signal("400gbase-dr4", channels=4))  # how it is split, its type does not say

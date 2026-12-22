from django.core.exceptions import ValidationError
from django.test import TestCase

from netbox_dwdm.models import (
    OpticalDigitalService,
    OpticalSpectrumService,
    OpticalTransportSignal,
)
from netbox_dwdm.services import state_of

from .fixtures import line_service, make_line


def valid(obj):
    obj.full_clean()
    obj.save()
    return obj


class ServicesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.line = make_line()
        line = cls.line
        cls.spectrum = line_service(line, "OSS-1", (193_000_000, 193_200_000))
        cls.signal = OpticalTransportSignal.objects.create(
            name="OTS-1", central_frequency=193_100_000, mode=line["mode"], spectrum_service=cls.spectrum,
            a_interface=line["ta_line"], z_interface=line["tb_line"],
        )
        cls.service = OpticalDigitalService.objects.create(
            name="ODS-1", signal="100ge", a_interface=line["ta_c1"], z_interface=line["tb_c1"]
        )

    def test_everything_is_complete_on_a_whole_line(self):
        for obj in (self.spectrum, self.signal, self.service):
            state = state_of(obj)
            self.assertTrue(state.complete, f"{obj}: {state.issues}")
        names = [d.name for d in state_of(self.spectrum).devices]
        self.assertEqual(names, ["roadm-a", "roadm-b"])

    def test_a_cut_span_breaks_them(self):
        self.line["span"].delete()
        for obj in (self.spectrum, self.signal, self.service):
            state = state_of(obj)
            self.assertFalse(state.complete, str(obj))
            self.assertTrue(state.issues)

    def test_a_service_names_its_platforms(self):
        self.assertEqual(state_of(self.spectrum).platforms, [self.line["platform"]])

    def test_a_service_runs_between_two_ends(self):
        service = OpticalSpectrumService(
            name="OSS-2", frequency_start=193_000_000, frequency_end=193_200_000,
            a_front_port=self.line["add"], z_front_port=self.line["add"],
        )
        with self.assertRaisesMessage(ValidationError, "two different add/drop ports"):
            service.full_clean()

    def test_a_transport_signal_fits_its_spectrum_and_transceivers(self):
        signal = OpticalTransportSignal(
            name="OTS-2", central_frequency=193_187_500, mode=self.line["mode"], spectrum_service=self.spectrum,
            a_interface=self.line["ta_line"], z_interface=self.line["tb_line"],
        )
        with self.assertRaisesMessage(ValidationError, "does not fit"):
            signal.full_clean()  # 193.1875 THz ± 25 GHz goes past 193.2 THz
        signal.central_frequency = 193_052_000
        with self.assertRaisesMessage(ValidationError, "flexible grid"):
            signal.full_clean()  # a flex-grid laser: 193.1 THz + n × 6.25 GHz
        signal.central_frequency = 193_050_000
        valid(signal)
        signal.a_interface = self.line["ta_c1"]  # behind it, a client optic with no such mode
        with self.assertRaisesMessage(ValidationError, "no mode like"):
            signal.full_clean()

    def test_ends_need_a_transceiver(self):
        roadm_interface = self.line["roadm_a"].interfaces.create(name="mgmt", type="1000base-t")
        service = OpticalDigitalService(
            name="ODS-2", signal="100ge", a_interface=roadm_interface, z_interface=self.line["tb_c1"]
        )
        with self.assertRaisesMessage(ValidationError, "has no transceiver"):
            service.full_clean()

    def test_transport_signals_are_worked_out(self):
        self.assertEqual(list(self.service.transport_signals), [self.signal])
        self.assertEqual(list(self.signal.digital_services), [self.service])

    def test_the_signal_comes_from_the_transceivers(self):
        service = OpticalDigitalService(name="ODS-2", a_interface=self.line["ta_c1"], z_interface=self.line["tb_c1"])
        service.full_clean()
        self.assertEqual(service.signal, "100ge")  # the one client signal both ends have

    def test_a_band_cannot_shrink_under_a_carrier(self):
        from django.db import DatabaseError, transaction

        from netbox_dwdm.middleware import refusal

        self.spectrum.frequency_start, self.spectrum.frequency_end = 193_000_000, 193_100_000
        with self.assertRaisesMessage(ValidationError, "carriers of transport signal OTS-1 do not fit"):
            self.spectrum.full_clean()  # 193.1 THz ± 25 GHz no longer fits
        with self.assertRaises(DatabaseError) as caught, transaction.atomic():
            self.spectrum.save()
        self.assertIn("do not fit in the new band of OSS-1", refusal(caught.exception))
        self.spectrum.frequency_start, self.spectrum.frequency_end = 193_050_000, 193_200_000
        valid(self.spectrum)  # still around the carrier

from netbox.search import SearchIndex

from . import models


class OpticalBlockIndex(SearchIndex):
    model = models.OpticalBlock
    fields = (("name", 100), ("description", 500))
    display_attrs = ("device_type", "module_type", "block_type", "description")


class DeviceOrModuleTypeOpticalPinIndex(SearchIndex):
    model = models.DeviceOrModuleTypeOpticalPin
    fields = (("name", 100), ("connector", 300), ("description", 500))
    display_attrs = ("device_type", "module_type", "optical_block", "direction", "description")


class TransceiverModeIndex(SearchIndex):
    model = models.TransceiverMode
    fields = (("name", 100), ("description", 500))
    display_attrs = ("transceiver", "signal", "description")


class OduBlockIndex(SearchIndex):
    model = models.OduBlock
    fields = (("name", 100), ("description", 500))
    display_attrs = ("device_type", "module_type", "kind", "client_signal", "description")


# Loaded by NetBox from the plugin's `search.indexes`.
class OpticalSpectrumServiceIndex(SearchIndex):
    model = models.OpticalSpectrumService
    fields = (("name", 100), ("description", 500))
    display_attrs = ("frequency_start", "frequency_end", "description")


class OpticalTransportSignalIndex(SearchIndex):
    model = models.OpticalTransportSignal
    fields = (("name", 100), ("description", 500))
    display_attrs = ("spectrum_service", "mode", "central_frequency", "description")


class OpticalDigitalServiceIndex(SearchIndex):
    model = models.OpticalDigitalService
    fields = (("name", 100), ("description", 500))
    display_attrs = ("signal", "a_interface", "z_interface", "description")


indexes = [
    OpticalBlockIndex, DeviceOrModuleTypeOpticalPinIndex, TransceiverModeIndex, OduBlockIndex,
    OpticalSpectrumServiceIndex, OpticalTransportSignalIndex, OpticalDigitalServiceIndex,
]

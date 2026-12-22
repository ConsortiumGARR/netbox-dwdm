import django_tables2 as tables
from netbox.tables import NetBoxTable, columns

from . import models
from .units import mhz_to_thz


def hardware_type_column(accessor="hardware_type"):
    """One column for the device type or module type an object belongs to."""
    return tables.Column(accessor=accessor, verbose_name="Hardware type", linkify=True, orderable=False)


class THzColumn(tables.Column):
    """A frequency stored in MHz, shown (and exported) in THz."""

    def render(self, value):
        return mhz_to_thz(value)

    def value(self, value):
        return mhz_to_thz(value)


class SlotsColumn(tables.Column):
    """Tributary slots as runs with their rate, `1-80 (100G)`, or "whole"; exported as the import form takes them, `1-80`."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, orderable=False, empty_values=(), **kwargs)

    def render(self, value):
        return models.slots_label(value)

    def value(self, value):
        return models.slot_runs(value)


class OpticalBlockTable(NetBoxTable):
    name = tables.Column(linkify=True)
    hardware_type = hardware_type_column()
    block_type = columns.ChoiceFieldColumn(verbose_name="Type")
    grid = columns.ChoiceFieldColumn()
    tags = columns.TagColumn(url_name="plugins:netbox_dwdm:opticalblock_list")

    class Meta(NetBoxTable.Meta):
        model = models.OpticalBlock
        fields = ("pk", "id", "name", "hardware_type", "block_type", "grid", "description", "tags")
        default_columns = ("pk", "name", "hardware_type", "block_type", "grid", "description")


class DeviceOrModuleTypeOpticalPinTable(NetBoxTable):
    name = tables.Column(linkify=True)
    hardware_type = hardware_type_column()
    optical_block = tables.Column(verbose_name="Block", linkify=True)
    direction = columns.ChoiceFieldColumn()
    passband_start = THzColumn(verbose_name="Passband start (THz)")
    passband_end = THzColumn(verbose_name="Passband end (THz)")
    insertion_loss_db = tables.Column(verbose_name="Insertion loss (dB)")
    front_port_template = tables.Column(verbose_name="Front port", linkify=True)
    rear_port_template = tables.Column(verbose_name="Rear port", linkify=True)
    port_position = tables.Column(verbose_name="Position")
    module_bay_template = tables.Column(verbose_name="Module bay", linkify=True)
    interface_template = tables.Column(verbose_name="Interface", linkify=True)
    tags = columns.TagColumn(url_name="plugins:netbox_dwdm:deviceormoduletypeopticalpin_list")

    class Meta(NetBoxTable.Meta):
        model = models.DeviceOrModuleTypeOpticalPin
        fields = (
            "pk", "id", "name", "hardware_type", "optical_block", "direction",
            "passband_start", "passband_end", "insertion_loss_db",
            "front_port_template", "rear_port_template", "port_position", "module_bay_template", "connector",
            "interface_template",
            "description", "tags",
        )
        default_columns = (
            "pk", "name", "hardware_type", "optical_block", "direction",
            "front_port_template", "rear_port_template", "port_position", "connector", "interface_template",
        )


class InternalOpticalLinkTable(NetBoxTable):
    id = tables.Column(linkify=True, verbose_name="ID")
    hardware_type = hardware_type_column("source_pin__hardware_type")
    source_pin = tables.Column(linkify=True)
    target_pin = tables.Column(linkify=True)
    tags = columns.TagColumn(url_name="plugins:netbox_dwdm:internalopticallink_list")

    class Meta(NetBoxTable.Meta):
        model = models.InternalOpticalLink
        fields = ("pk", "id", "hardware_type", "source_pin", "target_pin", "description", "tags")
        default_columns = ("pk", "id", "hardware_type", "source_pin", "target_pin", "description")


class TransceiverTable(NetBoxTable):
    name = tables.Column(accessor="pk", verbose_name="Transceiver", linkify=True, orderable=False)
    hardware_type = hardware_type_column()
    interface_template = tables.Column(verbose_name="Interface")
    grid = columns.ChoiceFieldColumn()
    tuning_range_start = THzColumn(verbose_name="Tuning from (THz)")
    tuning_range_end = THzColumn(verbose_name="Tuning to (THz)")
    modes = tables.ManyToManyColumn(verbose_name="Modes", linkify_item=True, orderable=False)
    tags = columns.TagColumn(url_name="plugins:netbox_dwdm:transceiver_list")

    class Meta(NetBoxTable.Meta):
        model = models.Transceiver
        fields = (
            "pk", "id", "name", "hardware_type", "interface_template", "grid", "tuning_range_start",
            "tuning_range_end", "modes", "description", "tags",
        )
        default_columns = ("pk", "name", "hardware_type", "interface_template", "grid", "modes", "description")

    def render_name(self, record):
        return str(record)


class TransceiverModeTable(NetBoxTable):
    name = tables.Column(linkify=True)
    transceiver = tables.Column(linkify=True)
    signal = columns.ChoiceFieldColumn()
    signal_summary = tables.Column(verbose_name="G.709", orderable=False)
    carrier_width = tables.Column(verbose_name="Carrier width (MHz)")
    tags = columns.TagColumn(url_name="plugins:netbox_dwdm:transceivermode_list")

    class Meta(NetBoxTable.Meta):
        model = models.TransceiverMode
        fields = ("pk", "id", "name", "transceiver", "signal", "signal_summary", "carrier_width", "description", "tags")
        default_columns = ("pk", "name", "transceiver", "signal", "signal_summary", "carrier_width")


class OduBlockTable(NetBoxTable):
    name = tables.Column(linkify=True)
    hardware_type = hardware_type_column()
    kind = columns.ChoiceFieldColumn()
    line = tables.Column(verbose_name="Line", orderable=False)
    client_signal = columns.ChoiceFieldColumn(verbose_name="Client signal")
    ports = tables.Column(verbose_name="Clients or ports", accessor="pk", orderable=False)
    tags = columns.TagColumn(url_name="plugins:netbox_dwdm:odublock_list")

    class Meta(NetBoxTable.Meta):
        model = models.OduBlock
        fields = ("pk", "id", "name", "hardware_type", "kind", "line", "client_signal", "ports", "description", "tags")
        default_columns = ("pk", "name", "hardware_type", "kind", "line", "client_signal", "ports", "description")

    def render_line(self, record):
        return record.line.name if record.line else "—"

    def render_ports(self, record):
        return ", ".join(port.name for port in record.ports())


class CrossConnectTable(NetBoxTable):
    unit = tables.Column(verbose_name="Unit", linkify=True, orderable=False)
    device = tables.Column(accessor="unit__device", verbose_name="Device", linkify=True, orderable=False)
    optical_block = tables.Column(accessor="source_pin__optical_block", verbose_name="Block", linkify=True)
    source_pin = tables.Column(verbose_name="From", linkify=True)
    target_pin = tables.Column(verbose_name="To", linkify=True)


CLONE_BUTTON = """
{% load dwdm %}
{% if perms.netbox_dwdm.add_opticalcrossconnect %}
<a href="{% url 'plugins:netbox_dwdm:opticalcrossconnect_add' %}?{{ record|clone_query }}&return_url={{ request.get_full_path|urlencode }}" title="Clone" class="btn btn-green btn-sm">
  <i class="mdi mdi-content-copy" aria-hidden="true"></i>
</a>
{% endif %}
"""


class OpticalCrossConnectTable(CrossConnectTable):
    id = tables.Column(linkify=True, verbose_name="ID")
    actions = columns.ActionsColumn(extra_buttons=CLONE_BUTTON)
    frequency_start = THzColumn(verbose_name="Start (THz)")
    frequency_end = THzColumn(verbose_name="End (THz)")
    tags = columns.TagColumn(url_name="plugins:netbox_dwdm:opticalcrossconnect_list")

    class Meta(NetBoxTable.Meta):
        model = models.OpticalCrossConnect
        fields = (
            "pk", "id", "unit", "device", "optical_block", "source_pin", "target_pin", "frequency_start",
            "frequency_end", "description", "tags",
        )
        default_columns = (
            "pk", "id", "unit", "optical_block", "source_pin", "target_pin", "frequency_start", "frequency_end",
        )


class DigitalCrossConnectTable(NetBoxTable):
    id = tables.Column(linkify=True, verbose_name="ID")
    device = tables.Column(accessor="a_interface__device", verbose_name="Device", linkify=True)
    a_interface = tables.Column(verbose_name="A", linkify=True)
    a_tributary_slots = SlotsColumn(verbose_name="A slots")
    z_interface = tables.Column(verbose_name="Z", linkify=True)
    z_tributary_slots = SlotsColumn(verbose_name="Z slots")
    tags = columns.TagColumn(url_name="plugins:netbox_dwdm:digitalcrossconnect_list")

    class Meta(NetBoxTable.Meta):
        model = models.DigitalCrossConnect
        fields = (
            "pk", "id", "device", "a_interface", "a_tributary_slots", "z_interface", "z_tributary_slots",
            "description", "tags",
        )
        default_columns = ("pk", "id", "device", "a_interface", "a_tributary_slots", "z_interface", "z_tributary_slots")


class OpticalSpectrumServiceTable(NetBoxTable):
    name = tables.Column(linkify=True)
    frequency_start = THzColumn(verbose_name="Start (THz)")
    frequency_end = THzColumn(verbose_name="End (THz)")
    z_to_a_frequency_start = THzColumn(verbose_name="Z→A start (THz)")
    z_to_a_frequency_end = THzColumn(verbose_name="Z→A end (THz)")
    a_device = tables.Column(accessor="a_front_port__device", verbose_name="A device", linkify=True)
    a_front_port = tables.Column(verbose_name="A add/drop", linkify=True)
    z_device = tables.Column(accessor="z_front_port__device", verbose_name="Z device", linkify=True)
    z_front_port = tables.Column(verbose_name="Z add/drop", linkify=True)
    tags = columns.TagColumn(url_name="plugins:netbox_dwdm:opticalspectrumservice_list")

    class Meta(NetBoxTable.Meta):
        model = models.OpticalSpectrumService
        fields = (
            "pk", "id", "name", "frequency_start", "frequency_end", "z_to_a_frequency_start", "z_to_a_frequency_end",
            "a_device", "a_front_port", "a_position", "z_device", "z_front_port", "z_position", "description", "tags",
        )
        default_columns = (
            "pk", "name", "frequency_start", "frequency_end", "a_device", "a_front_port", "z_device", "z_front_port",
        )


class OpticalTransportSignalTable(NetBoxTable):
    name = tables.Column(linkify=True)
    spectrum_service = tables.Column(linkify=True)
    mode = tables.Column(linkify=True)
    central_frequency = THzColumn(verbose_name="Centre (THz)")
    a_device = tables.Column(accessor="a_interface__device", verbose_name="A device", linkify=True)
    a_interface = tables.Column(verbose_name="A interface", linkify=True)
    z_device = tables.Column(accessor="z_interface__device", verbose_name="Z device", linkify=True)
    z_interface = tables.Column(verbose_name="Z interface", linkify=True)
    tags = columns.TagColumn(url_name="plugins:netbox_dwdm:opticaltransportsignal_list")

    class Meta(NetBoxTable.Meta):
        model = models.OpticalTransportSignal
        fields = (
            "pk", "id", "name", "spectrum_service", "mode", "central_frequency", "a_device", "a_interface",
            "z_device", "z_interface", "description", "tags",
        )
        default_columns = (
            "pk", "name", "spectrum_service", "mode", "central_frequency", "a_device", "a_interface", "z_device",
            "z_interface",
        )


class OpticalDigitalServiceTable(NetBoxTable):
    name = tables.Column(linkify=True)
    signal = columns.ChoiceFieldColumn()
    a_device = tables.Column(accessor="a_interface__device", verbose_name="A device", linkify=True)
    a_interface = tables.Column(verbose_name="A interface", linkify=True)
    z_device = tables.Column(accessor="z_interface__device", verbose_name="Z device", linkify=True)
    z_interface = tables.Column(verbose_name="Z interface", linkify=True)
    # Worked out from each service's walk: not shown unless asked for.
    transport_signals = columns.ManyToManyColumn(linkify_item=True, orderable=False, verbose_name="Transport signals")
    tags = columns.TagColumn(url_name="plugins:netbox_dwdm:opticaldigitalservice_list")

    class Meta(NetBoxTable.Meta):
        model = models.OpticalDigitalService
        fields = (
            "pk", "id", "name", "signal", "a_device", "a_interface", "z_device", "z_interface", "transport_signals",
            "description", "tags",
        )
        default_columns = ("pk", "name", "signal", "a_device", "a_interface", "z_device", "z_interface")


class DeviceOrModuleOpticalPinTable(NetBoxTable):
    id = tables.Column(linkify=True, verbose_name="ID")
    unit = tables.Column(accessor="unit", verbose_name="Device or module", linkify=True, orderable=False)
    pin = tables.Column(linkify=True, verbose_name="Pin of the type")
    front_port = tables.Column(linkify=True)
    rear_port = tables.Column(linkify=True)
    interface = tables.Column(linkify=True)
    position = tables.Column()
    direction = columns.ChoiceFieldColumn()
    module_bay = tables.Column(linkify=True, verbose_name="Faces bay")
    actions = columns.ActionsColumn(actions=())  # kept by the database: nothing to edit or delete

    class Meta(NetBoxTable.Meta):
        model = models.DeviceOrModuleOpticalPin
        fields = (
            "pk", "id", "unit", "pin", "front_port", "rear_port", "interface", "position", "direction", "module_bay",
        )
        default_columns = ("id", "unit", "pin", "front_port", "rear_port", "interface", "position", "direction")

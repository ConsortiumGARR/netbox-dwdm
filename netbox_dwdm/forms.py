from dcim.models import (
    Cable,
    Device,
    DeviceRole,
    DeviceType,
    FrontPort,
    FrontPortTemplate,
    Interface,
    InterfaceTemplate,
    Location,
    Manufacturer,
    Module,
    ModuleBayTemplate,
    ModuleType,
    Rack,
    RearPortTemplate,
    Site,
    VirtualChassis,
)
from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q, QuerySet
from django.forms.boundfield import BoundField
from django.utils.functional import cached_property
from extras.models import Tag
from netbox.forms import (
    NetBoxModelBulkEditForm,
    NetBoxModelFilterSetForm,
    NetBoxModelForm,
    NetBoxModelImportForm,
)
from tenancy.models import Tenant
from utilities.forms import BOOLEAN_WITH_BLANK_CHOICES, add_blank_choice
from utilities.forms.fields import (
    CSVChoiceField,
    CSVModelChoiceField,
    CSVModelMultipleChoiceField,
    DynamicModelChoiceField,
    DynamicModelMultipleChoiceField,
    NumericArrayField,
    TagFilterField,
)
from utilities.forms.rendering import FieldSet, TabbedGroups

from . import models
from .choices import BlockTypeChoices, DirectionChoices, GridChoices, OduBlockKindChoices, SignalChoices
from .units import mhz_to_thz, thz_to_mhz

# Pickers for blocks, ports, bays and pins only offer those of the hardware type chosen above them.
SAME_HARDWARE_TYPE = {"device_type_id": "$device_type", "module_type_id": "$module_type"}

HARDWARE_TYPE_TABS = TabbedGroups(
    FieldSet("device_type", name="Device type"),
    FieldSet("module_type", name="Module type"),
)


class THzBoundField(BoundField):
    @cached_property
    def initial(self):
        # What a form starts from (the object, or a Clone link's query string) is in MHz.
        return mhz_to_thz(super().initial)


class THzField(forms.DecimalField):
    """A frequency people type in THz, to the MHz, and the database keeps in whole MHz."""

    def __init__(self, **kwargs):
        kwargs.setdefault("min_value", 0)
        super().__init__(decimal_places=6, **kwargs)

    def get_bound_field(self, form, field_name):
        return THzBoundField(form, self, field_name)

    def clean(self, value):
        return thz_to_mhz(super().clean(value))


def _passband():
    return (
        THzField(
            label="Passband start", required=False,
            help_text="THz. The fixed passband of a filter, mux port or amplifier.",
        ),
        THzField(label="Passband end", required=False, help_text="THz, not included."),
    )


def _slot(required=True, start_help="THz."):
    return (
        THzField(label="Frequency start", required=required, help_text=start_help),
        THzField(label="Frequency end", required=required, help_text="THz, not included."),
    )


def _centre():
    return THzField(label="Central frequency", help_text="THz.")


def _z_to_a():
    return (
        THzField(label="Z→A start", required=False,
                 help_text="THz. Only when Z→A uses another band than A→Z: a single fibre (BiDi) needs it."),
        THzField(label="Z→A end", required=False, help_text="THz, not included."),
    )


#
# Edit forms
#


class HardwareTypeForm(NetBoxModelForm):
    """A form for something that belongs to a device type or a module type."""

    device_type = DynamicModelChoiceField(
        label="Device type",
        queryset=DeviceType.objects.all(),
        required=False,
        context={"parent": "manufacturer"},
    )
    module_type = DynamicModelChoiceField(
        label="Module type",
        queryset=ModuleType.objects.all(),
        required=False,
        context={"parent": "manufacturer"},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Like NetBox's own component templates, the hardware type is fixed once created.
        if self.instance.pk:
            self.fields["device_type"].disabled = True
            self.fields["module_type"].disabled = True


class OpticalBlockForm(HardwareTypeForm):
    # Only when adding a block: its optical pins are created with it, and the counts are not kept
    # (a block's shape is its pins). A side with one pin gets it without asking: IN or OUT.
    inputs = forms.IntegerField(
        min_value=1,
        required=False,
        help_text="In pins to create: IN1, IN2, … Mux, WSS, OXC, splitter and combiner blocks.",
    )
    outputs = forms.IntegerField(
        min_value=1,
        required=False,
        help_text="Out pins to create: OUT1, OUT2, … Demux, WSS, OXC, splitter and combiner blocks.",
    )

    fieldsets = (
        FieldSet(HARDWARE_TYPE_TABS, "name", "block_type", "grid", "inputs", "outputs", "description", name="Block"),
        FieldSet("tags", name="Tags"),
    )

    class Meta:
        model = models.OpticalBlock
        fields = ("device_type", "module_type", "name", "block_type", "grid", "description", "tags")

    SIDES = (
        ("inputs", DirectionChoices.DIRECTION_IN, BlockTypeChoices.ONE_IN),
        ("outputs", DirectionChoices.DIRECTION_OUT, BlockTypeChoices.ONE_OUT),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            del self.fields["inputs"]
            del self.fields["outputs"]

    def clean(self):
        super().clean()
        block_type = self.cleaned_data.get("block_type")
        label = models.OpticalBlock(block_type=block_type).get_block_type_display()
        for field, direction, one_pin_types in self.SIDES:
            if not self.cleaned_data.get(field):
                continue
            if block_type in one_pin_types:
                self.add_error(field, f"A {label} block has one {direction} pin: it is created with the block.")
        return self.cleaned_data

    def save(self, *args, **kwargs):
        adding = self.instance.pk is None
        block = super().save(*args, **kwargs)
        if adding:
            for field, direction, one_pin_types in self.SIDES:
                count = 1 if block.block_type in one_pin_types else self.cleaned_data.get(field) or 0
                prefix = direction.upper()
                for name in [prefix] if count == 1 else [f"{prefix}{i}" for i in range(1, count + 1)]:
                    pin = models.DeviceOrModuleTypeOpticalPin(
                        device_type=block.device_type, module_type=block.module_type,
                        optical_block=block, name=name, direction=direction,
                    )
                    pin.full_clean()
                    pin.save()
            if block.block_type == BlockTypeChoices.TYPE_CIRCULATOR:
                common = models.DeviceOrModuleTypeOpticalPin(
                    device_type=block.device_type, module_type=block.module_type,
                    optical_block=block, name="COM", direction=DirectionChoices.DIRECTION_BIDI,
                )
                common.full_clean()
                common.save()
        return block


class DeviceOrModuleTypeOpticalPinForm(HardwareTypeForm):
    passband_start, passband_end = _passband()
    optical_block = DynamicModelChoiceField(
        label="Block",
        queryset=models.OpticalBlock.objects.all(),
        required=False,
        query_params=SAME_HARDWARE_TYPE,
    )
    front_port_template = DynamicModelChoiceField(
        label="Front port",
        queryset=FrontPortTemplate.objects.all(),
        required=False,
        query_params=SAME_HARDWARE_TYPE,
    )
    rear_port_template = DynamicModelChoiceField(
        label="Rear port",
        queryset=RearPortTemplate.objects.all(),
        required=False,
        query_params=SAME_HARDWARE_TYPE,
    )
    module_bay_template = DynamicModelChoiceField(
        label="Module bay",
        queryset=ModuleBayTemplate.objects.all(),
        required=False,
        query_params=SAME_HARDWARE_TYPE,
        help_text="On a chassis: the module bay whose connector this pin faces.",
    )
    interface_template = DynamicModelChoiceField(
        label="Interface",
        queryset=InterfaceTemplate.objects.all(),
        required=False,
        query_params=SAME_HARDWARE_TYPE,
        help_text="The fibre between the type's optics and the transceiver on this interface.",
    )

    fieldsets = (
        FieldSet(HARDWARE_TYPE_TABS, "optical_block", "name", "direction", "description", name="Pin"),
        FieldSet("passband_start", "passband_end", "insertion_loss_db", name="Optical"),
        FieldSet(
            "front_port_template", "rear_port_template", "port_position", "module_bay_template", "connector",
            "interface_template",
            name="Where it surfaces",
        ),
        FieldSet("tags", name="Tags"),
    )

    class Meta:
        model = models.DeviceOrModuleTypeOpticalPin
        fields = (
            "device_type", "module_type", "optical_block", "name", "direction",
            "passband_start", "passband_end", "insertion_loss_db",
            "front_port_template", "rear_port_template", "port_position", "module_bay_template", "connector",
            "interface_template",
            "description", "tags",
        )


class InternalOpticalLinkForm(HardwareTypeForm):
    # The link takes its hardware type from its pins; here the type only narrows the pin pickers.
    source_pin = DynamicModelChoiceField(
        label="Source pin",
        queryset=models.DeviceOrModuleTypeOpticalPin.objects.all(),
        query_params=SAME_HARDWARE_TYPE,
    )
    target_pin = DynamicModelChoiceField(
        label="Target pin",
        queryset=models.DeviceOrModuleTypeOpticalPin.objects.all(),
        query_params=SAME_HARDWARE_TYPE,
    )

    fieldsets = (
        FieldSet(HARDWARE_TYPE_TABS, "source_pin", "target_pin", "description", name="Link"),
        FieldSet("tags", name="Tags"),
    )

    class Meta:
        model = models.InternalOpticalLink
        fields = ("source_pin", "target_pin", "description", "tags")

    def __init__(self, *args, **kwargs):
        instance = kwargs.get("instance")
        if instance is not None and instance.pk:
            initial = kwargs.setdefault("initial", {})
            initial.setdefault("device_type", instance.source_pin.device_type_id)
            initial.setdefault("module_type", instance.source_pin.module_type_id)
        super().__init__(*args, **kwargs)


class TransceiverForm(NetBoxModelForm):
    # A transceiver takes its hardware type from its interface; here the type only narrows the picker.
    device_type = DynamicModelChoiceField(
        label="Device type", queryset=DeviceType.objects.all(), required=False, context={"parent": "manufacturer"}
    )
    module_type = DynamicModelChoiceField(
        label="Module type", queryset=ModuleType.objects.all(), required=False, context={"parent": "manufacturer"}
    )
    interface_template = DynamicModelChoiceField(
        label="Interface",
        queryset=InterfaceTemplate.objects.all(),
        query_params=SAME_HARDWARE_TYPE,
        help_text="The interface the transceiver is: {module} on a pluggable.",
    )
    tuning_range_start = THzField(label="Tuning range start", required=False, help_text="THz. Empty on a grey one.")
    tuning_range_end = THzField(label="Tuning range end", required=False, help_text="THz, not included.")

    fieldsets = (
        FieldSet(HARDWARE_TYPE_TABS, "interface_template", "description", name="Transceiver"),
        FieldSet("grid", "tuning_range_start", "tuning_range_end", name="Laser"),
        FieldSet("tags", name="Tags"),
    )

    class Meta:
        model = models.Transceiver
        fields = ("interface_template", "grid", "tuning_range_start", "tuning_range_end", "description", "tags")

    def __init__(self, *args, **kwargs):
        instance = kwargs.get("instance")
        if instance is not None and instance.pk:
            initial = kwargs.setdefault("initial", {})
            initial.setdefault("device_type", instance.interface_template.device_type_id)
            initial.setdefault("module_type", instance.interface_template.module_type_id)
        super().__init__(*args, **kwargs)


class TransceiverModeForm(NetBoxModelForm):
    transceiver = DynamicModelChoiceField(label="Transceiver", queryset=models.Transceiver.objects.all())

    fieldsets = (
        FieldSet("transceiver", "name", "signal", "carrier_width", "description", name="Mode"),
        FieldSet("tags", name="Tags"),
    )

    class Meta:
        model = models.TransceiverMode
        fields = ("transceiver", "name", "signal", "carrier_width", "description", "tags")


class MuxClientSignalMixin:
    """A mux's client signal left empty is the one its client interfaces carry (`OduBlock.client_signal_of`)."""

    def clean(self):
        super().clean()
        data = self.cleaned_data
        if data.get("kind") == OduBlockKindChoices.KIND_MUX and "client_signal" in self.fields and not data.get("client_signal"):
            data["client_signal"] = models.OduBlock.client_signal_of(data.get("interface_templates") or ())
        return data


class OduBlockForm(MuxClientSignalMixin, HardwareTypeForm):
    line_interface_template = DynamicModelChoiceField(
        label="Line interface", queryset=InterfaceTemplate.objects.all(), required=False,
        query_params=SAME_HARDWARE_TYPE, help_text="A mux's line: a built-in line transceiver's interface…",
    )
    line_module_bay_template = DynamicModelChoiceField(
        label="Line module bay", queryset=ModuleBayTemplate.objects.all(), required=False,
        query_params=SAME_HARDWARE_TYPE, help_text="… or the cage of a line pluggable.",
    )
    interface_templates = DynamicModelMultipleChoiceField(
        label="Interfaces", queryset=InterfaceTemplate.objects.all(), required=False,
        query_params=SAME_HARDWARE_TYPE, help_text="Built-in ports.",
    )
    module_bay_templates = DynamicModelMultipleChoiceField(
        label="Module bays", queryset=ModuleBayTemplate.objects.all(), required=False,
        query_params=SAME_HARDWARE_TYPE, help_text="Cages, for the pluggables installed in them.",
    )

    fieldsets = (
        FieldSet(HARDWARE_TYPE_TABS, "name", "kind", "description", name="ODU block"),
        FieldSet("line_interface_template", "line_module_bay_template", "client_signal", name="A mux's line"),
        FieldSet("interface_templates", "module_bay_templates", name="A mux's clients, or a switch's ports"),
        FieldSet("tags", name="Tags"),
    )

    class Meta:
        model = models.OduBlock
        fields = (
            "device_type", "module_type", "name", "kind", "line_interface_template", "line_module_bay_template",
            "client_signal", "interface_templates", "module_bay_templates", "description", "tags",
        )

    def _post_clean(self):
        super()._post_clean()
        if self.errors:
            return
        try:
            self.instance.check_ports(*(
                list(self.cleaned_data.get(name) or ()) if name in self.fields
                else list(getattr(self.instance, name).all()) if self.instance.pk else []
                for name in ("interface_templates", "module_bay_templates")
            ))
        except ValidationError as error:
            self._update_errors(error)


#
# Filter forms
#


class HardwareTypeFilterForm(forms.Form):
    device_type_id = DynamicModelMultipleChoiceField(
        queryset=DeviceType.objects.all(), required=False, label="Device type"
    )
    module_type_id = DynamicModelMultipleChoiceField(
        queryset=ModuleType.objects.all(), required=False, label="Module type"
    )


class OpticalBlockFilterForm(HardwareTypeFilterForm, NetBoxModelFilterSetForm):
    model = models.OpticalBlock
    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("device_type_id", "module_type_id", name="Hardware type"),
        FieldSet("block_type", "grid", name="Block"),
    )
    block_type = forms.MultipleChoiceField(choices=BlockTypeChoices, required=False)
    grid = forms.MultipleChoiceField(choices=GridChoices, required=False)
    tag = TagFilterField(model)


class DeviceOrModuleTypeOpticalPinFilterForm(HardwareTypeFilterForm, NetBoxModelFilterSetForm):
    model = models.DeviceOrModuleTypeOpticalPin
    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("device_type_id", "module_type_id", name="Hardware type"),
        FieldSet("optical_block_id", "direction", name="Pin"),
    )
    optical_block_id = DynamicModelMultipleChoiceField(
        queryset=models.OpticalBlock.objects.all(),
        required=False,
        label="Block",
        query_params={"device_type_id": "$device_type_id", "module_type_id": "$module_type_id"},
    )
    direction = forms.MultipleChoiceField(choices=DirectionChoices, required=False)
    tag = TagFilterField(model)


class InternalOpticalLinkFilterForm(HardwareTypeFilterForm, NetBoxModelFilterSetForm):
    model = models.InternalOpticalLink
    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("device_type_id", "module_type_id", name="Hardware type"),
        FieldSet("optical_block_id", name="Link"),
    )
    optical_block_id = DynamicModelMultipleChoiceField(
        queryset=models.OpticalBlock.objects.all(),
        required=False,
        label="Block (either end)",
        query_params={"device_type_id": "$device_type_id", "module_type_id": "$module_type_id"},
    )
    tag = TagFilterField(model)


class TransceiverFilterForm(HardwareTypeFilterForm, NetBoxModelFilterSetForm):
    model = models.Transceiver
    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("device_type_id", "module_type_id", name="Hardware type"),
        FieldSet("grid", name="Laser"),
    )
    grid = forms.MultipleChoiceField(choices=GridChoices, required=False)
    tag = TagFilterField(model)


class TransceiverModeFilterForm(HardwareTypeFilterForm, NetBoxModelFilterSetForm):
    model = models.TransceiverMode
    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("device_type_id", "module_type_id", name="Hardware type"),
        FieldSet("transceiver_id", "signal", name="Mode"),
    )
    transceiver_id = DynamicModelMultipleChoiceField(
        queryset=models.Transceiver.objects.all(), required=False, label="Transceiver"
    )
    signal = forms.MultipleChoiceField(choices=SignalChoices, required=False)
    tag = TagFilterField(model)


class OduBlockFilterForm(HardwareTypeFilterForm, NetBoxModelFilterSetForm):
    model = models.OduBlock
    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("device_type_id", "module_type_id", name="Hardware type"),
        FieldSet("kind", "client_signal", name="ODU block"),
    )
    kind = forms.MultipleChoiceField(choices=OduBlockKindChoices, required=False)
    client_signal = forms.MultipleChoiceField(choices=SignalChoices, required=False)
    tag = TagFilterField(model)


#
# CSV import forms
#
# A row names its hardware type by model name (the `device_type` or `module_type` column).
# Blocks, ports, bays and pins are then looked up by name within that hardware type.
#


class HardwareTypeImportForm(forms.Form):
    device_type = CSVModelChoiceField(
        queryset=DeviceType.objects.all(), to_field_name="model", required=False,
        help_text="Model name of the device type",
    )
    module_type = CSVModelChoiceField(
        queryset=ModuleType.objects.all(), to_field_name="model", required=False,
        help_text="Model name of the module type",
    )


def _row_hardware_type(data, path=""):
    """Return a filter for the objects of the hardware type named on a CSV row, or None."""
    if data.get("device_type"):
        return Q(**{f"{path}device_type__model": data["device_type"]})
    if data.get("module_type"):
        return Q(**{f"{path}module_type__model": data["module_type"]})
    return None


class OpticalBlockImportForm(HardwareTypeImportForm, NetBoxModelImportForm):
    block_type = CSVChoiceField(choices=BlockTypeChoices)
    grid = CSVChoiceField(choices=GridChoices, required=False)

    class Meta:
        model = models.OpticalBlock
        fields = ("device_type", "module_type", "name", "block_type", "grid", "description", "tags")


class DeviceOrModuleTypeOpticalPinImportForm(HardwareTypeImportForm, NetBoxModelImportForm):
    passband_start, passband_end = _passband()
    optical_block = CSVModelChoiceField(
        queryset=models.OpticalBlock.objects.all(), to_field_name="name", required=False,
        help_text="Name of the block",
    )
    direction = CSVChoiceField(choices=DirectionChoices)
    front_port_template = CSVModelChoiceField(
        queryset=FrontPortTemplate.objects.all(), to_field_name="name", required=False,
        help_text="Name of the front port",
    )
    rear_port_template = CSVModelChoiceField(
        queryset=RearPortTemplate.objects.all(), to_field_name="name", required=False,
        help_text="Name of the rear port",
    )
    module_bay_template = CSVModelChoiceField(
        queryset=ModuleBayTemplate.objects.all(), to_field_name="name", required=False,
        help_text="Name of the module bay",
    )
    interface_template = CSVModelChoiceField(
        queryset=InterfaceTemplate.objects.all(), to_field_name="name", required=False,
        help_text="Name of the interface",
    )

    class Meta:
        model = models.DeviceOrModuleTypeOpticalPin
        fields = (
            "device_type", "module_type", "optical_block", "name", "direction",
            "passband_start", "passband_end", "insertion_loss_db",
            "front_port_template", "rear_port_template", "port_position", "module_bay_template", "connector",
            "interface_template",
            "description", "tags",
        )

    def __init__(self, data=None, *args, **kwargs):
        super().__init__(data, *args, **kwargs)
        if data and (same_type := _row_hardware_type(data)) is not None:
            self.fields["optical_block"].queryset = models.OpticalBlock.objects.filter(same_type)
            self.fields["front_port_template"].queryset = FrontPortTemplate.objects.filter(same_type)
            self.fields["rear_port_template"].queryset = RearPortTemplate.objects.filter(same_type)
            self.fields["module_bay_template"].queryset = ModuleBayTemplate.objects.filter(same_type)
            self.fields["interface_template"].queryset = InterfaceTemplate.objects.filter(same_type)


class InternalOpticalLinkImportForm(HardwareTypeImportForm, NetBoxModelImportForm):
    source_block = forms.CharField(required=False, help_text="Block of the source pin (empty for none)")
    source_pin = CSVModelChoiceField(queryset=models.DeviceOrModuleTypeOpticalPin.objects.all(), to_field_name="name")
    target_block = forms.CharField(required=False, help_text="Block of the target pin (empty for none)")
    target_pin = CSVModelChoiceField(queryset=models.DeviceOrModuleTypeOpticalPin.objects.all(), to_field_name="name")

    class Meta:
        model = models.InternalOpticalLink
        fields = (
            "device_type", "module_type", "source_block", "source_pin", "target_block", "target_pin",
            "description", "tags",
        )

    def __init__(self, data=None, *args, **kwargs):
        super().__init__(data, *args, **kwargs)
        if not data or (same_type := _row_hardware_type(data)) is None:
            return
        for end in ("source", "target"):
            pins = models.DeviceOrModuleTypeOpticalPin.objects.filter(same_type)
            if block := data.get(f"{end}_block"):
                pins = pins.filter(optical_block__name=block)
            else:
                pins = pins.filter(optical_block__isnull=True)
            self.fields[f"{end}_pin"].queryset = pins


class TransceiverImportForm(HardwareTypeImportForm, NetBoxModelImportForm):
    interface_template = CSVModelChoiceField(
        queryset=InterfaceTemplate.objects.all(), to_field_name="name", help_text="Name of the interface"
    )
    grid = CSVChoiceField(choices=GridChoices, required=False)
    tuning_range_start = THzField(required=False, help_text="THz.")
    tuning_range_end = THzField(required=False, help_text="THz, not included.")

    class Meta:
        model = models.Transceiver
        fields = (
            "device_type", "module_type", "interface_template", "grid", "tuning_range_start", "tuning_range_end",
            "description", "tags",
        )

    def __init__(self, data=None, *args, **kwargs):
        super().__init__(data, *args, **kwargs)
        if data and (same_type := _row_hardware_type(data)) is not None:
            self.fields["interface_template"].queryset = InterfaceTemplate.objects.filter(same_type)


class TransceiverModeImportForm(HardwareTypeImportForm, NetBoxModelImportForm):
    interface_template = forms.CharField(help_text="Name of the transceiver's interface")
    signal = CSVChoiceField(choices=SignalChoices)

    class Meta:
        model = models.TransceiverMode
        fields = (
            "device_type", "module_type", "interface_template", "name", "signal", "carrier_width",
            "description", "tags",
        )

    def clean(self):
        super().clean()
        data = self.cleaned_data
        if "interface_template" not in self.fields:
            return data  # an update that leaves the transceiver as it is
        same_type = _row_hardware_type(self.data)
        transceivers = models.Transceiver.objects.filter(interface_template__name=data.get("interface_template"))
        if same_type is not None:
            transceivers = transceivers.filter(_row_hardware_type(self.data, "interface_template__"))
        transceiver = transceivers.first()
        if transceiver is None:
            raise forms.ValidationError({"interface_template": "No transceiver on this interface of this type."})
        self.instance.transceiver = transceiver
        return data


class OduBlockImportForm(MuxClientSignalMixin, HardwareTypeImportForm, NetBoxModelImportForm):
    kind = CSVChoiceField(choices=OduBlockKindChoices)
    client_signal = CSVChoiceField(choices=SignalChoices, required=False)
    line_interface_template = CSVModelChoiceField(
        queryset=InterfaceTemplate.objects.all(), to_field_name="name", required=False, help_text="A mux's line interface"
    )
    line_module_bay_template = CSVModelChoiceField(
        queryset=ModuleBayTemplate.objects.all(), to_field_name="name", required=False, help_text="A mux's line bay"
    )
    interface_templates = CSVModelMultipleChoiceField(
        queryset=InterfaceTemplate.objects.all(), to_field_name="name", required=False,
        help_text="Clients or ports: interface names, comma-separated",
    )
    module_bay_templates = CSVModelMultipleChoiceField(
        queryset=ModuleBayTemplate.objects.all(), to_field_name="name", required=False,
        help_text="Clients or ports: module bay names, comma-separated",
    )

    class Meta:
        model = models.OduBlock
        fields = (
            "device_type", "module_type", "name", "kind", "line_interface_template", "line_module_bay_template",
            "client_signal", "interface_templates", "module_bay_templates", "description", "tags",
        )

    def __init__(self, data=None, *args, **kwargs):
        super().__init__(data, *args, **kwargs)
        if data and (same_type := _row_hardware_type(data)) is not None:
            for name in ("line_interface_template", "interface_templates"):
                self.fields[name].queryset = InterfaceTemplate.objects.filter(same_type)
            for name in ("line_module_bay_template", "module_bay_templates"):
                self.fields[name].queryset = ModuleBayTemplate.objects.filter(same_type)

    def _post_clean(self):
        super()._post_clean()
        if self.errors:
            return
        try:
            self.instance.check_ports(*(
                list(self.cleaned_data.get(name) or ()) if name in self.fields
                else list(getattr(self.instance, name).all()) if self.instance.pk else []
                for name in ("interface_templates", "module_bay_templates")
            ))
        except ValidationError as error:
            self._update_errors(error)


#
# Bulk edit forms
#


class OpticalBlockBulkEditForm(NetBoxModelBulkEditForm):
    model = models.OpticalBlock
    grid = forms.ChoiceField(choices=add_blank_choice(GridChoices), required=False)
    description = forms.CharField(max_length=200, required=False)
    fieldsets = (FieldSet("grid", "description"),)
    nullable_fields = ("description",)


class DeviceOrModuleTypeOpticalPinBulkEditForm(NetBoxModelBulkEditForm):
    model = models.DeviceOrModuleTypeOpticalPin
    insertion_loss_db = forms.DecimalField(
        label="Insertion loss (dB)", max_digits=5, decimal_places=2, required=False
    )
    description = forms.CharField(max_length=200, required=False)
    fieldsets = (FieldSet("insertion_loss_db", "description"),)
    nullable_fields = ("insertion_loss_db", "description")


class InternalOpticalLinkBulkEditForm(NetBoxModelBulkEditForm):
    model = models.InternalOpticalLink
    description = forms.CharField(max_length=200, required=False)
    fieldsets = (FieldSet("description"),)
    nullable_fields = ("description",)


class TransceiverBulkEditForm(NetBoxModelBulkEditForm):
    model = models.Transceiver
    grid = forms.ChoiceField(choices=add_blank_choice(GridChoices), required=False)
    description = forms.CharField(max_length=200, required=False)
    fieldsets = (FieldSet("grid", "description"),)
    nullable_fields = ("description",)


class OduBlockBulkEditForm(NetBoxModelBulkEditForm):
    model = models.OduBlock
    description = forms.CharField(max_length=200, required=False)
    fieldsets = (FieldSet("description"),)
    nullable_fields = ("description",)


class TransceiverModeBulkEditForm(NetBoxModelBulkEditForm):
    model = models.TransceiverMode
    signal = forms.ChoiceField(choices=add_blank_choice(SignalChoices), required=False)
    carrier_width = forms.IntegerField(label="Carrier width (MHz)", min_value=1, required=False)
    description = forms.CharField(max_length=200, required=False)
    fieldsets = (FieldSet("signal", "carrier_width", "description"),)
    nullable_fields = ("carrier_width", "description")


#
# Site diagram
#


def _status_choices():
    """Device and module statuses, each value once."""
    from dcim.choices import DeviceStatusChoices, ModuleStatusChoices

    seen = {}
    for value, label in [*DeviceStatusChoices.CHOICES, *ModuleStatusChoices.CHOICES]:
        seen.setdefault(value, label)
    return list(seen.items())


class SiteDiagramForm(forms.Form):
    """
    The scope of the site diagram (the narrowest one given wins) and its filters; or a saved view,
    which the page opens with its own, and whose filters can then be changed.
    """

    view = DynamicModelChoiceField(
        queryset=models.SiteDiagramLayout.objects.all(), required=False, label="Saved view",
        help_text="Opens its scope and filters, arranged as it was saved. Filters changed then apply to it.",
    )
    site = DynamicModelChoiceField(queryset=Site.objects.all(), required=False)
    location = DynamicModelChoiceField(
        queryset=Location.objects.all(), required=False, query_params={"site_id": "$site"}
    )
    rack = DynamicModelChoiceField(
        queryset=Rack.objects.all(), required=False, query_params={"site_id": "$site", "location_id": "$location"}
    )
    virtual_chassis = DynamicModelChoiceField(
        queryset=VirtualChassis.objects.all(), required=False, label="Virtual chassis",
        query_params={"site_id": "$site"},
    )
    role = DynamicModelMultipleChoiceField(queryset=DeviceRole.objects.all(), required=False)
    manufacturer = DynamicModelMultipleChoiceField(queryset=Manufacturer.objects.all(), required=False)
    device_type = DynamicModelMultipleChoiceField(
        queryset=DeviceType.objects.all(), required=False, label="Device type",
        query_params={"manufacturer_id": "$manufacturer"},
    )
    module_type = DynamicModelMultipleChoiceField(
        queryset=ModuleType.objects.all(), required=False, label="Module type",
        query_params={"manufacturer_id": "$manufacturer"},
    )
    status = forms.MultipleChoiceField(choices=_status_choices, required=False)
    tenant = DynamicModelMultipleChoiceField(queryset=Tenant.objects.all(), required=False)
    tag = DynamicModelMultipleChoiceField(queryset=Tag.objects.all(), required=False, to_field_name="slug")
    # A select, as NetBox's filter forms have: a checkbox's hidden blank twin makes NetBox's
    # filter-form script drop the parameter from the URL.
    hide_empty_bays = forms.NullBooleanField(
        required=False, label="Hide empty bays", widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    # A service to light up: the first one given.
    opticalspectrumservice = DynamicModelChoiceField(
        queryset=models.OpticalSpectrumService.objects.all(), required=False, label="Spectrum service"
    )
    opticaltransportsignal = DynamicModelChoiceField(
        queryset=models.OpticalTransportSignal.objects.all(), required=False, label="Transport signal"
    )
    opticaldigitalservice = DynamicModelChoiceField(
        queryset=models.OpticalDigitalService.objects.all(), required=False, label="Digital service"
    )

    SERVICES = ("opticalspectrumservice", "opticaltransportsignal", "opticaldigitalservice")

    fieldsets = (
        FieldSet("view", "site", "location", "rack", "virtual_chassis", name="Scope"),
        FieldSet(
            "role", "manufacturer", "device_type", "module_type", "status", "tenant", "tag", "hide_empty_bays",
            name="Filters",
        ),
        FieldSet(*SERVICES, name="Light up a service"),
    )

    def summary(self):
        """What the page draws, in a few words: the saved view, the scope, how many filters, the service."""
        data = getattr(self, "cleaned_data", {})

        def given(name):
            value = data.get(name)
            if isinstance(value, (list, tuple, QuerySet)):
                return len(value) > 0
            return value not in (None, "")

        parts = [f"View: {data['view']}"] if given("view") else []
        parts += [str(data[name]) for name in ("site", "location", "rack", "virtual_chassis") if given(name)]
        filters = sum(1 for name in self.fieldsets[1].items if given(name))
        if filters:
            parts.append(f"{filters} filter{'s' if filters > 1 else ''}")
        parts += [str(data[name]) for name in self.SERVICES if given(name)][:1]
        return parts


class ServiceViewerForm(forms.Form):
    """The service the service viewer draws: the first one given."""

    opticalspectrumservice = SiteDiagramForm.base_fields["opticalspectrumservice"]
    opticaltransportsignal = SiteDiagramForm.base_fields["opticaltransportsignal"]
    opticaldigitalservice = SiteDiagramForm.base_fields["opticaldigitalservice"]

    SERVICES = SiteDiagramForm.SERVICES
    fieldsets = (FieldSet(*SERVICES, name="Service"),)

    def summary(self):
        data = getattr(self, "cleaned_data", {})
        return [str(data[name]) for name in self.SERVICES if data.get(name)][:1]


class EndPickerMixin:
    """
    Device pickers that narrow the port or interface pickers of each end. They are not stored:
    a service stores only its ends. Editing fills them in from the ends.
    """

    end_fields = ()  # (device picker, end field)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for device_field, end_field in self.end_fields:
            end = getattr(self.instance, end_field, None) if getattr(self.instance, f"{end_field}_id", None) else None
            if end is not None and not self.initial.get(device_field):
                self.initial[device_field] = end.device_id


def _device_picker(label):
    return DynamicModelChoiceField(queryset=Device.objects.all(), required=False, label=label, selector=True)


#
# Cross-connects
#

UNIT_TABS = TabbedGroups(
    FieldSet("device", name="Device"),
    FieldSet("module", name="Module"),
)


def _pin_picker(label, block_types, **params):
    """A pin picker that offers the pins of the chosen unit's type, on blocks of `block_types`."""
    return DynamicModelChoiceField(
        label=label,
        queryset=models.DeviceOrModuleTypeOpticalPin.objects.all(),
        query_params={"device_id": "$device", "module_id": "$module", "block_type": list(block_types), **params},
    )


class CrossConnectForm(NetBoxModelForm):
    device = DynamicModelChoiceField(queryset=Device.objects.all(), required=False)
    module = DynamicModelChoiceField(
        queryset=Module.objects.all(), required=False, help_text="For a block of a module type."
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Like a block's hardware type, a cross-connect's unit is fixed once created.
        if self.instance.pk:
            self.fields["device"].disabled = True
            self.fields["module"].disabled = True


class OpticalCrossConnectForm(CrossConnectForm):
    source_pin = _pin_picker("From (in pin)", (BlockTypeChoices.TYPE_WSS, BlockTypeChoices.TYPE_OXC), direction="in")
    target_pin = _pin_picker("To (out pin)", (BlockTypeChoices.TYPE_WSS, BlockTypeChoices.TYPE_OXC), direction="out")
    frequency_start, frequency_end = _slot(required=False, start_help="THz. Empty on an OXC.")
    spectrum_services = DynamicModelMultipleChoiceField(
        queryset=models.OpticalSpectrumService.objects.all(),
        help_text="The spectrum services that use it. It goes with the last of them.",
    )

    fieldsets = (
        FieldSet(UNIT_TABS, name="Installed unit"),
        FieldSet(
            "source_pin", "target_pin", "frequency_start", "frequency_end", "spectrum_services", "description",
            name="Cross-connect",
        ),
        FieldSet("tags", name="Tags"),
    )

    class Meta:
        model = models.OpticalCrossConnect
        fields = (
            "device", "module", "source_pin", "target_pin", "frequency_start", "frequency_end", "spectrum_services",
            "description", "tags",
        )


class DigitalCrossConnectForm(EndPickerMixin, NetBoxModelForm):
    end_fields = (("device", "a_interface"),)
    device = DynamicModelChoiceField(
        queryset=Device.objects.all(), required=False, help_text="The device the ODU switch is on."
    )
    a_interface = DynamicModelChoiceField(
        queryset=Interface.objects.all(), label="A interface", query_params={"device_id": "$device"}
    )
    a_tributary_slots = NumericArrayField(
        base_field=forms.IntegerField(min_value=1), required=False, label="A tributary slots",
        help_text="Slots of 1.25G. On a line: those the ODU takes, for example 1-80 for a 100GE (in fours on an "
                  "OTUCn). On a client: empty for its whole signal, or the part of it on this line.",
    )
    z_interface = DynamicModelChoiceField(
        queryset=Interface.objects.all(), label="Z interface", query_params={"device_id": "$device"}
    )
    z_tributary_slots = NumericArrayField(
        base_field=forms.IntegerField(min_value=1), required=False, label="Z tributary slots",
        help_text="The same on the Z side.",
    )

    fieldsets = (
        FieldSet("device", name="ODU switch"),
        FieldSet(
            "a_interface", "a_tributary_slots", "z_interface", "z_tributary_slots", "description", name="Cross-connect"
        ),
        FieldSet("tags", name="Tags"),
    )

    class Meta:
        model = models.DigitalCrossConnect
        fields = ("a_interface", "a_tributary_slots", "z_interface", "z_tributary_slots", "description", "tags")


class CrossConnectFilterForm(NetBoxModelFilterSetForm):
    site_id = DynamicModelMultipleChoiceField(queryset=Site.objects.all(), required=False, label="Site")
    device_id = DynamicModelMultipleChoiceField(
        queryset=Device.objects.all(), required=False, label="Device", query_params={"site_id": "$site_id"}
    )
    module_id = DynamicModelMultipleChoiceField(
        queryset=Module.objects.all(), required=False, label="Module", query_params={"device_id": "$device_id"}
    )
    optical_block_id = DynamicModelMultipleChoiceField(
        queryset=models.OpticalBlock.objects.all(), required=False, label="Block"
    )


class OpticalCrossConnectFilterForm(CrossConnectFilterForm):
    model = models.OpticalCrossConnect
    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("site_id", "device_id", "module_id", "optical_block_id", name="Where"),
    )
    tag = TagFilterField(model)


class DigitalCrossConnectFilterForm(NetBoxModelFilterSetForm):
    model = models.DigitalCrossConnect
    fieldsets = (FieldSet("q", "filter_id", "tag"), FieldSet("site_id", "device_id", name="Where"))
    site_id = DynamicModelMultipleChoiceField(queryset=Site.objects.all(), required=False, label="Site")
    device_id = DynamicModelMultipleChoiceField(
        queryset=Device.objects.all(), required=False, label="Device", query_params={"site_id": "$site_id"}
    )
    tag = TagFilterField(model)


class CrossConnectImportForm(NetBoxModelImportForm):
    """
    A cross-connect by names, as an export writes it: the device, the module bay of the module
    (for a block of a module type), the block and its two pins.
    """

    device = CSVModelChoiceField(queryset=Device.objects.all(), to_field_name="name", help_text="Name of the device")
    module_bay = forms.CharField(
        required=False, help_text="Bay of the module the block is on (empty for a block of the device type)"
    )
    optical_block = forms.CharField(help_text="Name of the switching block")
    source_pin = forms.CharField(help_text="Name of the first pin")
    target_pin = forms.CharField(help_text="Name of the second pin")

    def clean(self):
        super().clean()
        data = self.cleaned_data
        device = data.get("device")
        if device is None:
            return data
        if bay := data.get("module_bay"):
            module = Module.objects.filter(device=device, module_bay__name=bay).first()
            if module is None:
                raise forms.ValidationError({"module_bay": f"No module is installed in {bay} of {device}."})
            data["device"], data["module"] = None, module
            same_type = Q(module_type=module.module_type_id)
        else:
            data["module"] = None
            same_type = Q(device_type=device.device_type_id)
        pins = models.DeviceOrModuleTypeOpticalPin.objects.filter(same_type, optical_block__name=data.get("optical_block"))
        for field in ("source_pin", "target_pin"):
            pin = pins.filter(name=data.get(field)).first()
            if pin is None:
                raise forms.ValidationError({field: f"{data.get('optical_block')} has no pin {data.get(field)}."})
            data[field] = pin
        return data


class OpticalCrossConnectImportForm(CrossConnectImportForm):
    frequency_start, frequency_end = _slot(required=False, start_help="THz. Empty on an OXC.")
    spectrum_services = CSVModelMultipleChoiceField(
        queryset=models.OpticalSpectrumService.objects.all(), to_field_name="name",
        help_text="Names of the spectrum services that use it, comma-separated",
    )

    class Meta:
        model = models.OpticalCrossConnect
        fields = (
            "device", "module", "source_pin", "target_pin", "frequency_start", "frequency_end", "spectrum_services",
            "description", "tags",
        )


class DigitalCrossConnectImportForm(NetBoxModelImportForm):
    device = CSVModelChoiceField(queryset=Device.objects.all(), to_field_name="name", help_text="Name of the device")
    a_interface = forms.CharField(help_text="Name of the A interface, on the device")
    a_tributary_slots = NumericArrayField(base_field=forms.IntegerField(min_value=1), required=False)
    z_interface = forms.CharField(help_text="Name of the Z interface, on the device")
    z_tributary_slots = NumericArrayField(base_field=forms.IntegerField(min_value=1), required=False)

    class Meta:
        model = models.DigitalCrossConnect
        fields = (
            "device", "a_interface", "a_tributary_slots", "z_interface", "z_tributary_slots", "description", "tags",
        )

    def clean(self):
        super().clean()
        data = self.cleaned_data
        device = data.get("device")
        for field in ("a_interface", "z_interface"):
            if field not in self.fields:
                continue  # an update that leaves this end as it is
            interface = Interface.objects.filter(device=device, name=data.get(field)).first() if device else None
            if interface is None:
                raise forms.ValidationError({field: f"{device} has no interface {data.get(field)}."})
            data[field] = interface
            setattr(self.instance, field, interface)
        return data


class OpticalCrossConnectBulkEditForm(NetBoxModelBulkEditForm):
    model = models.OpticalCrossConnect
    frequency_start, frequency_end = _slot(required=False)
    description = forms.CharField(max_length=200, required=False)
    fieldsets = (FieldSet("frequency_start", "frequency_end", name="Frequency slot"), FieldSet("description"))
    nullable_fields = ("description",)


class DigitalCrossConnectBulkEditForm(NetBoxModelBulkEditForm):
    model = models.DigitalCrossConnect
    description = forms.CharField(max_length=200, required=False)
    fieldsets = (FieldSet("description"),)
    nullable_fields = ("description",)


#
# Services
#


class OpticalSpectrumServiceForm(EndPickerMixin, NetBoxModelForm):
    end_fields = (("a_device", "a_front_port"), ("z_device", "z_front_port"))
    frequency_start, frequency_end = _slot(
        start_help="THz. A band moved as it is takes along its transport signals and its WSS slots."
    )
    z_to_a_frequency_start, z_to_a_frequency_end = _z_to_a()
    a_device = _device_picker("A device")
    a_front_port = DynamicModelChoiceField(
        queryset=FrontPort.objects.all(), label="A add/drop port", query_params={"device_id": "$a_device"},
        help_text="The first port after the transceiver: where the light enters the optical system.",
    )
    z_device = _device_picker("Z device")
    z_front_port = DynamicModelChoiceField(
        queryset=FrontPort.objects.all(), label="Z add/drop port", query_params={"device_id": "$z_device"}
    )

    fieldsets = (
        FieldSet("name", "frequency_start", "frequency_end", "description", name="Spectrum service"),
        FieldSet("z_to_a_frequency_start", "z_to_a_frequency_end", name="Z→A band (BiDi)"),
        FieldSet("a_device", "a_front_port", "a_position", name="A end"),
        FieldSet("z_device", "z_front_port", "z_position", name="Z end"),
        FieldSet("tags", name="Tags"),
    )

    class Meta:
        model = models.OpticalSpectrumService
        fields = (
            "name", "frequency_start", "frequency_end", "z_to_a_frequency_start", "z_to_a_frequency_end",
            "a_front_port", "a_position", "z_front_port", "z_position", "description", "tags",
        )


class OpticalTransportSignalForm(EndPickerMixin, NetBoxModelForm):
    end_fields = (("a_device", "a_interface"), ("z_device", "z_interface"))
    spectrum_service = DynamicModelChoiceField(queryset=models.OpticalSpectrumService.objects.all())
    mode = DynamicModelChoiceField(queryset=models.TransceiverMode.objects.all(), help_text="Its capacity and width.")
    central_frequency = _centre()
    z_to_a_central_frequency = THzField(
        label="Z→A central frequency", required=False,
        help_text="THz. Only when Z→A sends on another frequency: BiDi optics.",
    )
    a_device = _device_picker("A device")
    a_interface = DynamicModelChoiceField(
        queryset=Interface.objects.all(), label="A interface", query_params={"device_id": "$a_device"}
    )
    z_device = _device_picker("Z device")
    z_interface = DynamicModelChoiceField(
        queryset=Interface.objects.all(), label="Z interface", query_params={"device_id": "$z_device"}
    )

    fieldsets = (
        FieldSet(
            "name", "spectrum_service", "mode", "central_frequency", "z_to_a_central_frequency", "description",
            name="Transport signal",
        ),
        FieldSet("a_device", "a_interface", name="A end"),
        FieldSet("z_device", "z_interface", name="Z end"),
        FieldSet("tags", name="Tags"),
    )

    class Meta:
        model = models.OpticalTransportSignal
        fields = (
            "name", "spectrum_service", "mode", "central_frequency", "z_to_a_central_frequency", "a_interface",
            "z_interface", "description", "tags",
        )


class OpticalDigitalServiceForm(EndPickerMixin, NetBoxModelForm):
    end_fields = (("a_device", "a_interface"), ("z_device", "z_interface"))
    a_device = _device_picker("A device")
    a_interface = DynamicModelChoiceField(
        queryset=Interface.objects.all(), label="A client interface", query_params={"device_id": "$a_device"}
    )
    z_device = _device_picker("Z device")
    z_interface = DynamicModelChoiceField(
        queryset=Interface.objects.all(), label="Z client interface", query_params={"device_id": "$z_device"}
    )

    fieldsets = (
        FieldSet("name", "signal", "description", name="Digital service"),
        FieldSet("a_device", "a_interface", name="A end"),
        FieldSet("z_device", "z_interface", name="Z end"),
        FieldSet("tags", name="Tags"),
    )

    class Meta:
        model = models.OpticalDigitalService
        fields = ("name", "signal", "a_interface", "z_interface", "description", "tags")


class OpticalSpectrumServiceFilterForm(NetBoxModelFilterSetForm):
    model = models.OpticalSpectrumService
    fieldsets = (FieldSet("q", "filter_id", "tag"), FieldSet("device_id", name="Ends"))
    device_id = DynamicModelMultipleChoiceField(queryset=Device.objects.all(), required=False, label="Device")
    tag = TagFilterField(model)


class OpticalTransportSignalFilterForm(NetBoxModelFilterSetForm):
    model = models.OpticalTransportSignal
    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("spectrum_service_id", "mode_id", "device_id", name="Transport signal"),
    )
    spectrum_service_id = DynamicModelMultipleChoiceField(
        queryset=models.OpticalSpectrumService.objects.all(), required=False, label="Spectrum service"
    )
    mode_id = DynamicModelMultipleChoiceField(
        queryset=models.TransceiverMode.objects.all(), required=False, label="Mode"
    )
    device_id = DynamicModelMultipleChoiceField(queryset=Device.objects.all(), required=False, label="Device")
    tag = TagFilterField(model)


class OpticalDigitalServiceFilterForm(NetBoxModelFilterSetForm):
    model = models.OpticalDigitalService
    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("signal", "transport_signal_id", "device_id", name="Digital service"),
    )
    signal = forms.MultipleChoiceField(choices=SignalChoices, required=False)
    transport_signal_id = DynamicModelMultipleChoiceField(
        queryset=models.OpticalTransportSignal.objects.all(), required=False, label="Transport signal"
    )
    device_id = DynamicModelMultipleChoiceField(queryset=Device.objects.all(), required=False, label="Device")
    tag = TagFilterField(model)


def _component_by_name(model, data, device_field, name_field):
    """The component named on a CSV row, on the device named next to it; None when either is missing."""
    device, name = data.get(device_field), data.get(name_field)
    if not device or not name:
        return None
    component = model.objects.filter(device=device, name=name).first()
    if component is None:
        raise forms.ValidationError({name_field: f"{device} has no {model._meta.verbose_name} {name}."})
    return component


class OpticalSpectrumServiceImportForm(NetBoxModelImportForm):
    frequency_start, frequency_end = _slot()
    z_to_a_frequency_start, z_to_a_frequency_end = _z_to_a()
    a_device = CSVModelChoiceField(queryset=Device.objects.all(), to_field_name="name", help_text="Device of the A end")
    a_front_port = forms.CharField(help_text="Add/drop port of the A end")
    z_device = CSVModelChoiceField(queryset=Device.objects.all(), to_field_name="name", help_text="Device of the Z end")
    z_front_port = forms.CharField(help_text="Add/drop port of the Z end")

    class Meta:
        model = models.OpticalSpectrumService
        fields = (
            "name", "frequency_start", "frequency_end", "z_to_a_frequency_start", "z_to_a_frequency_end", "a_device",
            "a_front_port", "a_position", "z_device", "z_front_port", "z_position", "description", "tags",
        )

    def clean(self):
        super().clean()
        for end in ("a", "z"):
            port = _component_by_name(FrontPort, self.cleaned_data, f"{end}_device", f"{end}_front_port")
            if port is not None:  # an update that leaves the end out keeps it
                self.cleaned_data[f"{end}_front_port"] = port
            else:
                self.cleaned_data.pop(f"{end}_front_port", None)
        return self.cleaned_data


class InterfaceEndsImportForm(NetBoxModelImportForm):
    a_device = CSVModelChoiceField(queryset=Device.objects.all(), to_field_name="name", help_text="Device of the A end")
    a_interface = forms.CharField(help_text="Interface of the A end")
    z_device = CSVModelChoiceField(queryset=Device.objects.all(), to_field_name="name", help_text="Device of the Z end")
    z_interface = forms.CharField(help_text="Interface of the Z end")

    def clean(self):
        super().clean()
        for end in ("a", "z"):
            interface = _component_by_name(Interface, self.cleaned_data, f"{end}_device", f"{end}_interface")
            if interface is not None:  # an update that leaves the end out keeps it
                self.cleaned_data[f"{end}_interface"] = interface
            else:
                self.cleaned_data.pop(f"{end}_interface", None)
        return self.cleaned_data


class OpticalTransportSignalImportForm(InterfaceEndsImportForm):
    spectrum_service = CSVModelChoiceField(
        queryset=models.OpticalSpectrumService.objects.all(), to_field_name="name", help_text="Name of the service"
    )
    mode = forms.CharField(help_text="Name of a mode of the A end's transceiver")
    central_frequency = _centre()
    z_to_a_central_frequency = THzField(required=False, help_text="THz. Only for BiDi optics.")

    class Meta:
        model = models.OpticalTransportSignal
        fields = (
            "name", "spectrum_service", "mode", "central_frequency", "z_to_a_central_frequency", "a_device",
            "a_interface", "z_device", "z_interface", "description", "tags",
        )

    def clean(self):
        super().clean()
        from .digital import transceiver_on

        if not self.cleaned_data.get("mode"):
            self.cleaned_data.pop("mode", None)  # an update that leaves the mode out keeps it
            return self.cleaned_data
        interface = self.cleaned_data.get("a_interface") or getattr(self.instance, "a_interface", None)
        transceiver = transceiver_on(interface) if interface else None
        mode = transceiver.modes.filter(name=self.cleaned_data.get("mode")).first() if transceiver else None
        if interface and mode is None:
            name = self.cleaned_data.get("mode")
            raise forms.ValidationError({"mode": f"The transceiver on {interface} has no mode {name}."})
        self.cleaned_data["mode"] = mode
        return self.cleaned_data


class OpticalDigitalServiceImportForm(InterfaceEndsImportForm):
    signal = CSVChoiceField(choices=SignalChoices, required=False,
                            help_text="Empty: the one client signal both ends have")

    class Meta:
        model = models.OpticalDigitalService
        fields = ("name", "signal", "a_device", "a_interface", "z_device", "z_interface", "description", "tags")


def _description_bulk_edit(model_class):
    return type(
        f"{model_class.__name__}BulkEditForm",
        (NetBoxModelBulkEditForm,),
        {
            "model": model_class,
            "description": forms.CharField(max_length=200, required=False),
            "fieldsets": (FieldSet("description"),),
            "nullable_fields": ("description",),
        },
    )


OpticalSpectrumServiceBulkEditForm = _description_bulk_edit(models.OpticalSpectrumService)
OpticalTransportSignalBulkEditForm = _description_bulk_edit(models.OpticalTransportSignal)
OpticalDigitalServiceBulkEditForm = _description_bulk_edit(models.OpticalDigitalService)


#
# Path computation
#


class RouteForm(forms.Form):
    """
    What to route (docs/design/path-computation.md §9): the ends, a band or only a width,
    constraints. For a new service, its name; re-routing one, its ends and band start as they are.
    """

    name = forms.CharField(max_length=100, required=False, help_text="The new spectrum service's name.")
    description = forms.CharField(max_length=200, required=False)
    a_device = _device_picker("A device")
    a_front_port = DynamicModelChoiceField(
        queryset=FrontPort.objects.all(), label="A add/drop port", query_params={"device_id": "$a_device"},
        help_text="The first port after the transceiver: where the light enters the optical system.",
    )
    a_position = forms.IntegerField(min_value=1, initial=1, label="A position")
    z_device = _device_picker("Z device")
    z_front_port = DynamicModelChoiceField(
        queryset=FrontPort.objects.all(), label="Z add/drop port", query_params={"device_id": "$z_device"}
    )
    z_position = forms.IntegerField(min_value=1, initial=1, label="Z position")
    frequency_start, frequency_end = _slot(required=False, start_help="THz. Leave the band empty to give only a width.")
    width = forms.DecimalField(
        min_value=1, decimal_places=3, required=False, label="Width",
        help_text="GHz, when no band is given: routes regardless of frequency, each with the bands that fit.",
    )
    z_to_a_frequency_start, z_to_a_frequency_end = _z_to_a()
    k = forms.IntegerField(min_value=1, max_value=20, required=False, label="Routes",
                           help_text="How many to offer, at most.")
    exclude_sites = DynamicModelMultipleChoiceField(queryset=Site.objects.all(), required=False, label="Avoid sites")
    exclude_devices = DynamicModelMultipleChoiceField(queryset=Device.objects.all(), required=False, label="Avoid devices")
    exclude_cables = DynamicModelMultipleChoiceField(queryset=Cable.objects.all(), required=False, label="Avoid cables")
    waypoints = DynamicModelMultipleChoiceField(
        queryset=Site.objects.all(), required=False, label="Through sites",
        help_text="In the order chosen.",
    )

    fieldsets = (
        FieldSet("name", "description", name="Spectrum service"),
        FieldSet("a_device", "a_front_port", "a_position", name="A end"),
        FieldSet("z_device", "z_front_port", "z_position", name="Z end"),
        FieldSet("frequency_start", "frequency_end", "width", "z_to_a_frequency_start", "z_to_a_frequency_end", name="Spectrum"),
        FieldSet("k", "exclude_sites", "exclude_devices", "exclude_cables", "waypoints", name="Constraints"),
    )

    def __init__(self, *args, service=None, **kwargs):
        self.service = service
        super().__init__(*args, **kwargs)
        if service is not None:
            del self.fields["name"], self.fields["description"]
            self.fieldsets = self.fieldsets[1:]

    def clean(self):
        data = super().clean()
        start, end = data.get("frequency_start"), data.get("frequency_end")
        if (start is None) != (end is None):
            raise forms.ValidationError({"frequency_end": "Give both ends of the band, or neither."})
        if start is not None and start >= end:
            raise forms.ValidationError({"frequency_end": "The end of the band is above its start."})
        if start is None and not data.get("width"):
            raise forms.ValidationError({"width": "Give a band, or a width."})
        zs, ze = data.get("z_to_a_frequency_start"), data.get("z_to_a_frequency_end")
        if (zs is None) != (ze is None):
            raise forms.ValidationError({"z_to_a_frequency_end": "Give both ends of the Z→A band, or neither."})
        if zs is not None and start is None:
            raise forms.ValidationError({"z_to_a_frequency_start": "A Z→A band goes with an A→Z band."})
        if self.service is None and not data.get("name"):
            raise forms.ValidationError({"name": "The new service needs a name."})
        return data

    def routing_request(self):
        from .routing import Request

        d = self.cleaned_data
        band = (d["frequency_start"], d["frequency_end"]) if d.get("frequency_start") is not None else None
        z_to_a = (d["z_to_a_frequency_start"], d["z_to_a_frequency_end"]) if d.get("z_to_a_frequency_start") is not None else None
        # Waypoints in the order chosen: the order the browser sent them.
        order = [int(v) for v in self.data.getlist("waypoints")] if hasattr(self.data, "getlist") else []
        waypoints = sorted((s.pk for s in d.get("waypoints") or ()), key=lambda pk: order.index(pk) if pk in order else 0)
        return Request(
            a_port=d["a_front_port"].pk, z_port=d["z_front_port"].pk, a_position=d["a_position"],
            z_position=d["z_position"], band=band, z_to_a=z_to_a,
            width=int(d["width"] * 1000) if d.get("width") and band is None else None,
            k=d.get("k"),
            exclude_sites=frozenset(s.pk for s in d.get("exclude_sites") or ()),
            exclude_devices=frozenset(x.pk for x in d.get("exclude_devices") or ()),
            exclude_cables=frozenset(x.pk for x in d.get("exclude_cables") or ()),
            waypoints=tuple(waypoints),
            service=self.service.pk if self.service is not None else None,
        )


class DigitalRouteForm(forms.Form):
    """What to route for a digital service (docs/design/path-computation.md §8): its clients and signal, constraints."""

    name = forms.CharField(max_length=100, help_text="The new digital service's name; its transport signal and "
                                                     "spectrum service, when new, take it with -OTS and -OSS.")
    signal = forms.ChoiceField(
        choices=add_blank_choice(SignalChoices), required=False,
        help_text="The client signal. Empty: the one client signal both ends have.",
    )
    description = forms.CharField(max_length=200, required=False)
    a_device = _device_picker("A device")
    a_interface = DynamicModelChoiceField(
        queryset=Interface.objects.all(), label="A client interface", query_params={"device_id": "$a_device"}
    )
    z_device = _device_picker("Z device")
    z_interface = DynamicModelChoiceField(
        queryset=Interface.objects.all(), label="Z client interface", query_params={"device_id": "$z_device"}
    )
    k = forms.IntegerField(min_value=1, max_value=20, required=False, label="Routes", help_text="How many to offer, at most.")
    exclude_sites = DynamicModelMultipleChoiceField(queryset=Site.objects.all(), required=False, label="Avoid sites")
    exclude_devices = DynamicModelMultipleChoiceField(queryset=Device.objects.all(), required=False, label="Avoid devices")
    exclude_cables = DynamicModelMultipleChoiceField(queryset=Cable.objects.all(), required=False, label="Avoid cables")

    fieldsets = (
        FieldSet("name", "signal", "description", name="Digital service"),
        FieldSet("a_device", "a_interface", name="A end"),
        FieldSet("z_device", "z_interface", name="Z end"),
        FieldSet("k", "exclude_sites", "exclude_devices", "exclude_cables", name="Constraints (for a new spectrum service)"),
    )

    def clean(self):
        super().clean()
        from .digital import resolve_client_signal

        d = self.cleaned_data
        if d.get("a_interface") and d.get("z_interface"):
            d["signal"] = resolve_client_signal(d.get("signal"), d["a_interface"], d["z_interface"])
        return d

    def constraints(self):
        d = self.cleaned_data
        return {
            "exclude_sites": frozenset(x.pk for x in d.get("exclude_sites") or ()),
            "exclude_devices": frozenset(x.pk for x in d.get("exclude_devices") or ()),
            "exclude_cables": frozenset(x.pk for x in d.get("exclude_cables") or ()),
        }

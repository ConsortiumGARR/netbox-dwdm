import django_filters
from dcim.models import (
    Device,
    DeviceType,
    FrontPort,
    FrontPortTemplate,
    Interface,
    InterfaceTemplate,
    Location,
    Module,
    ModuleBay,
    ModuleBayTemplate,
    ModuleType,
    Rack,
    RearPort,
    RearPortTemplate,
    Site,
    VirtualChassis,
)
from django.db.models import Q
from netbox.filtersets import BaseFilterSet, NetBoxModelFilterSet
from utilities.filtersets import register_filterset

from . import models
from .choices import BlockTypeChoices, DirectionChoices, GridChoices, OduBlockKindChoices, SignalChoices


def _multiple_choice(field_name, queryset):
    return django_filters.ModelMultipleChoiceFilter(field_name=field_name, queryset=queryset)


@register_filterset
class OpticalBlockFilterSet(NetBoxModelFilterSet):
    device_type_id = _multiple_choice("device_type", DeviceType.objects.all())
    module_type_id = _multiple_choice("module_type", ModuleType.objects.all())
    block_type = django_filters.MultipleChoiceFilter(choices=BlockTypeChoices)
    grid = django_filters.MultipleChoiceFilter(choices=GridChoices)

    class Meta:
        model = models.OpticalBlock
        fields = ("id", "name", "description")

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(name__icontains=value) | Q(description__icontains=value))


@register_filterset
class DeviceOrModuleTypeOpticalPinFilterSet(NetBoxModelFilterSet):
    device_type_id = _multiple_choice("device_type", DeviceType.objects.all())
    module_type_id = _multiple_choice("module_type", ModuleType.objects.all())
    optical_block_id = _multiple_choice("optical_block", models.OpticalBlock.objects.all())
    front_port_template_id = _multiple_choice("front_port_template", FrontPortTemplate.objects.all())
    rear_port_template_id = _multiple_choice("rear_port_template", RearPortTemplate.objects.all())
    module_bay_template_id = _multiple_choice("module_bay_template", ModuleBayTemplate.objects.all())
    interface_template_id = _multiple_choice("interface_template", InterfaceTemplate.objects.all())
    direction = django_filters.MultipleChoiceFilter(choices=DirectionChoices)
    block_type = django_filters.MultipleChoiceFilter(field_name="optical_block__block_type", choices=BlockTypeChoices)
    # The pins of an installed unit: those its type describes. For the cross-connect pickers.
    device_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Device.objects.all(), method="filter_device", label="Device (pins of its type)"
    )
    module_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Module.objects.all(), method="filter_module", label="Module (pins of its type)"
    )

    class Meta:
        model = models.DeviceOrModuleTypeOpticalPin
        fields = ("id", "name", "port_position", "connector", "description")

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(
            Q(name__icontains=value)
            | Q(optical_block__name__icontains=value)
            | Q(connector__icontains=value)
            | Q(description__icontains=value)
        )

    def filter_device(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(device_type__in={device.device_type_id for device in value})

    def filter_module(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(module_type__in={module.module_type_id for module in value})


@register_filterset
class InternalOpticalLinkFilterSet(NetBoxModelFilterSet):
    device_type_id = _multiple_choice("source_pin__device_type", DeviceType.objects.all())
    module_type_id = _multiple_choice("source_pin__module_type", ModuleType.objects.all())
    source_pin_id = _multiple_choice("source_pin", models.DeviceOrModuleTypeOpticalPin.objects.all())
    target_pin_id = _multiple_choice("target_pin", models.DeviceOrModuleTypeOpticalPin.objects.all())
    pin_id = django_filters.ModelMultipleChoiceFilter(
        queryset=models.DeviceOrModuleTypeOpticalPin.objects.all(),
        method="filter_pin",
        label="Pin (either end)",
    )
    optical_block_id = django_filters.ModelMultipleChoiceFilter(
        queryset=models.OpticalBlock.objects.all(),
        method="filter_optical_block",
        label="Block (either end)",
    )

    class Meta:
        model = models.InternalOpticalLink
        fields = ("id", "description")

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(
            Q(source_pin__name__icontains=value)
            | Q(target_pin__name__icontains=value)
            | Q(description__icontains=value)
        )

    def filter_pin(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(Q(source_pin__in=value) | Q(target_pin__in=value))

    def filter_optical_block(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(Q(source_pin__optical_block__in=value) | Q(target_pin__optical_block__in=value))


@register_filterset
class TransceiverFilterSet(NetBoxModelFilterSet):
    device_type_id = _multiple_choice("interface_template__device_type", DeviceType.objects.all())
    module_type_id = _multiple_choice("interface_template__module_type", ModuleType.objects.all())
    interface_template_id = _multiple_choice("interface_template", InterfaceTemplate.objects.all())
    grid = django_filters.MultipleChoiceFilter(choices=GridChoices)
    # The transceiver an installed interface is: one of its type's, by name.
    interface_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Interface.objects.all(), method="filter_interface", label="Installed interface"
    )

    class Meta:
        model = models.Transceiver
        fields = ("id", "grid", "description")

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(
            Q(interface_template__name__icontains=value)
            | Q(interface_template__device_type__model__icontains=value)
            | Q(interface_template__module_type__model__icontains=value)
            | Q(description__icontains=value)
        )

    def filter_interface(self, queryset, name, value):
        if not value:
            return queryset
        from .digital import Digital

        digital = Digital()
        found = {t.pk for t in (digital.transceiver(i) for i in value) if t is not None}
        return queryset.filter(pk__in=found)


@register_filterset
class TransceiverModeFilterSet(NetBoxModelFilterSet):
    device_type_id = _multiple_choice("transceiver__interface_template__device_type", DeviceType.objects.all())
    module_type_id = _multiple_choice("transceiver__interface_template__module_type", ModuleType.objects.all())
    transceiver_id = _multiple_choice("transceiver", models.Transceiver.objects.all())
    signal = django_filters.MultipleChoiceFilter(choices=SignalChoices)

    class Meta:
        model = models.TransceiverMode
        fields = ("id", "name", "carrier_width", "description")

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(name__icontains=value) | Q(description__icontains=value))


@register_filterset
class OduBlockFilterSet(NetBoxModelFilterSet):
    device_type_id = _multiple_choice("device_type", DeviceType.objects.all())
    module_type_id = _multiple_choice("module_type", ModuleType.objects.all())
    kind = django_filters.MultipleChoiceFilter(choices=OduBlockKindChoices)
    client_signal = django_filters.MultipleChoiceFilter(choices=SignalChoices)

    class Meta:
        model = models.OduBlock
        fields = ("id", "name", "description")

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(name__icontains=value) | Q(description__icontains=value))


class CrossConnectFilterSet(NetBoxModelFilterSet):
    """What the optical cross-connects are filtered by: where they are set, and on what."""

    device_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Device.objects.all(), method="filter_device", label="Device (and its modules)"
    )
    module_id = _multiple_choice("module", Module.objects.all())
    site_id = django_filters.ModelMultipleChoiceFilter(queryset=Site.objects.all(), method="filter_site", label="Site")
    optical_block_id = _multiple_choice("source_pin__optical_block", models.OpticalBlock.objects.all())
    pin_id = django_filters.ModelMultipleChoiceFilter(
        queryset=models.DeviceOrModuleTypeOpticalPin.objects.all(), method="filter_pin", label="Pin (either end)"
    )
    source_pin_id = _multiple_choice("source_pin", models.DeviceOrModuleTypeOpticalPin.objects.all())
    target_pin_id = _multiple_choice("target_pin", models.DeviceOrModuleTypeOpticalPin.objects.all())

    def filter_device(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(Q(device__in=value) | Q(module__device__in=value))

    def filter_site(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(Q(device__site__in=value) | Q(module__device__site__in=value))

    def filter_pin(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(Q(source_pin__in=value) | Q(target_pin__in=value))

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(
            Q(description__icontains=value)
            | Q(device__name__icontains=value)
            | Q(module__device__name__icontains=value)
            | Q(source_pin__optical_block__name__icontains=value)
            | Q(source_pin__name__icontains=value)
            | Q(target_pin__name__icontains=value)
        )


@register_filterset
class OpticalCrossConnectFilterSet(CrossConnectFilterSet):
    spectrum_service_id = _multiple_choice("spectrum_services", models.OpticalSpectrumService.objects.all())

    class Meta:
        model = models.OpticalCrossConnect
        fields = ("id", "frequency_start", "frequency_end", "description")


@register_filterset
class DigitalCrossConnectFilterSet(NetBoxModelFilterSet):
    device_id = _multiple_choice("a_interface__device", Device.objects.all())
    site_id = _multiple_choice("a_interface__device__site", Site.objects.all())
    interface_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Interface.objects.all(), method="filter_interface", label="Interface (either end)"
    )
    a_interface_id = _multiple_choice("a_interface", Interface.objects.all())
    z_interface_id = _multiple_choice("z_interface", Interface.objects.all())

    class Meta:
        model = models.DigitalCrossConnect
        fields = ("id", "description")

    def filter_interface(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(Q(a_interface__in=value) | Q(z_interface__in=value))

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(
            Q(description__icontains=value)
            | Q(a_interface__device__name__icontains=value)
            | Q(a_interface__name__icontains=value)
            | Q(z_interface__name__icontains=value)
        )


#
# Services
#


def _ends(prefix_a, prefix_z):
    """Filter by the device or component at either end."""

    def method(self, queryset, name, value):
        if not value:
            return queryset
        field = "device" if name == "device_id" else None
        if field:
            return queryset.filter(Q(**{f"{prefix_a}__device__in": value}) | Q(**{f"{prefix_z}__device__in": value}))
        return queryset.filter(Q(**{f"{prefix_a}__in": value}) | Q(**{f"{prefix_z}__in": value}))

    return method


class ServiceFilterSet(NetBoxModelFilterSet):
    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        q = Q(description__icontains=value)
        if hasattr(self.Meta.model, "name"):
            q |= Q(name__icontains=value)
        return queryset.filter(q)


@register_filterset
class OpticalSpectrumServiceFilterSet(ServiceFilterSet):
    device_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Device.objects.all(), method="filter_ends", label="Device (either end)"
    )
    front_port_id = django_filters.ModelMultipleChoiceFilter(
        queryset=FrontPort.objects.all(), method="filter_ends", label="Add/drop port (either end)"
    )
    cross_connect_id = _multiple_choice("cross_connects", models.OpticalCrossConnect.objects.all())
    filter_ends = _ends("a_front_port", "z_front_port")

    class Meta:
        model = models.OpticalSpectrumService
        fields = ("id", "name", "frequency_start", "frequency_end", "z_to_a_frequency_start", "z_to_a_frequency_end",
                  "description")


@register_filterset
class OpticalTransportSignalFilterSet(ServiceFilterSet):
    spectrum_service_id = _multiple_choice("spectrum_service", models.OpticalSpectrumService.objects.all())
    mode_id = _multiple_choice("mode", models.TransceiverMode.objects.all())
    digital_service_id = django_filters.ModelMultipleChoiceFilter(
        queryset=models.OpticalDigitalService.objects.all(), method="filter_digital_services",
        label="Digital service (carried)",
    )
    device_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Device.objects.all(), method="filter_ends", label="Device (either end)"
    )
    interface_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Interface.objects.all(), method="filter_ends", label="Interface (either end)"
    )
    filter_ends = _ends("a_interface", "z_interface")

    class Meta:
        model = models.OpticalTransportSignal
        fields = ("id", "name", "central_frequency", "description")

    def filter_digital_services(self, queryset, name, value):
        """The transport signals the services' walks cross (worked out, not stored)."""
        if not value:
            return queryset
        from .digital import Digital, transport_signals_of

        digital = Digital()
        crossed = set()
        for service in value:
            crossed |= set(transport_signals_of(service, digital).values_list("pk", flat=True))
        return queryset.filter(pk__in=crossed)


@register_filterset
class OpticalDigitalServiceFilterSet(ServiceFilterSet):
    signal = django_filters.MultipleChoiceFilter(choices=SignalChoices)
    transport_signal_id = django_filters.ModelMultipleChoiceFilter(
        queryset=models.OpticalTransportSignal.objects.all(), method="filter_transport_signals",
        label="Transport signal (carrying it)",
    )
    device_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Device.objects.all(), method="filter_ends", label="Device (either end)"
    )
    interface_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Interface.objects.all(), method="filter_ends", label="Interface (either end)"
    )
    filter_ends = _ends("a_interface", "z_interface")

    class Meta:
        model = models.OpticalDigitalService
        fields = ("id", "name", "description")

    def filter_transport_signals(self, queryset, name, value):
        """The digital services whose walk crosses the transport signals (worked out, not stored)."""
        if not value:
            return queryset
        from .digital import Digital, digital_services_of

        digital = Digital()
        carried = set()
        for signal in value:
            carried |= set(digital_services_of(signal, digital).values_list("pk", flat=True))
        return queryset.filter(pk__in=carried)


@register_filterset
class OpticalLayoutFilterSet(NetBoxModelFilterSet):
    device_type_id = _multiple_choice("device_type", DeviceType.objects.all())
    module_type_id = _multiple_choice("module_type", ModuleType.objects.all())

    class Meta:
        model = models.OpticalLayout
        fields = ("id",)

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(device_type__model__icontains=value) | Q(module_type__model__icontains=value))


@register_filterset
class SiteDiagramLayoutFilterSet(NetBoxModelFilterSet):
    site_id = _multiple_choice("site", Site.objects.all())
    location_id = _multiple_choice("location", Location.objects.all())
    rack_id = _multiple_choice("rack", Rack.objects.all())
    virtual_chassis_id = _multiple_choice("virtual_chassis", VirtualChassis.objects.all())

    class Meta:
        model = models.SiteDiagramLayout
        fields = ("id", "name")

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(
            Q(name__icontains=value) | Q(site__name__icontains=value) | Q(location__name__icontains=value) | Q(rack__name__icontains=value)
            | Q(virtual_chassis__name__icontains=value)
        )


#
# Installed pins
#


@register_filterset
class DeviceOrModuleOpticalPinFilterSet(BaseFilterSet):
    q = django_filters.CharFilter(method="search", label="Search")
    device_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Device.objects.all(), method="filter_device", label="Device (and its modules)"
    )
    module_id = _multiple_choice("module", Module.objects.all())
    pin_id = _multiple_choice("pin", models.DeviceOrModuleTypeOpticalPin.objects.all())
    front_port_id = _multiple_choice("front_port", FrontPort.objects.all())
    rear_port_id = _multiple_choice("rear_port", RearPort.objects.all())
    interface_id = _multiple_choice("interface", Interface.objects.all())
    module_bay_id = _multiple_choice("module_bay", ModuleBay.objects.all())
    direction = django_filters.MultipleChoiceFilter(choices=DirectionChoices)

    class Meta:
        model = models.DeviceOrModuleOpticalPin
        fields = ("id", "position", "direction")

    def filter_device(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(Q(device__in=value) | Q(module__device__in=value))

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(
            Q(pin__name__icontains=value) | Q(front_port__name__icontains=value) | Q(rear_port__name__icontains=value)
            | Q(interface__name__icontains=value) | Q(device__name__icontains=value)
            | Q(module__device__name__icontains=value)
        )


@register_filterset
class SpectrumClaimFilterSet(BaseFilterSet):
    spectrum_service_id = _multiple_choice("spectrum_service", models.OpticalSpectrumService.objects.all())
    pin_id = _multiple_choice("pin", models.DeviceOrModuleOpticalPin.objects.all())
    device_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Device.objects.all(), method="filter_device", label="Device (and its modules)"
    )
    front_port_id = _multiple_choice("pin__front_port", FrontPort.objects.all())
    rear_port_id = _multiple_choice("pin__rear_port", RearPort.objects.all())
    interface_id = _multiple_choice("pin__interface", Interface.objects.all())
    installed_device_id = _multiple_choice("pin__device", Device.objects.all())
    installed_module_id = _multiple_choice("pin__module", Module.objects.all())
    type_pin_id = _multiple_choice("pin__pin", models.DeviceOrModuleTypeOpticalPin.objects.all())

    class Meta:
        model = models.SpectrumClaim
        fields = ("id", "frequency_start", "frequency_end", "from_a", "root")

    def filter_device(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(Q(pin__device__in=value) | Q(pin__module__device__in=value))

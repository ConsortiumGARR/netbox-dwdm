from typing import TYPE_CHECKING, Annotated

import strawberry
import strawberry_django
from netbox.graphql.filters import BaseModelFilter, NetBoxModelFilter
from strawberry.scalars import ID
from strawberry_django import BaseFilterLookup, FilterLookup, StrFilterLookup

from .. import models

if TYPE_CHECKING:
    from dcim.graphql.filters import (
        DeviceFilter,
        DeviceTypeFilter,
        FrontPortTemplateFilter,
        InterfaceFilter,
        InterfaceTemplateFilter,
        LocationFilter,
        ModuleBayTemplateFilter,
        ModuleFilter,
        ModuleTypeFilter,
        RackFilter,
        RearPortTemplateFilter,
        SiteFilter,
        VirtualChassisFilter,
    )

    from .enums import (
        OpticalBlockTypeEnum,
        OpticalDirectionEnum,
        OpticalGridEnum,
        OduBlockKindEnum,
        TransceiverSignalEnum,
    )

DCIM = "dcim.graphql.filters"
HERE = "netbox_dwdm.graphql.filters"
ENUMS = "netbox_dwdm.graphql.enums"


@strawberry_django.filter_type(models.OpticalBlock, lookups=True)
class OpticalBlockFilter(NetBoxModelFilter):
    device_type: Annotated["DeviceTypeFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    device_type_id: ID | None = strawberry_django.filter_field()
    module_type: Annotated["ModuleTypeFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    module_type_id: ID | None = strawberry_django.filter_field()
    name: StrFilterLookup | None = strawberry_django.filter_field()
    block_type: (
        BaseFilterLookup[Annotated["OpticalBlockTypeEnum", strawberry.lazy(ENUMS)]] | None
    ) = strawberry_django.filter_field()
    grid: BaseFilterLookup[Annotated["OpticalGridEnum", strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    description: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.DeviceOrModuleTypeOpticalPin, lookups=True)
class DeviceOrModuleTypeOpticalPinFilter(NetBoxModelFilter):
    device_type: Annotated["DeviceTypeFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    device_type_id: ID | None = strawberry_django.filter_field()
    module_type: Annotated["ModuleTypeFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    module_type_id: ID | None = strawberry_django.filter_field()
    optical_block: Annotated["OpticalBlockFilter", strawberry.lazy(HERE)] | None = strawberry_django.filter_field()
    optical_block_id: ID | None = strawberry_django.filter_field()
    name: StrFilterLookup | None = strawberry_django.filter_field()
    direction: BaseFilterLookup[Annotated["OpticalDirectionEnum", strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    passband_start: FilterLookup[int] | None = strawberry_django.filter_field()
    passband_end: FilterLookup[int] | None = strawberry_django.filter_field()
    front_port_template: Annotated["FrontPortTemplateFilter", strawberry.lazy(DCIM)] | None = (
        strawberry_django.filter_field()
    )
    front_port_template_id: ID | None = strawberry_django.filter_field()
    rear_port_template: Annotated["RearPortTemplateFilter", strawberry.lazy(DCIM)] | None = (
        strawberry_django.filter_field()
    )
    rear_port_template_id: ID | None = strawberry_django.filter_field()
    port_position: FilterLookup[int] | None = strawberry_django.filter_field()
    module_bay_template: Annotated["ModuleBayTemplateFilter", strawberry.lazy(DCIM)] | None = (
        strawberry_django.filter_field()
    )
    module_bay_template_id: ID | None = strawberry_django.filter_field()
    connector: StrFilterLookup | None = strawberry_django.filter_field()
    interface_template: Annotated["InterfaceTemplateFilter", strawberry.lazy(DCIM)] | None = (
        strawberry_django.filter_field()
    )
    interface_template_id: ID | None = strawberry_django.filter_field()
    description: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.InternalOpticalLink, lookups=True)
class InternalOpticalLinkFilter(NetBoxModelFilter):
    source_pin: Annotated["DeviceOrModuleTypeOpticalPinFilter", strawberry.lazy(HERE)] | None = strawberry_django.filter_field()
    source_pin_id: ID | None = strawberry_django.filter_field()
    target_pin: Annotated["DeviceOrModuleTypeOpticalPinFilter", strawberry.lazy(HERE)] | None = strawberry_django.filter_field()
    target_pin_id: ID | None = strawberry_django.filter_field()
    description: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.Transceiver, lookups=True)
class TransceiverFilter(NetBoxModelFilter):
    interface_template: Annotated["InterfaceTemplateFilter", strawberry.lazy(DCIM)] | None = (
        strawberry_django.filter_field()
    )
    interface_template_id: ID | None = strawberry_django.filter_field()
    grid: BaseFilterLookup[Annotated["OpticalGridEnum", strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    tuning_range_start: FilterLookup[int] | None = strawberry_django.filter_field()
    tuning_range_end: FilterLookup[int] | None = strawberry_django.filter_field()
    description: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.OduBlock, lookups=True)
class OduBlockFilter(NetBoxModelFilter):
    device_type: Annotated["DeviceTypeFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    device_type_id: ID | None = strawberry_django.filter_field()
    module_type: Annotated["ModuleTypeFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    module_type_id: ID | None = strawberry_django.filter_field()
    name: StrFilterLookup | None = strawberry_django.filter_field()
    kind: BaseFilterLookup[Annotated["OduBlockKindEnum", strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    client_signal: BaseFilterLookup[Annotated["TransceiverSignalEnum", strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    description: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.TransceiverMode, lookups=True)
class TransceiverModeFilter(NetBoxModelFilter):
    transceiver: Annotated["TransceiverFilter", strawberry.lazy(HERE)] | None = strawberry_django.filter_field()
    transceiver_id: ID | None = strawberry_django.filter_field()
    name: StrFilterLookup | None = strawberry_django.filter_field()
    signal: BaseFilterLookup[Annotated["TransceiverSignalEnum", strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    carrier_width: FilterLookup[int] | None = strawberry_django.filter_field()
    description: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.OpticalCrossConnect, lookups=True)
class OpticalCrossConnectFilter(NetBoxModelFilter):
    device: Annotated["DeviceFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    device_id: ID | None = strawberry_django.filter_field()
    module: Annotated["ModuleFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    module_id: ID | None = strawberry_django.filter_field()
    source_pin: Annotated["DeviceOrModuleTypeOpticalPinFilter", strawberry.lazy(HERE)] | None = strawberry_django.filter_field()
    source_pin_id: ID | None = strawberry_django.filter_field()
    target_pin: Annotated["DeviceOrModuleTypeOpticalPinFilter", strawberry.lazy(HERE)] | None = strawberry_django.filter_field()
    target_pin_id: ID | None = strawberry_django.filter_field()
    frequency_start: FilterLookup[int] | None = strawberry_django.filter_field()
    frequency_end: FilterLookup[int] | None = strawberry_django.filter_field()
    description: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.DigitalCrossConnect, lookups=True)
class DigitalCrossConnectFilter(NetBoxModelFilter):
    a_interface: Annotated["InterfaceFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    a_interface_id: ID | None = strawberry_django.filter_field()
    z_interface: Annotated["InterfaceFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    z_interface_id: ID | None = strawberry_django.filter_field()
    description: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.OpticalSpectrumService, lookups=True)
class OpticalSpectrumServiceFilter(NetBoxModelFilter):
    name: StrFilterLookup | None = strawberry_django.filter_field()
    frequency_start: FilterLookup[int] | None = strawberry_django.filter_field()
    frequency_end: FilterLookup[int] | None = strawberry_django.filter_field()
    z_to_a_frequency_start: FilterLookup[int] | None = strawberry_django.filter_field()
    z_to_a_frequency_end: FilterLookup[int] | None = strawberry_django.filter_field()
    a_front_port_id: ID | None = strawberry_django.filter_field()
    z_front_port_id: ID | None = strawberry_django.filter_field()
    description: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.OpticalTransportSignal, lookups=True)
class OpticalTransportSignalFilter(NetBoxModelFilter):
    name: StrFilterLookup | None = strawberry_django.filter_field()
    spectrum_service: Annotated["OpticalSpectrumServiceFilter", strawberry.lazy(HERE)] | None = (
        strawberry_django.filter_field()
    )
    spectrum_service_id: ID | None = strawberry_django.filter_field()
    mode_id: ID | None = strawberry_django.filter_field()
    central_frequency: FilterLookup[int] | None = strawberry_django.filter_field()
    a_interface_id: ID | None = strawberry_django.filter_field()
    z_interface_id: ID | None = strawberry_django.filter_field()
    description: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.OpticalDigitalService, lookups=True)
class OpticalDigitalServiceFilter(NetBoxModelFilter):
    name: StrFilterLookup | None = strawberry_django.filter_field()
    signal: BaseFilterLookup[Annotated["TransceiverSignalEnum", strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    a_interface_id: ID | None = strawberry_django.filter_field()
    z_interface_id: ID | None = strawberry_django.filter_field()
    description: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.OpticalLayout, lookups=True)
class OpticalLayoutFilter(NetBoxModelFilter):
    device_type: Annotated["DeviceTypeFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    device_type_id: ID | None = strawberry_django.filter_field()
    module_type: Annotated["ModuleTypeFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    module_type_id: ID | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.SiteDiagramLayout, lookups=True)
class SiteDiagramLayoutFilter(NetBoxModelFilter):
    name: StrFilterLookup | None = strawberry_django.filter_field()
    site: Annotated["SiteFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    site_id: ID | None = strawberry_django.filter_field()
    location: Annotated["LocationFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    location_id: ID | None = strawberry_django.filter_field()
    rack: Annotated["RackFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    rack_id: ID | None = strawberry_django.filter_field()
    virtual_chassis: Annotated["VirtualChassisFilter", strawberry.lazy(DCIM)] | None = strawberry_django.filter_field()
    virtual_chassis_id: ID | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.DeviceOrModuleOpticalPin, lookups=True)
class DeviceOrModuleOpticalPinFilter(BaseModelFilter):
    device_id: ID | None = strawberry_django.filter_field()
    module_id: ID | None = strawberry_django.filter_field()
    pin_id: ID | None = strawberry_django.filter_field()
    front_port_id: ID | None = strawberry_django.filter_field()
    rear_port_id: ID | None = strawberry_django.filter_field()
    interface_id: ID | None = strawberry_django.filter_field()
    module_bay_id: ID | None = strawberry_django.filter_field()
    position: FilterLookup[int] | None = strawberry_django.filter_field()
    direction: BaseFilterLookup[Annotated["OpticalDirectionEnum", strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )


@strawberry_django.filter_type(models.SpectrumClaim, lookups=True)
class SpectrumClaimFilter(BaseModelFilter):
    pin_id: ID | None = strawberry_django.filter_field()
    spectrum_service_id: ID | None = strawberry_django.filter_field()
    frequency_start: FilterLookup[int] | None = strawberry_django.filter_field()
    frequency_end: FilterLookup[int] | None = strawberry_django.filter_field()
    from_a: FilterLookup[bool] | None = strawberry_django.filter_field()
    root: FilterLookup[bool] | None = strawberry_django.filter_field()

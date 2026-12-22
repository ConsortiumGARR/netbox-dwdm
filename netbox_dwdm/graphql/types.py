from typing import TYPE_CHECKING, Annotated

import strawberry
import strawberry_django
from netbox.graphql.types import BaseObjectType, NetBoxObjectType

from .. import models
from . import filters

if TYPE_CHECKING:
    from dcim.graphql.types import (
        DeviceType,
        DeviceTypeType,
        FrontPortTemplateType,
        FrontPortType,
        InterfaceTemplateType,
        InterfaceType,
        LocationType,
        ModuleBayTemplateType,
        ModuleBayType,
        ModuleType,
        ModuleTypeType,
        RackType,
        RearPortTemplateType,
        RearPortType,
        SiteType,
        VirtualChassisType,
    )

DCIM = "dcim.graphql.types"
HERE = "netbox_dwdm.graphql.types"

# `_name` is the hidden natural-sort key NetBox keeps next to `name`; it is not part of the API.


@strawberry_django.type(models.OpticalBlock, exclude=["_name"], filters=filters.OpticalBlockFilter)
class OpticalBlockType(NetBoxObjectType):
    device_type: Annotated["DeviceTypeType", strawberry.lazy(DCIM)] | None
    module_type: Annotated["ModuleTypeType", strawberry.lazy(DCIM)] | None
    pins: list[Annotated["DeviceOrModuleTypeOpticalPinType", strawberry.lazy(HERE)]]


@strawberry_django.type(models.DeviceOrModuleTypeOpticalPin, exclude=["_name"], filters=filters.DeviceOrModuleTypeOpticalPinFilter)
class DeviceOrModuleTypeOpticalPinType(NetBoxObjectType):
    device_type: Annotated["DeviceTypeType", strawberry.lazy(DCIM)] | None
    module_type: Annotated["ModuleTypeType", strawberry.lazy(DCIM)] | None
    optical_block: Annotated["OpticalBlockType", strawberry.lazy(HERE)] | None
    front_port_template: Annotated["FrontPortTemplateType", strawberry.lazy(DCIM)] | None
    rear_port_template: Annotated["RearPortTemplateType", strawberry.lazy(DCIM)] | None
    module_bay_template: Annotated["ModuleBayTemplateType", strawberry.lazy(DCIM)] | None
    interface_template: Annotated["InterfaceTemplateType", strawberry.lazy(DCIM)] | None
    links_from: list[Annotated["InternalOpticalLinkType", strawberry.lazy(HERE)]]
    links_to: list[Annotated["InternalOpticalLinkType", strawberry.lazy(HERE)]]


@strawberry_django.type(models.InternalOpticalLink, fields="__all__", filters=filters.InternalOpticalLinkFilter)
class InternalOpticalLinkType(NetBoxObjectType):
    source_pin: Annotated["DeviceOrModuleTypeOpticalPinType", strawberry.lazy(HERE)]
    target_pin: Annotated["DeviceOrModuleTypeOpticalPinType", strawberry.lazy(HERE)]


@strawberry_django.type(models.Transceiver, fields="__all__", filters=filters.TransceiverFilter)
class TransceiverType(NetBoxObjectType):
    interface_template: Annotated["InterfaceTemplateType", strawberry.lazy(DCIM)]
    modes: list[Annotated["TransceiverModeType", strawberry.lazy(HERE)]]


@strawberry_django.type(models.OduBlock, exclude=["_name"], filters=filters.OduBlockFilter)
class OduBlockType(NetBoxObjectType):
    device_type: Annotated["DeviceTypeType", strawberry.lazy(DCIM)] | None
    module_type: Annotated["ModuleTypeType", strawberry.lazy(DCIM)] | None
    line_interface_template: Annotated["InterfaceTemplateType", strawberry.lazy(DCIM)] | None
    line_module_bay_template: Annotated["ModuleBayTemplateType", strawberry.lazy(DCIM)] | None
    interface_templates: list[Annotated["InterfaceTemplateType", strawberry.lazy(DCIM)]]
    module_bay_templates: list[Annotated["ModuleBayTemplateType", strawberry.lazy(DCIM)]]


@strawberry_django.type(models.TransceiverMode, fields="__all__", filters=filters.TransceiverModeFilter)
class TransceiverModeType(NetBoxObjectType):
    transceiver: Annotated["TransceiverType", strawberry.lazy(HERE)]

    @strawberry_django.field
    def signal_summary(self) -> str:
        return self.signal_summary


@strawberry_django.type(models.OpticalCrossConnect, fields="__all__", filters=filters.OpticalCrossConnectFilter)
class OpticalCrossConnectType(NetBoxObjectType):
    device: Annotated["DeviceType", strawberry.lazy(DCIM)] | None
    module: Annotated["ModuleType", strawberry.lazy(DCIM)] | None
    source_pin: Annotated["DeviceOrModuleTypeOpticalPinType", strawberry.lazy(HERE)]
    target_pin: Annotated["DeviceOrModuleTypeOpticalPinType", strawberry.lazy(HERE)]
    spectrum_services: list[Annotated["OpticalSpectrumServiceType", strawberry.lazy(HERE)]]


@strawberry_django.type(models.DigitalCrossConnect, fields="__all__", filters=filters.DigitalCrossConnectFilter)
class DigitalCrossConnectType(NetBoxObjectType):
    a_interface: Annotated["InterfaceType", strawberry.lazy(DCIM)]
    z_interface: Annotated["InterfaceType", strawberry.lazy(DCIM)]
    a_tributary_slots: list[int]
    z_tributary_slots: list[int]


@strawberry_django.type(models.OpticalSpectrumService, fields="__all__", filters=filters.OpticalSpectrumServiceFilter)
class OpticalSpectrumServiceType(NetBoxObjectType):
    a_front_port: Annotated["FrontPortType", strawberry.lazy(DCIM)]
    z_front_port: Annotated["FrontPortType", strawberry.lazy(DCIM)]
    transport_signals: list[Annotated["OpticalTransportSignalType", strawberry.lazy(HERE)]]
    cross_connects: list[Annotated["OpticalCrossConnectType", strawberry.lazy(HERE)]]


@strawberry_django.type(models.OpticalTransportSignal, fields="__all__", filters=filters.OpticalTransportSignalFilter)
class OpticalTransportSignalType(NetBoxObjectType):
    spectrum_service: Annotated["OpticalSpectrumServiceType", strawberry.lazy(HERE)]
    mode: Annotated["TransceiverModeType", strawberry.lazy(HERE)]
    a_interface: Annotated["InterfaceType", strawberry.lazy(DCIM)]
    z_interface: Annotated["InterfaceType", strawberry.lazy(DCIM)]

    @strawberry_django.field
    def capacity(self) -> str:
        return self.capacity

    @strawberry_django.field(description="The digital services whose walk crosses it: worked out, read-only.")
    def digital_services(self) -> list[Annotated["OpticalDigitalServiceType", strawberry.lazy(HERE)]]:
        return list(self.digital_services)


@strawberry_django.type(models.OpticalDigitalService, fields="__all__", filters=filters.OpticalDigitalServiceFilter)
class OpticalDigitalServiceType(NetBoxObjectType):
    a_interface: Annotated["InterfaceType", strawberry.lazy(DCIM)]
    z_interface: Annotated["InterfaceType", strawberry.lazy(DCIM)]

    @strawberry_django.field(description="The transport signals its walk crosses: worked out, read-only.")
    def transport_signals(self) -> list[Annotated["OpticalTransportSignalType", strawberry.lazy(HERE)]]:
        return list(self.transport_signals)


@strawberry_django.type(models.OpticalLayout, fields="__all__", filters=filters.OpticalLayoutFilter)
class OpticalLayoutType(NetBoxObjectType):
    device_type: Annotated["DeviceTypeType", strawberry.lazy(DCIM)] | None
    module_type: Annotated["ModuleTypeType", strawberry.lazy(DCIM)] | None


@strawberry_django.type(models.SiteDiagramLayout, fields="__all__", filters=filters.SiteDiagramLayoutFilter)
class SiteDiagramLayoutType(NetBoxObjectType):
    site: Annotated["SiteType", strawberry.lazy(DCIM)] | None
    location: Annotated["LocationType", strawberry.lazy(DCIM)] | None
    rack: Annotated["RackType", strawberry.lazy(DCIM)] | None
    virtual_chassis: Annotated["VirtualChassisType", strawberry.lazy(DCIM)] | None


@strawberry_django.type(models.DeviceOrModuleOpticalPin, fields="__all__", filters=filters.DeviceOrModuleOpticalPinFilter)
class DeviceOrModuleOpticalPinType(BaseObjectType):
    device: Annotated["DeviceType", strawberry.lazy(DCIM)] | None
    module: Annotated["ModuleType", strawberry.lazy(DCIM)] | None
    pin: Annotated["DeviceOrModuleTypeOpticalPinType", strawberry.lazy(HERE)] | None
    front_port: Annotated["FrontPortType", strawberry.lazy(DCIM)] | None
    rear_port: Annotated["RearPortType", strawberry.lazy(DCIM)] | None
    interface: Annotated["InterfaceType", strawberry.lazy(DCIM)] | None
    module_bay: Annotated["ModuleBayType", strawberry.lazy(DCIM)] | None
    claims: list[Annotated["SpectrumClaimType", strawberry.lazy(HERE)]]

    @strawberry_django.field
    def free_spectrum(self) -> strawberry.scalars.JSON:
        """The spectrum still free on it, as [{start, end}] in MHz (null: unbounded)."""
        from ..spectrum import free

        return [band.as_dict() for band in free(self.pk)]


@strawberry_django.type(models.SpectrumClaim, fields="__all__", filters=filters.SpectrumClaimFilter)
class SpectrumClaimType(BaseObjectType):
    pin: Annotated["DeviceOrModuleOpticalPinType", strawberry.lazy(HERE)]
    spectrum_service: Annotated["OpticalSpectrumServiceType", strawberry.lazy(HERE)]
    parent: Annotated["SpectrumClaimType", strawberry.lazy(HERE)] | None

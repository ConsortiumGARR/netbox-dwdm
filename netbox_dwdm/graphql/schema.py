import strawberry
import strawberry_django

from .types import (
    DigitalCrossConnectType,
    InternalOpticalLinkType,
    OpticalBlockType,
    OpticalCrossConnectType,
    OpticalDigitalServiceType,
    OpticalLayoutType,
    DeviceOrModuleOpticalPinType,
    DeviceOrModuleTypeOpticalPinType,
    OpticalSpectrumServiceType,
    OpticalTransportSignalType,
    SiteDiagramLayoutType,
    SpectrumClaimType,
    TransceiverModeType,
    TransceiverType,
    OduBlockType,
)


# Fields carry the plugin's name so they never clash with NetBox's own.
@strawberry.type(name="Query")
class NetBoxDWDMQuery:
    netbox_dwdm_optical_block: OpticalBlockType = strawberry_django.field()
    netbox_dwdm_optical_block_list: list[OpticalBlockType] = strawberry_django.field()

    netbox_dwdm_device_or_module_type_optical_pin: DeviceOrModuleTypeOpticalPinType = strawberry_django.field()
    netbox_dwdm_device_or_module_type_optical_pin_list: list[DeviceOrModuleTypeOpticalPinType] = strawberry_django.field()

    netbox_dwdm_device_or_module_optical_pin: DeviceOrModuleOpticalPinType = strawberry_django.field()
    netbox_dwdm_device_or_module_optical_pin_list: list[DeviceOrModuleOpticalPinType] = strawberry_django.field()

    netbox_dwdm_spectrum_claim: SpectrumClaimType = strawberry_django.field()
    netbox_dwdm_spectrum_claim_list: list[SpectrumClaimType] = strawberry_django.field()

    netbox_dwdm_internal_optical_link: InternalOpticalLinkType = strawberry_django.field()
    netbox_dwdm_internal_optical_link_list: list[InternalOpticalLinkType] = strawberry_django.field()

    netbox_dwdm_transceiver: TransceiverType = strawberry_django.field()
    netbox_dwdm_transceiver_list: list[TransceiverType] = strawberry_django.field()

    netbox_dwdm_odu_block: OduBlockType = strawberry_django.field()
    netbox_dwdm_odu_block_list: list[OduBlockType] = strawberry_django.field()

    netbox_dwdm_transceiver_mode: TransceiverModeType = strawberry_django.field()
    netbox_dwdm_transceiver_mode_list: list[TransceiverModeType] = strawberry_django.field()

    netbox_dwdm_optical_cross_connect: OpticalCrossConnectType = strawberry_django.field()
    netbox_dwdm_optical_cross_connect_list: list[OpticalCrossConnectType] = strawberry_django.field()

    netbox_dwdm_digital_cross_connect: DigitalCrossConnectType = strawberry_django.field()
    netbox_dwdm_digital_cross_connect_list: list[DigitalCrossConnectType] = strawberry_django.field()

    netbox_dwdm_optical_spectrum_service: OpticalSpectrumServiceType = strawberry_django.field()
    netbox_dwdm_optical_spectrum_service_list: list[OpticalSpectrumServiceType] = strawberry_django.field()


    netbox_dwdm_optical_transport_signal: OpticalTransportSignalType = strawberry_django.field()
    netbox_dwdm_optical_transport_signal_list: list[OpticalTransportSignalType] = strawberry_django.field()

    netbox_dwdm_optical_digital_service: OpticalDigitalServiceType = strawberry_django.field()
    netbox_dwdm_optical_digital_service_list: list[OpticalDigitalServiceType] = strawberry_django.field()

    netbox_dwdm_optical_layout: OpticalLayoutType = strawberry_django.field()
    netbox_dwdm_optical_layout_list: list[OpticalLayoutType] = strawberry_django.field()

    netbox_dwdm_site_diagram_layout: SiteDiagramLayoutType = strawberry_django.field()
    netbox_dwdm_site_diagram_layout_list: list[SiteDiagramLayoutType] = strawberry_django.field()

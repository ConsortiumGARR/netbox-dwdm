"""Fields this plugin adds to NetBox's own GraphQL types."""

from typing import TYPE_CHECKING, Annotated

import strawberry
import strawberry_django
from utilities.querysets import RestrictedPrefetch

from . import models

if TYPE_CHECKING:
    from .graphql.types import OpticalBlockType, DeviceOrModuleTypeOpticalPinType

HERE = "netbox_dwdm.graphql.types"
OpticalBlockList = list[Annotated["OpticalBlockType", strawberry.lazy(HERE)]]
DeviceOrModuleTypeOpticalPinList = list[Annotated["DeviceOrModuleTypeOpticalPinType", strawberry.lazy(HERE)]]


def _restricted(related_name, model):
    """Prefetch only the related objects the requesting user may view."""
    return lambda info: RestrictedPrefetch(
        related_name, info.context.request.user, "view", queryset=model.objects.all()
    )


@strawberry.type
class HardwareTypeExtension:
    """Blocks and pins of a device type or module type."""

    @strawberry_django.field(prefetch_related=_restricted("opticalblocks", models.OpticalBlock))
    def optical_blocks(self) -> OpticalBlockList:
        return self.opticalblocks.all()

    @strawberry_django.field(prefetch_related=_restricted("deviceormoduletypeopticalpins", models.DeviceOrModuleTypeOpticalPin))
    def device_or_module_type_optical_pins(self) -> DeviceOrModuleTypeOpticalPinList:
        return self.deviceormoduletypeopticalpins.all()


@strawberry.type
class DeviceTypeOpticalExtension(HardwareTypeExtension):
    models = ["dcim.devicetype"]


@strawberry.type
class ModuleTypeOpticalExtension(HardwareTypeExtension):
    models = ["dcim.moduletype"]


@strawberry.type
class PinsExtension:
    """The pins that surface on a front port or face a module bay."""

    @strawberry_django.field(prefetch_related=_restricted("deviceormoduletypeopticalpins", models.DeviceOrModuleTypeOpticalPin))
    def device_or_module_type_optical_pins(self) -> DeviceOrModuleTypeOpticalPinList:
        return self.deviceormoduletypeopticalpins.all()


@strawberry.type
class FrontPortTemplateOpticalExtension(PinsExtension):
    models = ["dcim.frontporttemplate"]


@strawberry.type
class ModuleBayTemplateOpticalExtension(PinsExtension):
    models = ["dcim.modulebaytemplate"]


type_extensions = [
    DeviceTypeOpticalExtension,
    ModuleTypeOpticalExtension,
    FrontPortTemplateOpticalExtension,
    ModuleBayTemplateOpticalExtension,
]
filter_extensions = []

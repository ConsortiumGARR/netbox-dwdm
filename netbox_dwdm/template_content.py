"""On NetBox's port and interface pages: what each fibre carries, and what is still free on it."""

from netbox.plugins import PluginTemplateExtension

from .models import DeviceOrModuleOpticalPin
from .spectrum import free, occupied

FIELD = {"dcim.frontport": "front_port", "dcim.rearport": "rear_port", "dcim.interface": "interface"}


class PortSpectrum(PluginTemplateExtension):
    models = list(FIELD)

    def right_page(self):
        obj = self.context["object"]
        field = FIELD[obj._meta.label_lower]
        rows = DeviceOrModuleOpticalPin.objects.filter(**{field: obj}).select_related("pin").order_by(
            "position", "direction"
        )
        if not rows:
            return ""
        fibres = [{"row": row, "occupied": occupied(row), "free": free(row.pk)} for row in rows]
        return self.render("netbox_dwdm/inc/port_spectrum.html", extra_context={"fibres": fibres})


template_extensions = [PortSpectrum]

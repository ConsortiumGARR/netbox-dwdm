"""
The saved Optical Internals diagrams of the Acme types: loads them from `optical-layouts.yaml`, or
writes there the ones saved in NetBox. A layout names what it places by id, which no two databases
share; the file names it: `block:add-wss`, `pin:add-wss.S1`, `port:dcim.frontport:LINE {module}/1`.

Run it in the NetBox container (here the develop stack's), after importing the types:

    C=netbox_dwdm-netbox-1
    docker cp develop/seed/acme $C:/tmp/
    docker exec $C python /opt/netbox/netbox/manage.py shell -c "exec(open('/tmp/acme/optical_layouts.py').read()); load()"

To keep the layouts saved in NetBox instead, call `save()` in place of `load()`, then:

    docker cp $C:/tmp/acme/optical-layouts.yaml develop/seed/acme/
"""

import yaml
from dcim.models import DeviceType, ModuleType

from netbox_dwdm.models import DeviceOrModuleTypeOpticalPin, InternalOpticalLink, OduBlock, OpticalBlock, OpticalLayout
from netbox_dwdm.panels import odu_pin_id, odu_ports

FILE = "/tmp/acme/optical-layouts.yaml"


def names(field, hardware_type):
    """What a layout of the type can place: {its key by id: its key by name}."""
    this_type = {field: hardware_type}
    found, pins = {}, {}
    for block in OpticalBlock.objects.filter(**this_type):
        found[f"block:{block.pk}"] = f"block:{block.name}"
    for pin in DeviceOrModuleTypeOpticalPin.objects.filter(**this_type).select_related("optical_block", "module_bay_template"):
        pins[pin.pk] = f"{pin.optical_block.name}.{pin.name}" if pin.optical_block else pin.name
        if pin.connector:
            bay = pin.module_bay_template
            found[f"connector:{bay.pk if bay else 0}:{pin.connector}"] = f"connector:{bay.name if bay else ''}:{pin.connector}"
    for block in OduBlock.objects.filter(**this_type):
        found[f"block:odu-{block.pk}"] = f"block:odu {block.name}"
        for port, _ in odu_ports(block):
            pins[odu_pin_id(block, port)] = f"odu {block.name}.{port.name}"
    for pk, name in pins.items():
        found[f"pin:{pk}"], found[f"line:port:{pk}"] = f"pin:{name}", f"line:port:{name}"
    for link in InternalOpticalLink.objects.filter(**{f"source_pin__{field}": hardware_type}):
        found[f"line:link:{link.pk}"] = f"line:link:{pins[link.source_pin_id]}"
    for kind in ("frontport", "rearport", "interface"):
        for template in getattr(hardware_type, f"{kind}templates").all():
            found[f"port:dcim.{kind}:{template.pk}"] = f"port:dcim.{kind}:{template.name}"
    for bay in hardware_type.modulebaytemplates.all():  # a cage
        found[f"connector:{bay.pk}:"] = f"connector:{bay.name}:"
    return found


def save():
    """Write the layouts of the Acme types to the file."""
    layouts = []
    for layout in OpticalLayout.objects.all():
        field = "device_type" if layout.device_type_id else "module_type"
        if layout.hardware_type.manufacturer.name == "Acme":
            by_id = names(field, layout.hardware_type)
            layouts.append({field: layout.hardware_type.model,
                            "positions": {by_id[k]: v for k, v in layout.positions.items() if k in by_id}})
    layouts.sort(key=lambda x: x.get("device_type") or x.get("module_type"))
    with open(FILE, "w") as file:
        yaml.safe_dump(layouts, file, default_flow_style=None, sort_keys=False, width=200, allow_unicode=True)
    print(f"{len(layouts)} layouts written to {FILE}")


def load():
    """Save the file's layouts in NetBox, in place of those the types have."""
    with open(FILE) as file:
        layouts = yaml.safe_load(file)
    for item in layouts:
        field = "device_type" if "device_type" in item else "module_type"
        model = DeviceType if field == "device_type" else ModuleType
        hardware_type = model.objects.get(manufacturer__name="Acme", model=item[field])
        by_name = {name: key for key, name in names(field, hardware_type).items()}
        layout = OpticalLayout.objects.filter(**{field: hardware_type}).first() or OpticalLayout(**{field: hardware_type})
        layout.positions = {by_name[name]: v for name, v in item["positions"].items()}
        layout.full_clean()
        layout.save()
        print(f"{layout}: {len(layout.positions)} items")

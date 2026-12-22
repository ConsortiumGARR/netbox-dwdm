"""
The saved views of the example network's site diagrams: loads them from `site-views.yaml`, or writes
there the ones saved in NetBox. A view names what it places and filters by id, which no two databases
share; the file names it: `device:ols-a`, `module:ols-a/Slot 1`, `cable:ols-a LINE 1/1/1`.

Run it in the NetBox container (here the develop stack's), after `example_network.py`:

    C=netbox_dwdm-netbox-1
    docker cp develop/seed/acme $C:/tmp/
    docker exec $C python /opt/netbox/netbox/manage.py shell -c "exec(open('/tmp/acme/site_views.py').read()); load()"

To keep the views saved in NetBox instead, call `save()` in place of `load()`, then:

    docker cp $C:/tmp/acme/site-views.yaml develop/seed/acme/
"""

import yaml
from dcim.models import CableTermination, Device, DeviceRole, DeviceType, Manufacturer, Module, ModuleType, Site
from tenancy.models import Tenant

from netbox_dwdm.models import SiteDiagramLayout

FILE = "/tmp/acme/site-views.yaml"
SITES = ("Site A", "Site B", "Site C")
# The filters that hold ids, and the field that names each object; the others hold words already.
FILTERS = {
    "role": (DeviceRole, "name"), "manufacturer": (Manufacturer, "name"), "device_type": (DeviceType, "model"),
    "module_type": (ModuleType, "model"), "tenant": (Tenant, "name"),
}


def names(site):
    """What a view of the site can place: {its key by id: its key by name}."""
    devices = Device.objects.filter(site=site)
    found = {f"device:{d.pk}": f"device:{d.name}" for d in devices}

    def path(module):
        bay = module.module_bay
        return f"{path(bay.module) if bay.module else module.device.name}/{bay.name}"

    for module in Module.objects.filter(device__in=devices):
        found[f"module:{module.pk}"] = f"module:{path(module)}"
    for end in CableTermination.objects.filter(_site=site).order_by("-cable_end", "-pk"):  # the A end's name wins
        found[f"cable:{end.cable_id}"] = f"cable:{end.termination.device.name} {end.termination.name}"
    return found


def renamed(filters, to_name):
    out = {}
    for key, values in filters.items():
        if key in FILTERS:
            model, field = FILTERS[key]
            if to_name:
                values = sorted(model.objects.filter(pk__in=values).values_list(field, flat=True))
            else:
                values = [str(model.objects.get(**{field: value}).pk) for value in values]
        out[key] = values
    return out


def save():
    """Write the views of the example's sites to the file."""
    views = []
    for view in SiteDiagramLayout.objects.filter(site__name__in=SITES):
        by_id = names(view.site)
        views.append({
            "name": view.name, "site": view.site.name, "filters": renamed(view.filters, True),
            "positions": {by_id[k]: v for k, v in view.positions.items() if k in by_id},
            "expanded": [by_id[k] for k in view.expanded if k in by_id],
        })
    with open(FILE, "w") as file:
        yaml.safe_dump(views, file, default_flow_style=None, sort_keys=False, width=200, allow_unicode=True)
    print(f"{len(views)} views written to {FILE}")


def load():
    """Save the file's views in NetBox, in place of those with the same names."""
    with open(FILE) as file:
        views = yaml.safe_load(file)
    for item in views:
        site = Site.objects.get(name=item["site"])
        by_name = {name: key for key, name in names(site).items()}
        view = SiteDiagramLayout.objects.filter(name=item["name"]).first() or SiteDiagramLayout(name=item["name"])
        view.site, view.filters = site, renamed(item["filters"], False)
        view.positions = {by_name[name]: v for name, v in item["positions"].items()}
        view.expanded = [by_name[name] for name in item["expanded"]]
        view.full_clean()
        view.save()
        print(f"{view}: {len(view.positions)} items")

"""
The data of the site diagram: every installed unit in a scope, its components and how they are
cabled, worked out from NetBox's rows on every request. Nothing about the diagram is stored.

A scope is a site, a location (with the locations under it), a rack or a virtual chassis. Each
unit (a device, or a module installed in a bay of a device or of another module) carries the
attributes the filters look at, and whether it passes them. Units listed in `expand` also carry
their hardware description (blocks, pins and internal links), with each pin's surface resolved
to the installed component or bay it is on.

Keys are strings the page can use as they are: `device:1` and `module:3` for units,
`dcim.frontport:12` for components, `bay:7` for module bays.
"""

from collections import defaultdict

from dcim.models import (
    Cable,
    ConsolePort,
    ConsoleServerPort,
    Device,
    FrontPort,
    FrontPortTemplate,
    Interface,
    InterfaceTemplate,
    Location,
    Module,
    ModuleBay,
    ModuleBayTemplate,
    PortMapping,
    PowerOutlet,
    PowerPort,
    Rack,
    RearPort,
    RearPortTemplate,
    Site,
    VirtualChassis,
)
from dcim.models.cables import CableTermination

from . import models
from .panels import type_diagram
from .trace import Tracer, Unit, label

# What a box lists, in this order.
COMPONENT_MODELS = (FrontPort, RearPort, Interface, ConsolePort, ConsoleServerPort, PowerPort, PowerOutlet)

# The narrowest scope given wins.
SCOPES = (("virtual_chassis", VirtualChassis), ("rack", Rack), ("location", Location), ("site", Site))

FILTERS = ("role", "manufacturer", "device_type", "module_type", "status", "tenant", "tag")

# The templates a component comes from, and the element of the type's diagram it is drawn as.
TEMPLATES = (("dcim.frontport", FrontPort, FrontPortTemplate), ("dcim.rearport", RearPort, RearPortTemplate),
             ("dcim.interface", Interface, InterfaceTemplate))


def unit_key(unit):
    return f"{unit.kind}:{unit.id}"


def component_key(obj):
    return f"{label(type(obj))}:{obj.pk}"


def parse_unit(key):
    """`device:1` → Unit; None for anything else."""
    kind, _, pk = (key or "").partition(":")
    if kind in ("device", "module") and pk.isdigit():
        return Unit(kind, int(pk))
    return None


def find_scope(user, params):
    """The scope object named in `params` (the narrowest one), or None."""
    for name, model in SCOPES:
        value = params.get(name)
        if value and str(value).isdigit():
            obj = model.objects.restrict(user, "view").filter(pk=value).first()
            if obj is not None:
                return name, obj
    return None, None


def saved_view(user, params, scope_name=None, scope=None):
    """
    The saved view the page opens, or None: the one it names (`view`), when it is of the page's
    scope, whatever the filters, which then apply to it; else that of exactly its scope and filters.
    """
    if scope is None:
        scope_name, scope = find_scope(user, params)
    if scope is None:
        return None
    views = models.SiteDiagramLayout.objects.restrict(user, "view").filter(**{scope_name: scope})
    named = str(params.get("view") or "")
    return (views.filter(pk=named).first() if named.isdigit() else None) or views.filter(
        filters=models.SiteDiagramLayout.filters_of(params)
    ).first()


def scope_devices(user, name, obj):
    devices = Device.objects.restrict(user, "view")
    if name == "virtual_chassis":
        return devices.filter(virtual_chassis=obj)
    if name == "rack":
        return devices.filter(rack=obj)
    if name == "location":
        return devices.filter(location__in=obj.get_descendants(include_self=True))
    return devices.filter(site=obj)


def _ref(obj):
    """A small reference to an object: id, name and URL; None when there is none."""
    if obj is None:
        return None
    return {"id": obj.pk, "name": str(obj), "url": obj.get_absolute_url()}


class DiagramData:
    def __init__(self, user, params):
        self.user = user
        self.params = params
        self.scope_name, self.scope = find_scope(user, params)
        self.filters = {name: [str(v) for v in params.getlist(name)] for name in FILTERS if params.getlist(name)}
        self.expand = {u for u in (parse_unit(k) for k in params.getlist("expand")) if u}
        self.tracer = Tracer(user)
        # The saved view the page opens; its open units, unless the page says which are.
        self.saved = saved_view(user, params, self.scope_name, self.scope)
        if self.saved is not None and "expand_set" not in params:
            self.expand = {u for u in (parse_unit(k) for k in self.saved.expanded) if u}

    def build(self):
        if self.scope is None:
            return {"scope": None}
        devices = list(
            self.devices()
            .select_related(
                "device_type__manufacturer", "role", "tenant", "site", "location", "rack",
                "virtual_chassis__master",
            )
            .prefetch_related("tags")
            .order_by("name", "pk")
        )
        device_ids = [d.pk for d in devices]
        modules = list(
            Module.objects.restrict(self.user, "view")
            .filter(device_id__in=device_ids)
            .select_related("module_type__manufacturer", "module_bay", "device")
            .prefetch_related("tags")
        )
        by_device = {d.pk: d for d in devices}
        # The tracer reads these again otherwise, one query per unit.
        for d in devices:
            self.tracer._units[Unit("device", d.pk)] = d
        for m in modules:
            self.tracer._units[Unit("module", m.pk)] = m

        units = [self._device(d) for d in devices] + [self._module(m, by_device[m.device_id]) for m in modules]
        in_scope = {u["key"] for u in units}
        components = self._components(device_ids, in_scope)
        bays = self._bays(device_ids, in_scope)
        self._from_templates(devices, modules, in_scope, components, bays)
        known = {c["key"] for c in components}
        cables, external = self._cables(components, known)
        view_filters = models.SiteDiagramLayout.filters_of(self.params)
        return {
            "scope": {"kind": self.scope_name, **_ref(self.scope)},
            "groups": self._groups(devices),
            "units": units,
            "types": self._types(devices, modules),
            "bays": bays,
            "components": components,
            "cables": cables,
            "external": external,
            "mappings": self._mappings(device_ids, known),
            "hardware": self._hardware(in_scope),
            "filtered": bool(self.filters),
            "expanded": sorted(unit_key(u) for u in self.expand),
            "view": (
                {
                    "id": self.saved.pk, "name": self.saved.name, "positions": self.saved.positions,
                    "expanded": self.saved.expanded, "url": self.saved.get_absolute_url(),
                    # Whether the page's filters are no longer those it was saved with.
                    "refiltered": self.saved.filters != view_filters,
                }
                if self.saved else None
            ),
            # The filters a view saved now keeps.
            "view_filters": view_filters,
        }

    def devices(self):
        """The devices drawn."""
        return scope_devices(self.user, self.scope_name, self.scope)

    # Units

    def _matches(self, values):
        """Whether a unit passes every filter that applies to it; `values` maps a filter to its values."""
        for name, wanted in self.filters.items():
            if name not in values:
                continue  # a filter that does not apply to this kind of unit
            if not set(wanted) & {str(v) for v in values[name] if v is not None}:
                return False
        return True

    def _device(self, device):
        vc = device.virtual_chassis
        values = {
            "role": [device.role_id],
            "manufacturer": [device.device_type.manufacturer_id],
            "device_type": [device.device_type_id],
            "status": [device.status],
            "tenant": [device.tenant_id],
            "tag": [tag.slug for tag in device.tags.all()],
        }
        return {
            "key": f"device:{device.pk}",
            "kind": "device",
            "id": device.pk,
            "name": str(device),
            "url": device.get_absolute_url(),
            "parent": None,
            "group": self._group_key(device),
            "type": _ref(device.device_type),
            "hardware_type": f"device_type:{device.device_type_id}",
            "manufacturer": _ref(device.device_type.manufacturer),
            "role": _ref(device.role),
            "tenant": _ref(device.tenant),
            "status": {"value": device.status, "label": device.get_status_display()},
            "tags": [tag.name for tag in device.tags.all()],
            "rack": _ref(device.rack),
            "position": float(device.position) if device.position is not None else None,
            "virtual_chassis": _ref(vc),
            "vc_position": device.vc_position,
            "match": self._matches(values),
        }

    def _module(self, module, device):
        bay = module.module_bay
        parent = f"module:{bay.module_id}" if bay.module_id else f"device:{device.pk}"
        values = {
            "role": [device.role_id],
            "manufacturer": [module.module_type.manufacturer_id],
            "module_type": [module.module_type_id],
            "status": [module.status],
            "tenant": [device.tenant_id],
            "tag": [tag.slug for tag in module.tags.all()],
        }
        return {
            "key": f"module:{module.pk}",
            "kind": "module",
            "id": module.pk,
            "name": f"{bay.name}: {module.module_type.model}",
            "url": module.get_absolute_url(),
            "parent": parent,
            "bay": f"bay:{bay.pk}",
            "bay_position": bay.position,
            "type": _ref(module.module_type),
            "hardware_type": f"module_type:{module.module_type_id}",
            "manufacturer": _ref(module.module_type.manufacturer),
            "role": _ref(device.role),
            "tenant": _ref(device.tenant),
            "status": {"value": module.status, "label": module.get_status_display()},
            "tags": [tag.name for tag in module.tags.all()],
            "serial": module.serial,
            "match": self._matches(values),
        }

    # Physical groups: site → locations → racks and virtual chassis

    @staticmethod
    def _group_key(device):
        if device.virtual_chassis_id:
            return f"vc:{device.virtual_chassis_id}"
        if device.rack_id:
            return f"rack:{device.rack_id}"
        if device.location_id:
            return f"location:{device.location_id}"
        return f"site:{device.site_id}"

    def _groups(self, devices):
        groups = {}

        def add(key, kind, obj, parent):
            if key not in groups:
                groups[key] = {"key": key, "kind": kind, "parent": parent, **_ref(obj)}

        def add_location(location):
            parent = f"location:{location.parent_id}" if location.parent_id else f"site:{location.site_id}"
            add(f"location:{location.pk}", "location", location, parent)
            if location.parent_id:
                add_location(location.parent)
            else:
                add(f"site:{location.site_id}", "site", location.site, None)

        for device in devices:
            add(f"site:{device.site_id}", "site", device.site, None)
            if device.location_id:
                add_location(device.location)
            where = f"location:{device.location_id}" if device.location_id else f"site:{device.site_id}"
            if device.rack_id:
                add(f"rack:{device.rack_id}", "rack", device.rack, where)
            if device.virtual_chassis_id:
                # A virtual chassis sits where its master is.
                master = device.virtual_chassis.master or device
                parent = f"location:{master.location_id}" if master.location_id else f"site:{master.site_id}"
                add(f"vc:{device.virtual_chassis_id}", "vc", device.virtual_chassis, parent)
        return list(groups.values())

    # Components, bays, cables, mappings

    def _owner(self, obj):
        return f"module:{obj.module_id}" if obj.module_id else f"device:{obj.device_id}"

    def _components(self, device_ids, in_scope):
        components = []
        for model in COMPONENT_MODELS:
            by_unit = defaultdict(dict)
            objs = list(model.objects.restrict(self.user, "view").filter(device_id__in=device_ids))
            for obj in objs:
                by_unit[self._owner(obj)][obj.name] = obj
            for key, named in by_unit.items():
                self.tracer._components[(parse_unit(key), model)] = named
            flows = self._flows(model, by_unit, in_scope)
            for obj in objs:
                unit = self._owner(obj)
                if unit not in in_scope:
                    continue  # on a module the user may not view
                components.append({
                    "key": component_key(obj),
                    "kind": label(model),
                    "id": obj.pk,
                    "name": obj.name,
                    "unit": unit,
                    "type": obj.get_type_display() if hasattr(obj, "get_type_display") else "",
                    "positions": getattr(obj, "positions", 1) or 1,
                    "cable": obj.cable_id,
                    "flow": flows.get(obj.pk),
                    "element": None,  # the element of its type's diagram, see _from_templates
                    "url": obj.get_absolute_url(),
                })
        return components

    def _flows(self, model, by_unit, in_scope):
        """
        Which way light crosses each front port with pins on it: `out` when its pins only send,
        `in` when they only receive. The page lays devices out so that light runs left to right.
        """
        if model is not FrontPort:
            return {}
        flows = {}
        for key in by_unit:
            if key not in in_scope:
                continue
            unit = parse_unit(key)
            description = self.tracer.hardware(unit)
            if description is None:
                continue
            directions = defaultdict(set)
            for (kind, _, _, direction), pin in description.on_port.items():
                if kind == "dcim.frontport":
                    directions[pin.front_port_template].add(direction)
            for template, seen in directions.items():
                port = self.tracer.installed(unit, template, FrontPort)
                if port is not None and len(seen) == 1 and seen != {"bidi"}:  # a single fibre goes both ways
                    flows[port.pk] = next(iter(seen))
        return flows

    def _bays(self, device_ids, in_scope):
        bays = []
        qs = (
            ModuleBay.objects.restrict(self.user, "view")
            .filter(device_id__in=device_ids)
            .select_related("installed_module")
        )
        by_unit = defaultdict(dict)
        for bay in qs:
            by_unit[self._owner(bay)][bay.name] = bay
        for key, named in by_unit.items():
            self.tracer._components[(parse_unit(key), ModuleBay)] = named
        for bay in qs:
            owner = self._owner(bay)
            if owner not in in_scope:
                continue
            installed = getattr(bay, "installed_module", None)
            bays.append({
                "key": f"bay:{bay.pk}",
                "id": bay.pk,
                "name": bay.name,
                "position": bay.position,
                "unit": owner,
                "installed": f"module:{installed.pk}" if installed else None,
                "template": None,  # the bay template it comes from, see _from_templates
                "url": bay.get_absolute_url(),
            })
        return bays

    def _from_templates(self, devices, modules, in_scope, components, bays):
        """
        Which template of its unit's type each component and bay was created from: a component
        is drawn as the element of the type's diagram it comes from (`element`), and a module sits
        by the bay connectors of its bay's template (`template`).
        """
        by_key = {c["key"]: c for c in components}
        bays_by_key = {b["key"]: b for b in bays}
        templates = {}
        for obj, field, hardware_type in (
            [(d, "device_type", d.device_type) for d in devices] + [(m, "module_type", m.module_type) for m in modules]
        ):
            unit = Unit("device" if field == "device_type" else "module", obj.pk)
            if unit_key(unit) not in in_scope:
                continue
            type_key = (field, hardware_type.pk)
            if type_key not in templates:
                templates[type_key] = [
                    (kind, model, template)
                    for kind, model, template_model in TEMPLATES
                    for template in template_model.objects.restrict(self.user, "view").filter(**{field: hardware_type})
                ] + [
                    (None, ModuleBay, template)
                    for template in ModuleBayTemplate.objects.restrict(self.user, "view").filter(**{field: hardware_type})
                ]
            for kind, model, template in templates[type_key]:
                installed = self.tracer.installed(unit, template, model)
                if installed is None:
                    continue
                if kind is None:
                    if bay := bays_by_key.get(f"bay:{installed.pk}"):
                        bay["template"] = template.pk
                elif component := by_key.get(component_key(installed)):
                    component["element"] = f"port:{kind}:{template.pk}"

    def _types(self, devices, modules):
        """What each hardware type in the scope draws, as on its Optical Internals tab."""
        types = {}
        for field, hardware_type in (
            [("device_type", d.device_type) for d in devices] + [("module_type", m.module_type) for m in modules]
        ):
            key = f"{field}:{hardware_type.pk}"
            if key not in types:
                types[key] = type_diagram(self.user, field, hardware_type)
        return list(types.values())

    def _cables(self, components, known):
        cable_ids = {c["cable"] for c in components if c["cable"]}
        cables = {
            cable.pk: {
                "id": cable.pk,
                "url": cable.get_absolute_url(),
                "label": cable.label or f"#{cable.pk}",
                "status": {"value": cable.status, "label": cable.get_status_display()},
                "type": cable.get_type_display() if cable.type else "",
                "profile": cable.get_profile_display() if cable.profile else "",
                "profile_value": cable.profile,  # the label on the cable changes it, and its type
                "type_value": cable.type or "",
                "color": cable.color,
                "a": [],
                "b": [],
            }
            for cable in Cable.objects.restrict(self.user, "view").filter(pk__in=cable_ids)
        }
        terminations = (
            CableTermination.objects.filter(cable_id__in=cables)
            .select_related("termination_type", "_device", "_rack", "_site")
            .order_by("cable_id", "cable_end", "connector", "pk")
        )
        viewable_devices = set(
            Device.objects.restrict(self.user, "view")
            .filter(pk__in={t._device_id for t in terminations if t._device_id})
            .values_list("pk", flat=True)
        )
        external = {}
        outside = defaultdict(list)  # model label -> termination ids, to name them
        for t in terminations:
            content_type = t.termination_type
            key = f"{content_type.app_label}.{content_type.model}:{t.termination_id}"
            cables[t.cable_id][t.cable_end.lower()].append({"key": key, "positions": t.positions})
            if key in known or key in external:
                continue
            visible = t._device_id in viewable_devices
            external[key] = {
                "key": key,
                "device": _ref(t._device) if visible else None,
                "rack": _ref(t._rack) if visible else None,
                "site": _ref(t._site) if visible else None,
                "name": "",
                "url": None,
            }
            if visible:
                outside[(content_type, t.termination_id)].append(key)
        by_type = defaultdict(list)
        for content_type, pk in outside:
            by_type[content_type].append(pk)
        for content_type, pks in by_type.items():
            for obj in content_type.model_class().objects.filter(pk__in=pks):
                for key in outside[(content_type, obj.pk)]:
                    external[key]["name"] = str(obj)
                    external[key]["url"] = obj.get_absolute_url()
        return list(cables.values()), list(external.values())

    def _mappings(self, device_ids, known):
        mappings = []
        for m in PortMapping.objects.filter(device_id__in=device_ids):
            front, rear = f"dcim.frontport:{m.front_port_id}", f"dcim.rearport:{m.rear_port_id}"
            if front in known and rear in known:
                mappings.append({
                    "id": m.pk,
                    "front": front,
                    "front_position": m.front_port_position,
                    "rear": rear,
                    "rear_position": m.rear_port_position,
                })
        return mappings

    # Hardware of the expanded units

    def _hardware(self, in_scope):
        hardware = []
        for unit in sorted(self.expand, key=unit_key):
            if unit_key(unit) not in in_scope:
                continue
            obj = self.tracer.unit(unit)
            description = self.tracer.hardware(unit)
            if obj is None or description is None:
                continue
            type_field = "device_type" if unit.kind == "device" else "module_type"
            blocks = models.OpticalBlock.objects.restrict(self.user, "view").filter(
                **{type_field: getattr(obj, f"{type_field}_id")}
            )
            links = [
                {"id": link.pk, "source": link.source_pin_id, "target": link.target_pin_id}
                for links in (description.links_from, description.links_to)
                for link in links.values()
            ]
            odu_blocks, odu_pins = self._odu(unit, obj, type_field)
            hardware.append({
                "unit": unit_key(unit),
                "blocks": [
                    {"id": b.pk, "name": b.name, "type": b.block_type, "type_label": b.get_block_type_display(),
                     "url": b.get_absolute_url()}
                    for b in blocks
                ] + odu_blocks,
                "pins": [self._pin(unit, pin) for pin in description.pins.values()] + odu_pins,
                "links": list({link["id"]: link for link in links}.values()),
                "joins": self._joins(unit, description),
                "cross_connects": self._cross_connects(unit),
            })
        return hardware

    def _odu(self, unit, obj, type_field):
        """
        The unit's ODU blocks, drawn as blocks: a pin on each port (as on the type's tab), where the
        port is on this unit (its interface, or its module bay), with the interfaces the port reaches.
        """
        from .digital import Digital
        from .panels import odu_pin_id, odu_ports

        digital = self.digital = getattr(self, "digital", None) or Digital(self.tracer)
        blocks, pins = [], []
        for block in digital.blocks_of(obj):
            key = f"odu-{block.pk}"
            url = block.get_absolute_url()
            blocks.append({"id": key, "name": block.name, "type": f"odu-{block.kind}",
                           "type_label": block.get_kind_display(), "url": url})
            for port, name in odu_ports(block):
                if isinstance(port, ModuleBayTemplate):
                    bay = self.tracer.installed(unit, port, ModuleBay)
                    surface = {"key": f"bay:{bay.pk}", "connector": ""} if bay else None
                else:
                    interface = self.tracer.installed(unit, port, Interface)
                    surface = {"key": component_key(interface), "position": 1} if interface else None
                pins.append({
                    "id": odu_pin_id(block, port), "name": name, "block": key, "digital": True, "direction": "bidi",
                    "sends": False, "surface": surface, "fixed": True, "url": url,
                    "interfaces": [i.pk for i in digital.reached(unit, block, port)],
                })
        return blocks, pins

    def _cross_connects(self, unit):
        """What is set on the unit's switching blocks, drawn between their pins (an ODU switch's: its ports)."""
        from .panels import odu_pin_id

        out = []
        for xc in self.tracer.cross_connects(unit, models.OpticalCrossConnect):
            out.append({
                "key": f"xc:optical:{xc.pk}",
                "kind": "optical",
                "id": xc.pk,
                "source": xc.source_pin_id,
                "target": xc.target_pin_id,
                "label": (
                    f"{xc.frequency_start / 1e6:g}–{xc.frequency_end / 1e6:g} THz"
                    if xc.frequency_start is not None else "whole fibre"
                ),
                "url": xc.get_absolute_url(),
            })
        digital = getattr(self, "digital", None)
        if digital is None:
            return out
        obj = self.tracer.unit(unit)
        if obj is None or not any(not b.is_mux for b in digital.blocks_of(obj)):
            return out
        device_id = obj.pk if unit.kind == "device" else obj.device_id
        for xc in models.DigitalCrossConnect.objects.filter(a_interface__device_id=device_id).select_related(
            "a_interface", "z_interface"
        ):
            ends = [digital.where(xc.a_interface), digital.where(xc.z_interface)]
            if any(place is None or place.unit != unit for place in ends):
                continue
            out.append({
                "key": f"xc:digital:{xc.pk}",
                "kind": "digital",
                "id": xc.pk,
                "source": odu_pin_id(ends[0].block, ends[0].port),
                "target": odu_pin_id(ends[1].block, ends[1].port),
                "label": f"{models.slot_runs(xc.a_tributary_slots) or 'whole'} ⇄ "
                         f"{models.slot_runs(xc.z_tributary_slots) or 'whole'}",
                "url": xc.get_absolute_url(),
            })
        return out

    def _pin(self, unit, pin):
        surface = None
        if pin.front_port_template_id or pin.rear_port_template_id:
            template = pin.front_port_template or pin.rear_port_template
            port = self.tracer.installed(unit, template, FrontPort if pin.front_port_template_id else RearPort)
            surface = {"key": component_key(port), "position": pin.port_position} if port else None
        elif pin.interface_template_id:
            interface = self.tracer.installed(unit, pin.interface_template, Interface)
            surface = {"key": component_key(interface), "position": 1} if interface else None
        elif pin.module_bay_template_id:
            bay = self.tracer.installed(unit, pin.module_bay_template, ModuleBay)
            surface = {"key": f"bay:{bay.pk}", "connector": pin.connector} if bay else None
        elif pin.connector:
            surface = {"key": "parent", "connector": pin.connector}
        return {
            "id": pin.pk,
            "name": pin.name,
            "block": pin.optical_block_id,
            "digital": False,
            "direction": pin.direction,
            "sends": pin.sends_into_links,
            "surface": surface,
            "url": pin.get_absolute_url(),
        }

    def _joins(self, unit, description):
        """
        Where the unit's bay-connector pins meet other pins: those of its parent on the bay it is
        installed in, and those of the cards installed in its own bays. Each join is
        `{"a": [unit, pin], "b": [unit, pin]}`, parent side first.
        """
        joins = []
        tracer = self.tracer
        if unit.kind == "module":
            module = tracer.unit(unit)
            bay = module.module_bay
            parent = Unit("module", bay.module_id) if bay.module_id else Unit("device", module.device_id)
            parent_description = tracer.hardware(parent)
            if parent_description:
                for (bay_template_id, connector), pins in parent_description.on_connector.items():
                    if bay_template_id is None:
                        continue
                    for other in pins:
                        if tracer.installed(parent, other.module_bay_template, ModuleBay) != bay:
                            continue
                        for mine in description.on_connector.get((None, connector), ()):
                            joins.append({"a": [unit_key(parent), other.pk], "b": [unit_key(unit), mine.pk]})
        for (bay_template_id, connector), pins in description.on_connector.items():
            if bay_template_id is None:
                continue
            for mine in pins:
                bay = tracer.installed(unit, mine.module_bay_template, ModuleBay)
                card = getattr(bay, "installed_module", None) if bay else None
                card_description = tracer.hardware(Unit("module", card.pk)) if card else None
                if card_description is None:
                    continue
                for other in card_description.on_connector.get((None, connector), ()):
                    joins.append({"a": [unit_key(unit), mine.pk], "b": [f"module:{card.pk}", other.pk]})
        return joins



class ServiceChainData(DiagramData):
    """
    The service viewer's data: the devices a service goes through, in the order it goes through
    them (`chain`), with the modules it goes through inside them, and its cables. The rest of
    those devices (their other modules, empty bays, cables) is left out. Built as the site
    diagram's, so the page draws it the same way.
    """

    def __init__(self, user, params):
        super().__init__(user, params)
        self.scope_name, self.scope, self.saved = None, find_service(user, params), None
        self.filters = {}
        if self.scope is None:
            return
        from .services import state_of

        self.way = state_of(self.scope, user).way
        self.units = self._units_of_way()
        self.expand = set(self.units)  # every unit on the way drawn with its blocks and pins

    def devices(self):
        return Device.objects.restrict(self.user, "view").filter(pk__in={u.id for u in self.units if u.kind == "device"})

    def _units_of_way(self):
        """The units the way goes through, the ends' and those holding them."""
        way, service = self.way, self.scope
        units = {unit for unit, _ in way.pins | way.blocks | way.links | way.odu_blocks}
        units |= {Unit("module", module_id) for module_id, _ in way.bays}
        lanes = defaultdict(set)
        for kind, pk, _ in way.lanes:
            lanes[kind].add(pk)
        ends = [getattr(service, name) for name in ("a_front_port", "z_front_port", "a_interface", "z_interface")
                if hasattr(service, name)]
        for end in ends:
            lanes[label(type(end))].add(end.pk)
        for kind, model, _ in TEMPLATES:
            for module_id, device_id in model.objects.filter(pk__in=lanes[kind]).values_list("module_id", "device_id"):
                units.add(Unit("module", module_id) if module_id else Unit("device", device_id))
        # The modules' parents, to their devices.
        modules = {u.id for u in units if u.kind == "module"}
        while modules:
            parents = Module.objects.filter(pk__in=modules).values_list("device_id", "module_bay__module_id")
            modules = set()
            for device_id, parent_id in parents:
                units.add(Unit("device", device_id))
                if parent_id and Unit("module", parent_id) not in units:
                    units.add(Unit("module", parent_id))
                    modules.add(parent_id)
        self.start = Unit.of(ends[0]) if ends else None
        return units

    def _chain(self, units):
        """
        The devices drawn, in the order the way goes through them: outward from the A end's device,
        along its cables; any it does not reach after them, by name.
        """
        drawn = {u["id"]: u["name"] for u in units if u["kind"] == "device"}  # by name, as built
        next_to = defaultdict(set)
        ends = defaultdict(set)
        for cable_id, device_id in CableTermination.objects.filter(cable_id__in=self.way.cables).values_list(
            "cable_id", "_device_id"
        ):
            if device_id in drawn:
                ends[cable_id].add(device_id)
        for joined in ends.values():
            for a in joined:
                next_to[a] |= joined - {a}
        start = self.start
        if start is not None and start.kind == "module":
            start = Unit("device", Module.objects.filter(pk=start.id).values_list("device_id", flat=True).first())
        order, queue = [], [start.id] if start is not None and start.id in drawn else []
        seen = set(queue)
        while queue:
            pk = queue.pop(0)
            order.append(pk)
            for other in sorted(next_to[pk] - seen, key=lambda o: drawn[o]):
                seen.add(other)
                queue.append(other)
        order += [pk for pk in drawn if pk not in seen]
        return [f"device:{pk}" for pk in order]

    def build(self):
        if self.scope is None:
            return {"scope": None}
        data = super().build()
        on_way = {unit_key(u) for u in self.units}
        for u in data["units"]:
            u["match"] = u["key"] in on_way
        cables = [c for c in data["cables"] if c["id"] in self.way.cables]
        ends = {t["key"] for c in cables for t in c["a"] + c["b"]}
        for h in data["hardware"]:  # its own cross-connects, not the other services' on the same switches
            h["cross_connects"] = [xc for xc in h["cross_connects"] if (xc["kind"], xc["id"]) in self.way.cross_connects]
        model = self.scope._meta
        return {
            **data,
            "scope": {"kind": model.model_name, "kind_label": model.verbose_name, **_ref(self.scope)},
            "groups": [],  # one chain, across sites
            "cables": cables,
            "external": [x for x in data["external"] if x["key"] in ends],
            "filtered": True,
            "expanded": [],
            "chain": self._chain(data["units"]),
        }


# The services the viewer draws, by their model's name, as the page's form names them.
SERVICE_MODELS = ("opticalspectrumservice", "opticaltransportsignal", "opticaldigitalservice")


def find_service(user, params):
    """The service named in `params` (the first one given), or None."""
    from django.apps import apps

    for name in SERVICE_MODELS:
        value = params.get(name)
        if value and str(value).isdigit():
            obj = apps.get_model("netbox_dwdm", name).objects.restrict(user, "view").filter(pk=value).first()
            if obj is not None:
                return obj
    return None

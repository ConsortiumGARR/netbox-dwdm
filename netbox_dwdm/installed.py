"""
What only Python knows about the installed pins (docs/design/spectrum-claims.md §3.1).

The database keeps `DeviceOrModuleOpticalPin`: a row per fibre of every port position, and per pin
of a unit's type (triggers in `sql/`), and refuses at commit any unit whose rows do not match its
type. What it cannot know is which template a component came from: NetBox does not record it.
NetBox knows it when it makes the component, so this module is told then (`signals.py`): a
component of a module and every module bay carry `_source_template`; any other component's name is
then exactly its template's resolved name (NetBox refuses duplicates), and so is the name of a
component a module adopts.

When a type's pins change, the units of that type follow: a pin of the type finds the component it
surfaces on by its exact resolved name, and `clean()` refuses the change when a unit has none.
"""

from dcim.models import Device, FrontPort, Interface, Module, ModuleBay, RearPort

from .choices import DirectionChoices
from .models import DeviceOrModuleOpticalPin, DeviceOrModuleTypeOpticalPin

BIDI = DirectionChoices.DIRECTION_BIDI
IN, OUT = DirectionChoices.DIRECTION_IN, DirectionChoices.DIRECTION_OUT

# A component model -> the field of a type's pin naming its template, and the row's field naming it.
TEMPLATE_FIELD = {
    FrontPort: "front_port_template",
    RearPort: "rear_port_template",
    Interface: "interface_template",
    ModuleBay: "module_bay_template",
}
ROW_FIELD = {FrontPort: "front_port", RearPort: "rear_port", Interface: "interface", ModuleBay: "module_bay"}
PORTS = (FrontPort, RearPort)


def _unit(component):
    """The row fields naming the unit a component belongs to."""
    if component.module_id:
        return {"device": None, "module": component.module}
    return {"device": component.device, "module": None}


def _resolve(template, unit):
    """A template's name resolved on a unit (device or module), as NetBox names the component."""
    try:
        return template.resolve_name(**({"module": unit} if isinstance(unit, Module) else {"device": unit}))
    except Exception:  # a placeholder the unit's bay cannot fill
        return None


def _type_pins(unit, model):
    """The pins of the unit's type that surface on (or face) a template of `model`'s kind."""
    field = TEMPLATE_FIELD[model]
    if isinstance(unit, Module):
        pins = DeviceOrModuleTypeOpticalPin.objects.filter(module_type_id=unit.module_type_id)
    else:
        pins = DeviceOrModuleTypeOpticalPin.objects.filter(device_type_id=unit.device_type_id)
    return list(pins.filter(**{f"{field}__isnull": False}).select_related(field))


def place(component, model, pin):
    """Put a type's pin on the component made from the template it is on."""
    unit = _unit(component)
    rows = DeviceOrModuleOpticalPin.objects
    if model is ModuleBay:
        rows.filter(pin=pin, **unit).update(module_bay=component)
    elif model is Interface:
        rows.update_or_create(
            interface=component, pin=pin, defaults={**unit, "position": 1, "direction": pin.direction}
        )
    else:
        field = ROW_FIELD[model]
        lane = rows.filter(**{field: component, "position": pin.port_position})
        if pin.direction == BIDI:  # the position becomes one fibre
            lane.delete()
            rows.create(**unit, pin=pin, **{field: component}, position=pin.port_position, direction=BIDI)
        else:
            lane.filter(direction=pin.direction).update(pin=pin)


def install(component, model):
    """
    A component NetBox just made, or a module just adopted: put on it the pins its type has on
    the template it came from.
    """
    unit = component.module if component.module_id else component.device
    pins = _type_pins(unit, model)
    if not pins:
        return
    field = TEMPLATE_FIELD[model]
    templates = {getattr(pin, f"{field}_id"): getattr(pin, field) for pin in pins}
    source = getattr(component, "_source_template", None)
    if source is not None:
        template = templates.get(source.pk)
    else:
        found = [t for t in templates.values() if _resolve(t, unit) == component.name]
        template = found[0] if len(found) == 1 else None
    if template is None:
        return
    for pin in pins:
        if getattr(pin, f"{field}_id") == template.pk:
            place(component, model, pin)


def unplace(pin):
    """Take a type's pin off every unit: a port position it was on goes back to an in + out pair."""
    for row in DeviceOrModuleOpticalPin.objects.filter(pin=pin):
        port_field = "front_port" if row.front_port_id else "rear_port" if row.rear_port_id else None
        if port_field is None:
            row.delete()
        elif row.direction == BIDI:
            fibre = {"device_id": row.device_id, "module_id": row.module_id, f"{port_field}_id": getattr(row, f"{port_field}_id"),
                     "position": row.position}
            row.delete()
            DeviceOrModuleOpticalPin.objects.bulk_create(
                [DeviceOrModuleOpticalPin(**fibre, direction=direction) for direction in (IN, OUT)]
            )
        else:
            DeviceOrModuleOpticalPin.objects.filter(pk=row.pk).update(pin=None)


def units_of(hardware_type_pin):
    """The installed units of a pin's type."""
    if hardware_type_pin.device_type_id:
        return Device.objects.filter(device_type_id=hardware_type_pin.device_type_id)
    return Module.objects.filter(module_type_id=hardware_type_pin.module_type_id).select_related(
        "module_bay", "device"
    )


def _where(pin):
    """The component model and template a type's pin surfaces on (or faces), or (None, None)."""
    for model, field in TEMPLATE_FIELD.items():
        if getattr(pin, f"{field}_id"):
            return model, getattr(pin, field)
    return None, None


def component_on(unit, model, template):
    """The unit's component with the template's exact resolved name, or None."""
    if isinstance(unit, Module):
        components = model.objects.filter(module=unit)
    else:
        components = model.objects.filter(device=unit, module__isnull=True)
    return components.filter(name=_resolve(template, unit)).first()


PLACEMENT = (
    "direction", "front_port_template_id", "rear_port_template_id", "port_position",
    "interface_template_id", "module_bay_template_id", "connector",
)


def placement(pin):
    """What decides where a type's pin is on its units."""
    return tuple(getattr(pin, field) for field in PLACEMENT)


def placement_changed(pin):
    """Whether saving `pin` moves it on its units (a new pin does)."""
    if pin.pk is None:
        return True
    old = DeviceOrModuleTypeOpticalPin.objects.filter(pk=pin.pk).first()
    return old is None or placement(old) != placement(pin)


def missing_components(pin):
    """The units of the pin's type that have no component where the pin surfaces (for `clean()`)."""
    model, template = _where(pin)
    if model is None:
        return []
    return [unit for unit in units_of(pin) if component_on(unit, model, template) is None]


def sync(pin):
    """A type's pin was added or changed: every unit of the type follows."""
    unplace(pin)
    model, template = _where(pin)
    for unit in units_of(pin):
        fields = {"device": unit, "module": None} if isinstance(unit, Device) else {"device": None, "module": unit}
        if model in (None, ModuleBay):  # a row of its own: inside the unit, or facing a bay
            DeviceOrModuleOpticalPin.objects.get_or_create(pin=pin, **fields, defaults={"direction": pin.direction})
        if model is None:
            continue
        component = component_on(unit, model, template)
        if component is not None:  # otherwise the check at commit names the unit
            place(component, model, pin)

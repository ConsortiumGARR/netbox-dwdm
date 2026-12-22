"""
Where light goes: a trace through installed hardware.

The hardware is described on types (blocks, pins, internal links); NetBox records how the
units are put together (cables, front ⇄ rear port mappings, modules installed in bays). The
trace walks both at once, from a pin of an installed unit or from a NetBox component, and
returns everything it reaches. Nothing about it is stored: it is worked out from the rows on
every call.

How each step is crossed:

* an internal link of the unit's type, in the direction light flows (a BiDi link both ways);
* a bay connector: a card's pin on connector C meets the pin its parent has on that bay and C;
* the faceplate and interfaces: a pin on a front port position or an interface leaves through
  the installed component, follows cables and port mappings, and enters the unit whose pin is
  on the component where they end;
* a passive block: every in pin to every out pin, narrowed by the pins' passbands; on a block
  with a common port (a `bidi` pin: circulator, diplexer, bidirectional mux), the in pins go
  into the common port and the common port goes to the out pins, never in to out directly;
* a switching block (WSS, OXC): through the cross-connects set on that unit, on their frequency
  slot; where none matches, the trace stops there and reports the block.

A trace runs both ways: downstream, where the light goes, and upstream, where it comes from. It
carries a frequency range that narrows at every passband; it stops where the range becomes empty.
The light ends at an interface no pin is on: a transceiver (`digital.py` follows the signal on).

Components are named by their model label and id, for example `("dcim.frontport", 12, 1)`
for position 1 of front port 12: any NetBox object a cable ends on can be on a trace.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field

from dcim.models import Device, Module, ModuleBay, PortMapping
from dcim.models.cables import CableTermination
from django.apps import apps

from .choices import BlockTypeChoices, DirectionChoices
from .models import InternalOpticalLink, OpticalCrossConnect, DeviceOrModuleTypeOpticalPin


def _natural(name):
    """A name's natural sort key: numbers by value, so "2A" comes before "10A"."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.lower()) for part in re.split(r"(\d+)", name or "")]


IN = DirectionChoices.DIRECTION_IN
OUT = DirectionChoices.DIRECTION_OUT
BIDI = DirectionChoices.DIRECTION_BIDI

DOWN, UP = 1, -1  # downstream: where the light goes; upstream: where it comes from

PASSIVE = frozenset({
    BlockTypeChoices.TYPE_MUX, BlockTypeChoices.TYPE_DEMUX, BlockTypeChoices.TYPE_SPLITTER,
    BlockTypeChoices.TYPE_COMBINER, BlockTypeChoices.TYPE_FILTER, BlockTypeChoices.TYPE_AMPLIFIER,
    BlockTypeChoices.TYPE_VOA, BlockTypeChoices.TYPE_CIRCULATOR,
})
SWITCHING = frozenset({BlockTypeChoices.TYPE_WSS, BlockTypeChoices.TYPE_OXC})

FRONT_PORT, REAR_PORT, INTERFACE = "dcim.frontport", "dcim.rearport", "dcim.interface"
# Where a pin can be on a NetBox component: the component's model label -> the pin's template field.
PORT_FIELDS = {FRONT_PORT: "front_port_template", REAR_PORT: "rear_port_template", INTERFACE: "interface_template"}


def surface_of(pin):
    """
    Where a pin surfaces on a NetBox component, as (model label, template id, position); None for a
    pin elsewhere (a bay connector, or nowhere).
    """
    if pin.front_port_template_id:
        return FRONT_PORT, pin.front_port_template_id, pin.port_position
    if pin.rear_port_template_id:
        return REAR_PORT, pin.rear_port_template_id, pin.port_position
    if pin.interface_template_id:
        return INTERFACE, pin.interface_template_id, 1
    return None


def label(model):
    """The model label a lane names its component by, for example `dcim.frontport`."""
    return model._meta.label_lower


@dataclass(frozen=True)
class Unit:
    """An installed unit: a device (for what its device type describes) or a module."""

    kind: str  # "device" or "module"
    id: int

    @classmethod
    def of(cls, obj):
        """The unit a NetBox component, module or device belongs to."""
        if isinstance(obj, Device):
            return cls("device", obj.pk)
        if isinstance(obj, Module):
            return cls("module", obj.pk)
        if obj.module_id:
            return cls("module", obj.module_id)
        return cls("device", obj.device_id)

    def __str__(self):
        return f"{self.kind}:{self.id}"


@dataclass
class TraceResult:
    """Everything a trace reached, as ids ready for JSON."""

    pins: set = field(default_factory=set)  # (unit, pin id)
    blocks: set = field(default_factory=set)  # (unit, block id)
    links: set = field(default_factory=set)  # (unit, internal link id)
    lanes: set = field(default_factory=set)  # (model label, component id, position)
    cables: set = field(default_factory=set)  # cable id
    mappings: set = field(default_factory=set)  # port mapping id
    bays: set = field(default_factory=set)  # (module id, connector): a card joined to its parent
    cross_connects: set = field(default_factory=set)  # (kind, id)
    odu_blocks: set = field(default_factory=set)  # (unit, ODU block id): the digital layer's, from digital.py
    stops: list = field(default_factory=list)  # where the trace could not go on, and why

    def merge(self, other):
        """Add what another trace reached."""
        for name in ("pins", "blocks", "links", "lanes", "cables", "mappings", "bays", "cross_connects", "odu_blocks"):
            getattr(self, name).update(getattr(other, name))
        for stop in other.stops:
            if stop not in self.stops:
                self.stops.append(stop)
        return self

    def stop(self, reason, **where):
        entry = {"reason": reason, **where}
        if entry not in self.stops:
            self.stops.append(entry)

    def as_dict(self):
        return {
            "pins": sorted([str(unit), pin] for unit, pin in self.pins),
            "blocks": sorted([str(unit), block] for unit, block in self.blocks),
            "links": sorted([str(unit), link] for unit, link in self.links),
            "lanes": sorted([kind, pk, position] for kind, pk, position in self.lanes),
            "cables": sorted(self.cables),
            "mappings": sorted(self.mappings),
            "bays": sorted([module, connector] for module, connector in self.bays),
            "cross_connects": sorted([kind, pk] for kind, pk in self.cross_connects),
            "odu_blocks": sorted([str(unit), block] for unit, block in self.odu_blocks),
            "stops": self.stops,
        }


def narrow(span, start, end):
    """The part of a frequency span (None: any) inside [start, end); None bounds leave it as is."""
    if start is None or end is None:
        return span
    if span is None:
        return (start, end)
    lo, hi = max(span[0], start), min(span[1], end)
    return (lo, hi) if lo < hi else ()


class TypeHardware:
    """The pins and internal links of one hardware type, indexed for the trace."""

    def __init__(self, pins, links):
        self.pins = {pin.pk: pin for pin in pins}
        self.block_pins = defaultdict(list)
        # (model label, template id, position, direction) -> pin, for the pins on front ports,
        # rear ports and interfaces (an interface is one position).
        self.on_port = {}
        self.on_connector = defaultdict(list)  # (module bay template or None, connector) -> pins
        for pin in pins:
            if pin.optical_block_id:
                self.block_pins[pin.optical_block_id].append(pin)
            if (port := surface_of(pin)) is not None:
                self.on_port[(*port, pin.direction)] = pin
            if pin.connector:
                self.on_connector[(pin.module_bay_template_id, pin.connector)].append(pin)
        self.links_from = {}
        self.links_to = {}
        self.bidi_links = {}  # a BiDi pin -> its link, which carries light both ways
        for link in links:
            source = self.pins[link.source_pin_id]
            if source.direction == BIDI:
                self.bidi_links[link.source_pin_id] = link
                self.bidi_links[link.target_pin_id] = link
            else:
                self.links_from[link.source_pin_id] = link
                self.links_to[link.target_pin_id] = link

    def next_link(self, pin, way):
        """The optical link light takes from `pin` downstream, or arrives by upstream."""
        if pin.direction == BIDI:
            return self.bidi_links.get(pin.pk)
        return (self.links_from if way == DOWN else self.links_to).get(pin.pk)


class Tracer:
    """
    Traces through the installed hardware. Reads lazily and caches per hardware type and per
    unit, so one tracer can serve several traces over the same units.

    With a `user`, only objects the user may view are read: the trace stops where it would
    need anything else.
    """

    def __init__(self, user=None):
        self.user = user
        self._types = {}
        self._units = {}
        self._templates = {}  # (unit, template model, template id) -> installed component or None
        self._components = {}  # (unit, model) -> {name: component}
        self._cross_connects = {}  # (unit, model) -> cross-connects set on the unit

    # Reading

    def _objects(self, model):
        """
        The rows of `model` the user may view. A model without object permissions (a port mapping,
        which NetBox keeps private) is read whole: it is only ever reached through a port the user
        may view.
        """
        queryset = model.objects.all()
        if self.user and hasattr(queryset, "restrict"):
            return queryset.restrict(self.user, "view")
        return queryset

    def unit(self, unit):
        """The Device or Module of a unit, or None when it cannot be read."""
        if unit not in self._units:
            if unit.kind == "device":
                obj = self._objects(Device).select_related("device_type").filter(pk=unit.id).first()
            else:
                obj = (
                    self._objects(Module)
                    .select_related("module_type", "module_bay", "module_bay__module", "device")
                    .filter(pk=unit.id)
                    .first()
                )
            self._units[unit] = obj
        return self._units[unit]

    def hardware(self, unit):
        """The hardware description of the unit's type."""
        obj = self.unit(unit)
        if obj is None:
            return None
        key = ("device_type", obj.device_type_id) if unit.kind == "device" else ("module_type", obj.module_type_id)
        if key not in self._types:
            this_type = {f"{key[0]}_id": key[1]}
            pins = list(self._objects(DeviceOrModuleTypeOpticalPin).filter(**this_type).select_related("optical_block"))
            links = list(self._objects(InternalOpticalLink).filter(**{f"source_pin__{key[0]}_id": key[1]}))
            self._types[key] = TypeHardware(pins, links)
        return self._types[key]

    def cross_connects(self, unit, model):
        """The optical cross-connects set on a unit."""
        if (unit, model) not in self._cross_connects:
            self._cross_connects[(unit, model)] = list(self._objects(model).filter(**{f"{unit.kind}_id": unit.id}))
        return self._cross_connects[(unit, model)]

    def _unit_components(self, unit, model):
        if (unit, model) not in self._components:
            if unit.kind == "module":
                qs = self._objects(model).filter(module_id=unit.id)
            else:
                qs = self._objects(model).filter(device_id=unit.id, module__isnull=True)
            self._components[(unit, model)] = {component.name: component for component in qs}
        return self._components[(unit, model)]

    def _resolved_name(self, unit, template):
        obj = self.unit(unit)
        try:
            return template.resolve_name(**{"module" if unit.kind == "module" else "device": obj})
        except Exception:  # a placeholder the unit's bay cannot fill
            return None

    def installed(self, unit, template, model):
        """
        The component NetBox created on the unit from `template`: the one with its resolved name,
        or, when people renamed the unit's components, the one in its place (`_renamed`).
        """
        key = (unit, type(template), template.pk)
        if key not in self._templates:
            found = self._unit_components(unit, model).get(self._resolved_name(unit, template))
            if found is None:
                found = self._renamed(unit, type(template), model).get(template.pk)
            self._templates[key] = found
        return self._templates[key]

    def _renamed(self, unit, template_model, model):
        """
        NetBox does not record which template a component came from, so a renamed component is
        found by what is left: the unit's components no template's name finds, and the type's
        templates that find none. NetBox creates a unit's components at once, in its templates'
        order, so within each group of the same type and number of positions, when the group has
        as many of one as of the other, they pair up in that order: the templates by name, the
        components by creation (whatever they are called now). Returns {template pk: component}.
        """
        key = (unit, template_model, "renamed")
        if key not in self._templates:
            pairs = {}
            obj = self.unit(unit)
            hardware_type = obj and (obj.module_type if unit.kind == "module" else obj.device_type)
            if hardware_type is not None:
                field = "module_type" if unit.kind == "module" else "device_type"
                templates = list(self._objects(template_model).filter(**{field: hardware_type}))
                components = self._unit_components(unit, model)
                names = {self._resolved_name(unit, t) for t in templates}

                def shape(x):
                    return getattr(x, "type", None), getattr(x, "positions", None)

                left_templates, left_components = defaultdict(list), defaultdict(list)
                for t in templates:
                    if self._resolved_name(unit, t) not in components:
                        left_templates[shape(t)].append(t)
                for c in components.values():
                    if c.name not in names:
                        left_components[shape(c)].append(c)
                for group, ts in left_templates.items():
                    cs = left_components.get(group, [])
                    if len(ts) == len(cs):
                        ts.sort(key=lambda t: getattr(t, "_name", None) or _natural(t.name))
                        cs.sort(key=lambda c: c.pk)
                        pairs.update({t.pk: c for t, c in zip(ts, cs)})
            self._templates[key] = pairs
        return self._templates[key]

    def template_of(self, unit, component, templates):
        """Which of `templates` the unit's `component` was created from."""
        for template in templates:
            if self.installed(unit, template, type(component)) == component:
                return template
        return None

    def first_port(self, interface):
        """
        Where the light of a transceiver's interface enters the optical system: the first front port
        position with pins along its cables and patch panels, as (front port, position), or None.
        """
        walk = _Walk(self, TraceResult())
        lanes = [(INTERFACE, interface.pk, 1)]
        seen = set(lanes)
        while lanes:
            lanes = [far for lane in lanes for far in walk._across_cable(lane) + walk._across_mapping(lane) if far not in seen]
            seen.update(lanes)
            for kind, pk, position in lanes:
                component = walk._component(kind, pk) if kind == FRONT_PORT else None
                hardware = self.hardware(Unit.of(component)) if component is not None else None
                if hardware and walk.pins_on(Unit.of(component), hardware, component, position):
                    return component, position
        return None

    # Starting points

    def from_transceiver(self, interface, span=None, downstream_only=False, until=()):
        """
        Trace from a transceiver: the light it sends from its interface (downstream) and the light
        that reaches it (upstream), along what NetBox cables to the interface, into the pins met. When
        the type has optics on the interface, from its pins there. The trace ends at the lanes in
        `until`.
        """
        unit = Unit.of(interface)
        hardware = self.hardware(unit)
        result = TraceResult()
        ways = (DOWN,) if downstream_only else (DOWN, UP)
        walk = _Walk(self, result, until=set(until), ways=ways)
        lane = (INTERFACE, interface.pk, 1)
        pins = walk.pins_on(unit, hardware, interface, 1) if hardware else []
        result.lanes.add(lane)
        if pins:
            for pin in pins:
                walk.optical_start(unit, pin.pk, span)
        else:
            for way in ways:
                walk.physical((lane,), TRANSMITTER, span, way, IN if way == DOWN else OUT)
        walk.run()
        return result

    def from_pin(self, unit, pin, span=None):
        """Trace from a pin of an installed unit, both ways."""
        result = TraceResult()
        state = _Walk(self, result)
        state.optical_start(unit, pin.pk, span)
        state.run()
        return result

    def from_component(self, component, position=None, span=None, downstream_only=False, until=()):
        """
        Trace from a NetBox component: every pin on it, or just the cables and port mappings
        when no pin is. `span` limits the light to a frequency range; `downstream_only` follows
        light only where it goes; the trace ends at the lanes in `until`, for example the far
        far end of a spectrum service.
        """
        result = TraceResult()
        state = _Walk(self, result, until=set(until), ways=(DOWN,) if downstream_only else (DOWN, UP))
        unit = Unit.of(component)
        hardware = self.hardware(unit)
        kind = label(type(component))
        positions = [position] if position else range(1, (getattr(component, "positions", 1) or 1) + 1)
        started = False
        if hardware:
            for pos in positions:
                for pin in state.pins_on(unit, hardware, component, pos):
                    started = True
                    state.optical_start(unit, pin.pk, span)
        if not started:
            for pos in positions:
                state.physical_start((kind, component.pk, pos))
        state.run()
        return result


class _Transmitter:
    """Where a trace from a transceiver starts: its interface, light both ways (it is no pin of a type)."""

    pk = None
    direction = BIDI


TRANSMITTER = _Transmitter()


class _Walk:
    """One trace in progress: a work list of steps, each visited once."""

    def __init__(self, tracer, result, until=(), ways=(DOWN, UP)):
        self.tracer = tracer
        self.result = result
        self.todo = []
        self.seen = set()
        self.until = until
        self.ways = ways

    def push(self, *step):
        if step not in self.seen:
            self.seen.add(step)
            self.todo.append(step)

    def run(self):
        while self.todo:
            kind, *args = self.todo.pop()
            getattr(self, f"_{kind}")(*args)

    # Optical

    def optical_start(self, unit, pin_id, span):
        """Start at an optical pin, downstream and (unless told otherwise) upstream."""
        for way in self.ways:
            self.push("arrive", unit, pin_id, span, way, "start")

    def optical(self, unit, pin_id, span, way, came):
        self.push("arrive", unit, pin_id, span, way, came)

    def _arrive(self, unit, pin_id, span, way, came):
        """
        The trace reaches a pin from a link or from where the pin surfaces (`came`), or starts
        there. Downstream, a pin light enters by is an `in` pin; upstream, an `out` pin.
        """
        hardware = self.tracer.hardware(unit)
        pin = hardware.pins[pin_id]
        self.result.pins.add((unit, pin.pk))
        start = came == "start"
        if pin.direction == BIDI:
            self.arrive_bidi(unit, hardware, pin, span, way, came)
            return
        entry = IN if way == DOWN else OUT
        if pin.optical_block_id:
            if pin.direction == entry:
                self.through_block(unit, hardware, pin, span, way)
            elif start:
                self.leave(unit, hardware, pin, span, way)
            return
        if pin.direction == entry:  # a pin of the type itself, where light enters it (downstream)
            if start:
                self.cross_surface(unit, hardware, pin, span, opposite(way))
            self.follow_link(unit, hardware, pin, span, way)
        else:  # where light leaves the type (downstream)
            if start:
                self.follow_link(unit, hardware, pin, span, opposite(way))
            self.cross_surface(unit, hardware, pin, span, way)

    def arrive_bidi(self, unit, hardware, pin, span, way, came):
        """
        A BiDi pin is one fibre, both ways: light reaching it from outside goes on inside (into its
        block, or along its link), light from inside goes out. A trace starting there goes both.
        """
        if pin.optical_block_id:
            self.through_block(unit, hardware, pin, span, way)
            if came == "start":
                self.leave(unit, hardware, pin, span, way)
            return
        if came != "link":
            self.follow_link(unit, hardware, pin, span, way)
        if came != "surface":
            self.cross_surface(unit, hardware, pin, span, way)

    def leave(self, unit, hardware, pin, span, way):
        """The trace leaves a block through `pin`: along its link, or out where it surfaces."""
        self.result.pins.add((unit, pin.pk))
        if hardware.next_link(pin, way):
            self.follow_link(unit, hardware, pin, span, way)
        else:
            self.cross_surface(unit, hardware, pin, span, way)

    def follow_link(self, unit, hardware, pin, span, way):
        link = hardware.next_link(pin, way)
        if link is None:
            return
        self.result.links.add((unit, link.pk))
        if pin.direction == BIDI:
            other = link.target_pin_id if link.source_pin_id == pin.pk else link.source_pin_id
        else:
            other = link.target_pin_id if way == DOWN else link.source_pin_id
        self.optical(unit, other, span, way, "link")

    def through_block(self, unit, hardware, pin, span, way):
        block = pin.optical_block
        self.result.blocks.add((unit, block.pk))
        span = narrow(span, pin.passband_start, pin.passband_end)
        if span == ():
            return
        exit_direction = OUT if way == DOWN else IN
        if block.block_type in PASSIVE:
            optical = [p for p in hardware.block_pins[block.pk] if p.pk != pin.pk]
            common = next((p for p in optical if p.direction == BIDI), None)
            if pin.direction == BIDI or common is None:
                exits = [p for p in optical if p.direction == exit_direction]
            else:
                exits = [common]  # in pins go into the common port, out pins come from it
            for other in exits:
                narrowed = narrow(span, other.passband_start, other.passband_end)
                if narrowed != ():
                    self.leave(unit, hardware, other, narrowed, way)
        elif block.block_type in SWITCHING:
            self.through_switch(unit, hardware, block, pin, span, way)

    def through_switch(self, unit, hardware, block, pin, span, way):
        """
        Light through a WSS or OXC: along each cross-connect from this pin (downstream) or to it
        (upstream), on the part of the traced spectrum inside its slot.
        """
        went = False
        for xc in self.tracer.cross_connects(unit, OpticalCrossConnect):
            near, far = (xc.source_pin_id, xc.target_pin_id) if way == DOWN else (xc.target_pin_id, xc.source_pin_id)
            if near != pin.pk:
                continue
            narrowed = narrow(span, xc.frequency_start, xc.frequency_end)
            if narrowed == ():
                continue
            went = True
            self.result.cross_connects.add(("optical", xc.pk))
            self.leave(unit, hardware, hardware.pins[far], narrowed, way)
        if not went:
            self.result.stop("switch", unit=str(unit), block=block.pk, pin=pin.pk)

    # Surfaces: where a pin meets other hardware

    def cross_surface(self, unit, hardware, pin, span, way):
        """
        Out of the unit where `pin` surfaces, into the pins it meets: downstream an `in` pin,
        upstream an `out` pin, or a BiDi pin either way.
        """
        tracer = self.tracer
        want = IN if way == DOWN else OUT
        if (port := surface_of(pin)) is not None:
            kind, _, position = port
            template = pin.front_port_template or pin.rear_port_template or pin.interface_template
            component = tracer.installed(unit, template, apps.get_model(kind))
            if component is None:
                self.result.stop("not installed", unit=str(unit), pin=pin.pk)
                return
            self.physical(((kind, component.pk, position),), pin, span, way, want)
        if pin.connector:
            self.cross_bay(unit, pin, span, way, want)

    def _meet(self, unit, pin, span, way):
        """Enter a pin met at a surface."""
        self.optical(unit, pin.pk, span, way, "surface")

    def _meets(self, pin, other, want):
        """Whether `other` takes the light: the wanted direction, or a single fibre (both ways)."""
        return other.direction in (want, BIDI)

    def cross_bay(self, unit, pin, span, way, want):
        tracer = self.tracer
        if pin.module_bay_template_id is None:
            # A card's connector: the parent's pin on the bay the card is installed in.
            if unit.kind != "module":
                return
            module = tracer.unit(unit)
            bay = module.module_bay
            parent = Unit("module", bay.module_id) if bay.module_id else Unit("device", module.device_id)
            parent_hardware = tracer.hardware(parent)
            if parent_hardware is None:
                return
            for (bay_template_id, connector), pins in parent_hardware.on_connector.items():
                if connector != pin.connector or bay_template_id is None:
                    continue
                for other in pins:
                    if not self._meets(pin, other, want):
                        continue
                    if tracer.installed(parent, other.module_bay_template, ModuleBay) == bay:
                        self.result.bays.add((module.pk, pin.connector))
                        self._meet(parent, other, span, way)
        else:
            # A parent's pin on one of its bays: the card installed there.
            bay = tracer.installed(unit, pin.module_bay_template, ModuleBay)
            card = getattr(bay, "installed_module", None) if bay else None
            if card is None:
                self.result.stop("empty bay", unit=str(unit), pin=pin.pk)
                return
            child = Unit("module", card.pk)
            child_hardware = tracer.hardware(child)
            if child_hardware is None:
                return
            for other in child_hardware.on_connector.get((None, pin.connector), ()):
                if self._meets(pin, other, want):
                    self.result.bays.add((card.pk, pin.connector))
                    self._meet(child, other, span, way)

    # NetBox cabling

    def physical_start(self, lane):
        self.physical((lane,), None, None, None, None)

    def physical(self, lanes, pin, span, way, want):
        """
        From lanes of NetBox components, along cables and port mappings, to the components
        where pins wait. A lane with a pin on it is where the cabling ends; with `pin` None
        (a trace from a component without pins) the cabling is followed to its ends.
        """
        queue = list(lanes)
        seen = set(queue)
        first = True
        while queue:
            next_queue = []
            for lane in queue:
                self.result.lanes.add(lane)
                if lane in self.until:
                    continue  # where the trace was told to end
                if not first and pin is not None and self._deliver(lane, pin, span, way, want):
                    continue
                for far in self._across_cable(lane) + self._across_mapping(lane):
                    if far not in seen:
                        seen.add(far)
                        next_queue.append(far)
            queue, first = next_queue, False

    def pins_on(self, unit, hardware, component, position):
        """The pins of the unit that surface on its `component` at `position`."""
        kind = label(type(component))
        if kind not in PORT_FIELDS:
            return []
        field = PORT_FIELDS[kind]
        candidates = [pin for (k, *_), pin in hardware.on_port.items() if k == kind]
        template = self.tracer.template_of(unit, component, {getattr(pin, field) for pin in candidates})
        if template is None:
            return []
        lane = 1 if kind == INTERFACE else position
        return [
            pin for pin in candidates
            if getattr(pin, f"{field}_id") == template.pk and surface_of(pin)[2] == lane
        ]

    def _component(self, kind, pk):
        return self.tracer._objects(apps.get_model(kind)).filter(pk=pk).first()

    def _deliver(self, lane, pin, span, way, want):
        """Whether the lane is on a component with pins; if so, enter the ones `pin` meets."""
        kind, pk, position = lane
        if kind not in PORT_FIELDS:
            return False
        component = self._component(kind, pk)
        if component is None:
            return True  # cannot be read: stop here
        unit = Unit.of(component)
        hardware = self.tracer.hardware(unit)
        if hardware is None:
            return False
        met = self.pins_on(unit, hardware, component, position)
        if not met:
            return False
        for other in met:
            if self._meets(pin, other, want):
                self._meet(unit, other, span, way)
        return True

    def _across_cable(self, lane):
        """The lanes at the far end of the cable on this lane."""
        kind, pk, position = lane
        component = self._component(kind, pk)
        if component is None or not getattr(component, "cable_id", None):
            return []
        self.result.cables.add(component.cable_id)
        far_end = "B" if component.cable_end == "A" else "A"
        terminations = list(
            CableTermination.objects.filter(cable_id=component.cable_id).select_related("cable", "termination_type")
        )
        near = [t for t in terminations if t.cable_end == component.cable_end]
        far = [t for t in terminations if t.cable_end == far_end]
        this = next((t for t in near if t.termination_id == pk and self._kind(t) == kind), None)
        if this is None:
            return []
        lanes = []
        profile_class = this.cable.profile_class
        if profile_class and this.connector is not None and this.positions:
            if position > len(this.positions):
                return []
            mapped = profile_class().get_mapped_position(this.cable_end, this.connector, this.positions[position - 1])
            if not mapped:
                return []
            far_connector, far_position = mapped
            for t in far:
                if t.connector == far_connector and t.positions and far_position in t.positions:
                    lanes.append(self._lane(t, t.positions.index(far_position) + 1))
        elif len(near) == len(far):
            # No profile: the n-th termination of one end meets the n-th of the other, lane to lane.
            other = far[near.index(this)]
            lanes.append(self._lane(other, position))
        return lanes

    @staticmethod
    def _kind(termination):
        content_type = termination.termination_type
        return f"{content_type.app_label}.{content_type.model}"

    def _lane(self, termination, position):
        return (self._kind(termination), termination.termination_id, position)

    def _across_mapping(self, lane):
        """Through a patch panel or card: front port position ⇄ rear port position."""
        kind, pk, position = lane
        mappings = self.tracer._objects(PortMapping)
        if kind == FRONT_PORT:
            found = mappings.filter(front_port_id=pk, front_port_position=position)
            lanes = [(REAR_PORT, m.rear_port_id, m.rear_port_position) for m in found]
        elif kind == REAR_PORT:
            found = mappings.filter(rear_port_id=pk, rear_port_position=position)
            lanes = [(FRONT_PORT, m.front_port_id, m.front_port_position) for m in found]
        else:
            return []
        self.result.mappings.update(m.pk for m in found)
        return lanes


def opposite(way):
    return UP if way == DOWN else DOWN

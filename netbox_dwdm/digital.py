"""
The digital layer of installed hardware (docs/design/digital-layer.md).

What the types say:

* a transceiver is an interface template: every installed interface made from it is that
  transceiver. A grey port needs none: NetBox's type of the interface (100GBASE-LR4, QSFP28) names
  its signal, and a mux names its built-in clients' (`Digital.signals`). What is described wins;
* an ODU block (a mux or a switch) has interface templates and module bay templates as ports. An
  interface port is that interface; a bay port reaches the ports with a signal of the modules
  installed in the bay (a pluggable, or a card and what is plugged into it), except those a block
  further down already has: the nearest block wins.

What is worked out here, from the rows on every call:

* where an installed interface's signal goes in (`Digital.where`): its block, and the port;
* a mux's slots: client k takes the k-th group of as many tributary slots of the line as G.709 says
  its signal takes in the line's mode (the mode of the transport signal on the line);
* the walk (`Digital.walk`): from an interface, into its block, across lines along their transport
  signals, out to the clients the signal reaches; where it stops, and why. A client split over
  two lines (reverse multiplexing) is walked part by part (`walk_service`). A line with no block (a
  coherent pluggable in a router) is client and line at once (`Digital.client_and_line`);
* a digital service's transport signals, and a transport signal's digital services: what the walks
  cross (nothing about them is stored);
* the rules of a digital cross-connect (`check_cross_connect`).

Slots are tuples of slot numbers, 1.25G each on every interface (docs/design/tributary-slots.md),
or `WHOLE` for a whole signal (a client's, or a line carrying one client in its own ODU). `ANY`
stands for every slot of a line, to find what it carries.
"""

from dataclasses import dataclass, field

from dcim.models import Interface, InterfaceTemplate, Module, ModuleBay, ModuleBayTemplate
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.models import Q

from . import g709
from .choices import signal_of_type
from .models import DigitalCrossConnect, OduBlock, OpticalTransportSignal, Transceiver
from .trace import Tracer, Unit

WHOLE = g709.WHOLE
ANY = "any"


@dataclass(frozen=True)
class Place:
    """Where an installed interface's signal goes into the digital layer: a block on a unit, by a port."""

    unit: Unit
    block: OduBlock
    port: object  # the InterfaceTemplate or ModuleBayTemplate of the block
    role: str  # "line" (a mux's line), "client" (a mux's client), "port" (a switch's)
    index: int = 0  # a mux client's position, from 1, in the natural order of the clients' names


@dataclass
class DigitalResult:
    """Everything a walk reached, as ids."""

    interfaces: set = field(default_factory=set)
    blocks: set = field(default_factory=set)  # (unit, block id)
    cross_connects: set = field(default_factory=set)
    transport_signals: set = field(default_factory=set)
    clients: set = field(default_factory=set)  # the interfaces where the signal leaves the digital layer
    arrivals: set = field(default_factory=set)  # (client interface id, the slots it leaves on there)
    stops: list = field(default_factory=list)

    def stop(self, reason, **where):
        entry = {"reason": reason, **where}
        if entry not in self.stops:
            self.stops.append(entry)

    def merge(self, other):
        self.interfaces |= other.interfaces
        self.blocks |= other.blocks
        self.cross_connects |= other.cross_connects
        self.transport_signals |= other.transport_signals
        self.clients |= other.clients
        self.arrivals |= other.arrivals
        for stop in other.stops:
            self.stop(**stop)
        return self

    def into(self, trace):
        """Add what was reached to a `TraceResult` (the site diagram draws it)."""
        trace.lanes.update(("dcim.interface", pk, 1) for pk in self.interfaces)
        trace.cross_connects.update(("digital", pk) for pk in self.cross_connects)
        trace.odu_blocks.update(self.blocks)
        for stop in self.stops:
            if stop not in trace.stops:
                trace.stops.append(stop)
        return trace


def _type_key(obj):
    """The hardware type of a Device or Module, as (field, id)."""
    if isinstance(obj, Module):
        return "module_type", obj.module_type_id
    return "device_type", obj.device_type_id


def _same(a, b):
    """Whether two slot sets carry the same ODU: both whole, or overlapping slots (ANY: every one)."""
    if a == ANY or b == ANY:
        return True
    if a == WHOLE or b == WHOLE:
        return a == b
    return bool(set(a) & set(b))


class Digital:
    """Reads the digital layer of installed units, caching per hardware type, for one request."""

    def __init__(self, tracer=None, user=None):
        self.tracer = tracer or Tracer(user)
        self._transceivers = {}  # type key -> {interface template id: Transceiver}
        self._blocks = {}  # type key -> [OduBlock]
        self._places = {}  # interface id -> Place or None
        self._signals = {}  # interface id -> [transport signals ending on it]

    # What the types say

    def transceivers_of(self, obj):
        key = _type_key(obj)
        if key not in self._transceivers:
            found = (
                Transceiver.objects.filter(**{f"interface_template__{key[0]}_id": key[1]})
                .select_related("interface_template")
                .prefetch_related("modes")
            )
            self._transceivers[key] = {t.interface_template_id: t for t in found}
        return self._transceivers[key]

    def blocks_of(self, obj):
        key = _type_key(obj)
        if key not in self._blocks:
            self._blocks[key] = list(
                OduBlock.objects.filter(**{f"{key[0]}_id": key[1]})
                .select_related("line_interface_template", "line_module_bay_template")
                .prefetch_related("interface_templates", "module_bay_templates")
            )
        return self._blocks[key]

    # Installed interfaces

    def transceiver(self, interface):
        """The transceiver an installed interface is, or None."""
        unit = Unit.of(interface)
        obj = self.tracer.unit(unit)
        if obj is None:
            return None
        for transceiver in self.transceivers_of(obj).values():
            if self.tracer.installed(unit, transceiver.interface_template, Interface) == interface:
                return transceiver
        return None

    def signals(self, interface, client=False):
        """
        The signals an interface may run at: its transceiver's modes (for a client, the grey ones, or a
        line's when it has no other), when it has some described. Otherwise the client signal of the
        mux that has it as a built-in client, or the one NetBox's type of the interface names.
        """
        transceiver = self.transceiver(interface)
        if transceiver is not None and (modes := list(transceiver.modes.all())):
            grey = {m.signal for m in modes if not m.carrier_width}
            return grey if client and grey else {m.signal for m in modes}
        place = self.where(interface)
        if place is not None and place.role == "client" and isinstance(place.port, InterfaceTemplate):
            return {place.block.client_signal}
        signal = signal_of_type(interface)
        return {signal} if signal else set()

    def is_line(self, interface):
        """Whether the interface's transceiver is a line: one with a mode that has a carrier width."""
        transceiver = self.transceiver(interface)
        return transceiver is not None and any(m.carrier_width for m in transceiver.modes.all())

    def client_and_line(self, interface):
        """
        Whether the interface is a client and its own line: a line transceiver no block has as a port
        (a coherent pluggable in a router). It carries one client, whole: nothing says other slots.
        """
        return self.where(interface) is None and self.is_line(interface)

    def where(self, interface):
        """The block the interface's signal goes into (the nearest that has it as a port), or None."""
        if interface.pk in self._places:
            return self._places[interface.pk]
        place = None
        unit = Unit.of(interface)
        obj = self.tracer.unit(unit)
        if obj is not None:
            template = self._port_template(unit, obj, interface)
            if template is not None:
                place = self._place(unit, obj, template)
            # Out of its module only with a signal: a transceiver described, or a type that names one.
            has_signal = place is None and (signal_of_type(interface) or self.transceiver(interface) is not None)
            while place is None and has_signal and unit.kind == "module":
                module = self.tracer.unit(unit)
                bay = module.module_bay
                parent = Unit("module", bay.module_id) if bay.module_id else Unit("device", module.device_id)
                parent_obj = self.tracer.unit(parent)
                if parent_obj is None:
                    break
                template = self._port_template(parent, parent_obj, bay)
                if template is not None:
                    place = self._place(parent, parent_obj, template)
                unit = parent
        self._places[interface.pk] = place
        return place

    def _port_template(self, unit, obj, component):
        """The port of the unit's blocks an installed interface or bay was made from, as its template, or None."""
        model = type(component)
        template_model = ModuleBayTemplate if model is ModuleBay else InterfaceTemplate
        for block in self.blocks_of(obj):
            for template in (block.line, *block.ports()):
                if isinstance(template, template_model) and self.tracer.installed(unit, template, model) == component:
                    return template
        return None

    def _place(self, unit, obj, template):
        """The block of the unit with `template` (an interface or a bay template) as a port, as a Place."""
        for block in self.blocks_of(obj):
            line = block.line
            if type(line) is type(template) and line.pk == template.pk:
                return Place(unit, block, template, "line")
            ports = block.ports()
            for i, port in enumerate(ports):
                if type(port) is type(template) and port.pk == template.pk:
                    role = "client" if block.is_mux else "port"
                    return Place(unit, block, port, role, i + 1)
        return None

    def reached(self, unit, block, port):
        """The installed interfaces a port of a block reaches: those whose signal goes in by it."""
        obj = self.tracer.unit(unit)
        if obj is None:
            return []
        if isinstance(port, InterfaceTemplate):
            interface = self.tracer.installed(unit, port, Interface)
            return [interface] if interface is not None else []
        bay = self.tracer.installed(unit, port, ModuleBay)
        module = getattr(bay, "installed_module", None) if bay else None
        if module is None:
            return []
        modules, todo = [], [module]
        while todo:
            m = todo.pop()
            modules.append(m.pk)
            todo.extend(
                b.installed_module for b in ModuleBay.objects.filter(module=m).select_related("installed_module")
                if getattr(b, "installed_module", None) is not None
            )
        found = []
        for interface in Interface.objects.filter(module_id__in=modules).order_by("module_id", "_name"):
            place = self.where(interface)
            if (place is not None and place.unit == unit and place.block.pk == block.pk
                    and type(place.port) is type(port) and place.port.pk == port.pk):
                found.append(interface)
        return found

    def one(self, unit, block, port):
        """The one interface a mux port reaches, or (None, why). Of several, the one with a transceiver described."""
        reached = self.reached(unit, block, port)
        if len(reached) > 1:
            described = [i for i in reached if self.transceiver(i) is not None]
            reached = described if len(described) == 1 else reached
        if len(reached) == 1:
            return reached[0], None
        if reached:
            return None, "several transceivers"
        bay = self.tracer.installed(unit, port, ModuleBay) if isinstance(port, ModuleBayTemplate) else None
        return None, ("no signal" if getattr(bay, "installed_module", None) else "empty bay")

    # Lines

    def transport_signals(self, interface):
        if interface.pk not in self._signals:
            self._signals[interface.pk] = list(
                OpticalTransportSignal.objects.filter(Q(a_interface=interface) | Q(z_interface=interface))
                .select_related("mode", "a_interface", "z_interface")
            )
        return self._signals[interface.pk]

    def line_signal(self, interface):
        """The signal a line runs at: the mode of its transport signal, or None when it has none."""
        signals = self.transport_signals(interface)
        return signals[0].mode.signal if signals else None

    @staticmethod
    def mux_slots(mux, index, line_signal):
        """The line slots of a mux's client `index` (from 1) at `line_signal`: WHOLE, a tuple, or None (no room)."""
        how = g709.carried(mux.client_signal, line_signal)
        if how is None:
            return None
        if how == WHOLE:
            return WHOLE if index == 1 else None
        if index * how > g709.line_slots(line_signal):
            return None
        return tuple(range((index - 1) * how + 1, index * how + 1))

    # The walk

    def connections(self, place, interface, slots, result):
        """From an interface into its block, on `slots`: [(interface, slots)] it reaches on the other side."""
        unit, block = place.unit, place.block
        if block.is_mux:
            line, why = self.one(unit, block, block.line)
            if line is None:
                result.stop(why, unit=str(unit), block=block.pk, port=block.line.name)
                return []
            signal = self.line_signal(line)
            if signal is None:
                result.stop("no transport signal", unit=str(unit), block=block.pk, interface=line.pk)
                return []
            if place.role == "client":
                mine = self.mux_slots(block, place.index, signal)
                if mine is None:
                    result.stop("does not fit", unit=str(unit), block=block.pk, interface=interface.pk)
                    return []
                return [(line, mine)]
            found = []
            for i, port in enumerate(block.ports()):
                theirs = self.mux_slots(block, i + 1, signal)
                if theirs is not None and _same(theirs, slots):
                    client, why = self.one(unit, block, port)
                    if client is None:
                        result.stop(why, unit=str(unit), block=block.pk, port=port.name)
                    else:
                        found.append((client, WHOLE))
            return found
        found = []
        for xc in DigitalCrossConnect.objects.filter(Q(a_interface=interface) | Q(z_interface=interface)).select_related(
            "a_interface", "z_interface"
        ):
            if xc.a_interface_id == interface.pk:
                mine, far, far_slots = xc.a_tributary_slots, xc.z_interface, xc.z_tributary_slots
            else:
                mine, far, far_slots = xc.z_tributary_slots, xc.a_interface, xc.a_tributary_slots
            if _same(tuple(mine) or WHOLE, slots):
                result.cross_connects.add(xc.pk)
                found.append((far, tuple(far_slots) or WHOLE))
        if not found:
            result.stop("switch", unit=str(unit), block=block.pk, interface=interface.pk)
        return found

    def parts(self, client):
        """How a client's signal goes into its switch: in the parts its cross-connects give, or [WHOLE]."""
        parts = set()
        for xc in DigitalCrossConnect.objects.filter(Q(a_interface=client) | Q(z_interface=client)):
            mine = xc.a_tributary_slots if xc.a_interface_id == client.pk else xc.z_tributary_slots
            if mine:
                parts.add(tuple(sorted(mine)))
        return sorted(parts) or [WHOLE]

    def walk(self, start, slots=WHOLE):
        """From an installed interface's signal (whole, a part of it, or ANY slot of a line): everything it reaches."""
        result = DigitalResult()
        start_slots = slots
        # A client that is its own line has no block to go into: its signal is on the line already.
        todo, seen = [(start, slots, "block" if self.client_and_line(start) else "start")], set()
        while todo:
            interface, slots, came = todo.pop()
            if (interface.pk, slots, came) in seen:
                continue
            seen.add((interface.pk, slots, came))
            result.interfaces.add(interface.pk)
            if came in ("start", "line"):
                place = self.where(interface)
                if place is None:
                    if came == "start":
                        result.stop("no block" if self.signals(interface) else "no signal", interface=interface.pk)
                    else:  # a line that ends here (a router port, for one): it takes the signal as it left
                        result.clients.add(interface.pk)
                        result.arrivals.add((interface.pk, start_slots))
                    continue
                result.blocks.add((place.unit, place.block.pk))
                for other, other_slots in self.connections(place, interface, slots, result):
                    todo.append((other, other_slots, "block"))
                continue
            # Out of a block: across a line, or a client, where the signal leaves.
            place = self.where(interface)
            if not (place is not None and place.role == "line") and not self.is_line(interface):
                result.clients.add(interface.pk)
                result.arrivals.add((interface.pk, slots))
                continue
            signals = self.transport_signals(interface)
            if not signals:
                result.stop("no transport signal", interface=interface.pk)
            for signal in signals:
                result.transport_signals.add(signal.pk)
                far = signal.z_interface if signal.a_interface_id == interface.pk else signal.a_interface
                todo.append((far, slots, "line"))
        return result


def walk_service(service, digital=None):
    """A digital service's walk from its A client, part by part: [(part, DigitalResult)]."""
    digital = digital or Digital()
    return [(part, digital.walk(service.a_interface, part)) for part in digital.parts(service.a_interface)]


def transport_signals_of(service, digital=None):
    """The transport signals a digital service's walk crosses."""
    crossed = set()
    for _part, walk in walk_service(service, digital):
        crossed |= walk.transport_signals
    return OpticalTransportSignal.objects.filter(pk__in=crossed)


def digital_services_of(signal, digital=None):
    """The digital services whose walk crosses a transport signal: those of the clients its lines reach."""
    from .models import OpticalDigitalService

    digital = digital or Digital()
    clients = set()
    for end in (signal.a_interface, signal.z_interface):
        clients |= digital.walk(end, ANY).clients
    found = [
        service.pk
        for service in OpticalDigitalService.objects.filter(Q(a_interface_id__in=clients) | Q(z_interface_id__in=clients))
        if any(signal.pk in walk.transport_signals for _part, walk in walk_service(service, digital))
    ]
    return OpticalDigitalService.objects.filter(pk__in=found)


def client_signal(a, z, digital=None):
    """
    The one client signal two interfaces both have (`Digital.signals`), as (signal, [it]); else
    (None, the signals they share).
    """
    digital = digital or Digital()
    shared = None
    for interface in (a, z):
        signals = digital.signals(interface, client=True)
        shared = signals if shared is None else shared & signals
    shared = sorted(shared)
    return (shared[0] if len(shared) == 1 else None), shared


def resolve_client_signal(signal, a, z, digital=None):
    """The client signal given, or else the one both ends have. Raises ValidationError."""
    if signal:
        return signal
    found, shared = client_signal(a, z, digital)
    if found is None:
        raise ValidationError({
            "signal": f"Choose the client signal: both ends have {_labels(shared) or 'none in common'}."
        })
    return found


def transceiver_on(interface, digital=None):
    """The transceiver an installed interface is, or None."""
    return (digital or Digital()).transceiver(interface)


def check_client(interface, signal, digital=None):
    """An end of a digital service has a signal, and it is the service's (when given). Raises ValidationError."""
    signals = (digital or Digital()).signals(interface)
    if not signals:
        raise ValidationError(
            f"{interface.device} {interface} has no transceiver, and its type in NetBox ({interface.get_type_display()}) "
            "names no signal: give it the type of its optic, 400GBASE-SR4 for example, or describe a transceiver."
        )
    if signal and signal not in signals:
        raise ValidationError(
            f"{interface.device} {interface} runs at {_labels(sorted(signals))}, not {_labels([signal])}: it cannot be "
            "this client."
        )


def place_of(interface, digital=None):
    """Where an installed interface's signal goes into the digital layer, or None."""
    return (digital or Digital()).where(interface)


# Digital cross-connects


def _signals(digital, interface):
    """What an interface may run at: its transport signal's mode, or any of its signals."""
    if (signal := digital.line_signal(interface)) is not None:
        return [signal]
    return sorted(digital.signals(interface))


def _labels(signals):
    from .choices import SignalChoices
    from .models import _label

    return ", ".join(_label(SignalChoices, s) for s in signals)


def check_cross_connect(xc):
    """The G.709 rules of a digital cross-connect, on one ODU switch. Raises ValidationError."""
    digital = Digital()
    places = {}
    for end, interface in (("a_interface", xc.a_interface), ("z_interface", xc.z_interface)):
        place = digital.where(interface)
        if place is None:
            raise ValidationError({end: f"{interface.device} {interface} is not a port of an ODU block."})
        if place.block.is_mux:
            raise ValidationError({
                end: f"{interface} is a port of the ODU mux {place.block}: a mux's slots are fixed, it has no "
                "cross-connects."
            })
        places[end] = place
    a, z = places["a_interface"], places["z_interface"]
    if (a.unit, a.block.pk) != (z.unit, z.block.pk):
        raise ValidationError({"z_interface": "Both interfaces must be ports of the same ODU switch, on the same unit."})

    ends = []
    for side, interface, slots in (("a", xc.a_interface, xc.a_tributary_slots), ("z", xc.z_interface,
                                                                                xc.z_tributary_slots)):
        ends.append((f"{side}_tributary_slots", interface, tuple(slots or ()), _signals(digital, interface)))
    (fa, ia, sa, ga), (fz, iz, sz, gz) = ends

    def lines(signals):
        return [s for s in signals if g709.line_slots(s) is not None]

    def on_line(field, interface, slots, signals):
        """Slots of a line: within its capacity, in its steps (fours on an ODUCn)."""
        counts = [g709.line_slots(s) for s in lines(signals)]
        if not counts:
            raise ValidationError({field: f"{interface} runs at {_labels(signals) or 'no mode'}: no tributary slots."})
        if max(slots) > max(counts):
            raise ValidationError({field: f"{interface} has {max(counts)} tributary slots: {max(slots)} is beyond."})
        if not any(g709.in_steps(slots, s) for s in lines(signals)):
            raise ValidationError({
                field: f"{interface} runs at {_labels(lines(signals))}: its tributary slots go in fours, G.709's 5G "
                "slots (1-4, 5-8…)."
            })

    def part_of_client(field, interface, slots, signals):
        """A part of a client: within its own slots."""
        size = max((g709.client_slots(s) or 0 for s in signals), default=0)
        if max(slots) > size:
            raise ValidationError({field: f"{interface} has {size} slots of its own: {max(slots)} is beyond."})

    if not sa and not sz:
        if not any(g709.carried(x, y) == WHOLE for x in ga for y in gz):
            raise ValidationError({
                fz: "Whole to whole needs both sides in the same ODU: give the line's tributary slots on its side."
            })
    elif sa and sz:
        if len(sa) != len(sz):
            raise ValidationError({fz: "Give as many tributary slots on each side."})
        line_a, line_z = bool(lines(ga)), bool(lines(gz))
        if not line_a and not line_z:
            raise ValidationError({fz: "A part of a client goes onto a line's tributary slots."})
        for field, interface, slots, signals, is_line in ((fa, ia, sa, ga, line_a), (fz, iz, sz, gz, line_z)):
            if is_line:
                on_line(field, interface, slots, signals)
            else:
                part_of_client(field, interface, slots, signals)
    else:
        (cf, ci, client), (lf, li, slots, line) = ((fa, ia, ga), (fz, iz, sz, gz)) if not sa else ((fz, iz, gz), (fa, ia, sa, ga))
        on_line(lf, li, slots, line)
        needed = {g709.carried(c, s) for c in client for s in line} - {None, WHOLE}
        if len(slots) not in needed:
            wanted = " or ".join(str(n) for n in sorted(needed)) or "none"
            raise ValidationError({
                lf: f"G.709: the client on {ci} takes {wanted} tributary slots of {li}'s ODU, not {len(slots)}."
            })
    check_cross_connect_slots(xc, ValidationError)


def check_cross_connect_slots(xc, error):
    """No slot of an interface is used twice; a whole side uses its interface alone."""
    others = DigitalCrossConnect.objects.exclude(pk=xc.pk)
    for end, interface, slots in (
        ("a_tributary_slots", xc.a_interface_id, xc.a_tributary_slots),
        ("z_tributary_slots", xc.z_interface_id, xc.z_tributary_slots),
    ):
        taken = set()
        whole = False
        for other in others.filter(Q(a_interface_id=interface) | Q(z_interface_id=interface)):
            theirs = other.a_tributary_slots if other.a_interface_id == interface else other.z_tributary_slots
            whole |= not theirs
            taken |= set(theirs)
        if whole or (not slots and taken) or set(slots or ()) & taken:
            message = "These tributary slots are already cross-connected on this interface. Delete that first."
            if error is ValidationError:
                raise ValidationError({end: message})
            raise error(message)


def lock_switch_of(xc):
    """A transaction lock on the unit of the cross-connect's switch (on its interfaces when it has none)."""
    key = f"interface:{min(xc.a_interface_id or 0, xc.z_interface_id or 0)}"
    if xc.a_interface_id:
        place = place_of(xc.a_interface)
        if place is not None:
            key = str(place.unit)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"netbox_dwdm.dxc:{key}"])

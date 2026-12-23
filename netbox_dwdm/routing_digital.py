"""
Routing digital services (docs/design/path-computation.md §8, on docs/design/digital-layer.md), on
top of the spectrum engine.

A digital service runs between two client interfaces over a transport signal. Routing one:

1. Each client's line: where its signal goes in (`digital.py`). A mux client has its line, and its
   slots there are fixed by the line's mode. A switch port reaches every line port of its switch,
   through a new digital cross-connect; one that already has a cross-connect goes where it says. A
   coherent pluggable in a router is its own line, and carries one client, whole.
2. Between a line at each end: an existing transport signal between them, or a new one, on a mode
   both transceivers have that carries the client, inside a new spectrum service between the first
   optical ports after the two lines, routed by the spectrum engine with the mode's width, on the
   lowest band that fits (first fit).
3. The line slots (1.25G each), the same at both ends: a mux client's fixed ones, or the lowest
   free ones on both lines, in fours on an ODUCn, as many as G.709 says the client takes in the
   line's mode (a client in the line's own ODU takes the whole line). A client is routed whole, over
   one transport signal: reverse multiplexing is configured with two cross-connects.
4. Every candidate is written in a savepoint and kept only if its digital service and its transport
   signal are complete there: the database, the walk and the trace are the last word.
"""

from dataclasses import asdict, dataclass, field

from dcim.models import Interface
from django.db import transaction
from django.db.models import Q

from . import g709, routing
from .digital import WHOLE, Digital
from .models import (
    FLEX_GRID_ANCHOR,
    FLEX_GRID_CENTRE_STEP,
    DigitalCrossConnect,
    OpticalDigitalService,
    OpticalTransportSignal,
    TransceiverMode,
)
from .services import state_of
from .spectrum_assignment import routes_any_band, with_band
from .trace import Tracer


@dataclass(frozen=True)
class NewDigitalCrossConnect:
    """A digital cross-connect to write: a client's whole signal onto a line's tributary slots."""

    a_interface_id: int
    a_slots: tuple  # empty: the whole signal
    z_interface_id: int
    z_slots: tuple


@dataclass
class Plan:
    """How a digital service would be carried: everything to write, and what it costs."""

    line_a: int                       # interface pks
    line_z: int
    transport_signal: int | None      # an existing one, or
    mode: int | None = None           # a new one: its mode, its carrier's centre,
    central_frequency: int | None = None
    spectrum: dict | None = None      # and its spectrum service: its ports and positions, band, crossings
    digital: list = field(default_factory=list)
    cost: float = 0.0
    hops: int = 0
    sites: list = field(default_factory=list)

    def as_dict(self):
        return {**asdict(self), "digital": [asdict(x) for x in self.digital]}

    @classmethod
    def from_dict(cls, data):
        data = dict(data)
        data["digital"] = [NewDigitalCrossConnect(**{**x, "a_slots": tuple(x["a_slots"]), "z_slots": tuple(x["z_slots"])})
                           for x in data.get("digital", ())]
        if data.get("spectrum"):
            data["spectrum"] = {**data["spectrum"], "band": tuple(data["spectrum"]["band"]),
                                "crossings": [tuple(c) for c in data["spectrum"]["crossings"]]}
        return cls(**data)


@dataclass(frozen=True)
class End:
    """How a client reaches a line: fixed (a mux client, `index`), already cross-connected (`slots`), or new."""

    client: Interface
    line: Interface
    mux: object = None  # the OduBlock, for a mux client
    index: int = 0
    slots: tuple | str | None = None  # an existing cross-connect's line slots; WHOLE when the client is its own line
    new: bool = False  # a new cross-connect on a switch

    def fixed_slots(self, line_signal):
        """The line slots this end imposes at `line_signal`: a tuple, WHOLE, None (free to choose), or False (no room)."""
        if self.mux is not None:
            slots = Digital.mux_slots(self.mux, self.index, line_signal)
            return False if slots is None else slots
        return self.slots


def ends_of(client, digital):
    """The ways a client interface reaches a line, as `End`s."""
    if digital.client_and_line(client):
        return [End(client, client, slots=WHOLE)]
    place = digital.where(client)
    if place is None:
        return []
    unit, block = place.unit, place.block
    if block.is_mux:
        if place.role != "client":
            return []
        line, _why = digital.one(unit, block, block.line)
        return [End(client, line, mux=block, index=place.index)] if line is not None else []
    existing = list(DigitalCrossConnect.objects.filter(Q(a_interface=client) | Q(z_interface=client)))
    if existing:
        found = []
        for xc in existing:
            far, slots = (xc.z_interface, xc.z_tributary_slots) if xc.a_interface_id == client.pk else (
                xc.a_interface, xc.a_tributary_slots)
            if digital.is_line(far):
                found.append(End(client, far, slots=tuple(slots) or WHOLE))
        return found
    found = []
    for port in block.ports():
        for interface in digital.reached(unit, block, port):
            if interface.pk != client.pk and digital.is_line(interface):
                found.append(End(client, interface, new=True))
    return found


def _used_slots(digital, line):
    """The tributary slots of a line already taken: by cross-connects, or by the mux clients that carry a service."""
    used = set()
    for xc in DigitalCrossConnect.objects.filter(Q(a_interface=line) | Q(z_interface=line)):
        slots = xc.a_tributary_slots if xc.a_interface_id == line.pk else xc.z_tributary_slots
        if not slots:
            return WHOLE
        used |= set(slots)
    place = digital.where(line)
    signal = digital.line_signal(line)
    if place is not None and place.block.is_mux and signal is not None:
        busy = {s.a_interface_id for s in OpticalDigitalService.objects.all()} | {
            s.z_interface_id for s in OpticalDigitalService.objects.all()}
        for i, port in enumerate(place.block.ports()):
            for client in digital.reached(place.unit, place.block, port):
                if client.pk in busy:
                    slots = Digital.mux_slots(place.block, i + 1, signal)
                    if slots == WHOLE:
                        return WHOLE
                    used |= set(slots or ())
    return used


def _lowest_free(used, count, line_signal):
    """The lowest `count` free slots of the line, in its steps (fours on an ODUCn); None when it has no room."""
    size, capacity = g709.step(line_signal), g709.line_slots(line_signal)
    free = []
    for first in range(1, capacity + 1, size):
        group = range(first, first + size)
        if not used.intersection(group):
            free.extend(group)
        if len(free) >= count:
            return tuple(free[:count])
    return None


def _line_slots(digital, signal, line_signal, end_a, end_z):
    """The line slots the client takes at both ends at `line_signal`, or None when it has no room."""
    how = g709.carried(signal, line_signal)
    if how is None:
        return None
    fixed = [s for s in (end_a.fixed_slots(line_signal), end_z.fixed_slots(line_signal)) if s is not None]
    if False in fixed or (len(fixed) == 2 and fixed[0] != fixed[1]) or (WHOLE in fixed and how != WHOLE):
        return None
    used_a, used_z = _used_slots(digital, end_a.line), _used_slots(digital, end_z.line)
    if fixed:
        slots = fixed[0]
        for end, used in ((end_a, used_a), (end_z, used_z)):
            if end.new and (used == WHOLE or (slots == WHOLE and used) or (slots != WHOLE and set(slots) & used)):
                return None
        return slots
    if used_a == WHOLE or used_z == WHOLE:
        return None
    if how == WHOLE:
        return None if used_a or used_z else WHOLE
    return _lowest_free(used_a | used_z, how, line_signal)


def _new_cross_connects(end_a, end_z, slots):
    line = () if slots == WHOLE else tuple(slots)
    return [NewDigitalCrossConnect(end.client.pk, (), end.line.pk, line) for end in (end_a, end_z) if end.new]


def _fit(net, request, route, width):
    """The lowest band of `width` on the route, centred on the 6.25 GHz grid, checked; or (None, None)."""
    for lo, hi in route.free:
        n = -(-(lo + width // 2 - FLEX_GRID_ANCHOR) // FLEX_GRID_CENTRE_STEP)
        while True:
            centre = FLEX_GRID_ANCHOR + n * FLEX_GRID_CENTRE_STEP
            band = (centre - width // 2, centre + width // 2)
            if band[1] > hi:
                break
            checked = with_band(net, request, route.crossings, band)
            if checked is not None:
                return band, checked
            n += 1
    return None, None


def _line_modes(digital, interface):
    transceiver = digital.transceiver(interface)
    return [m for m in transceiver.modes.all() if m.carrier_width] if transceiver else []


def candidates(a_client, z_client, signal, k=None, **constraints):
    """Up to k plans for a digital service, best first, each checked in a savepoint (§8)."""
    k = k or routing.k_default()
    digital, tracer = Digital(), Tracer()
    plans = []
    # A client interface carries one signal: one already in a digital service is taken.
    if OpticalDigitalService.objects.filter(Q(a_interface__in=(a_client, z_client)) | Q(z_interface__in=(a_client, z_client))).exists():
        return []
    for end_a in ends_of(a_client, digital):
        for end_z in ends_of(z_client, digital):
            line_a, line_z = end_a.line, end_z.line
            if line_a.pk == line_z.pk:
                continue
            # An existing transport signal between them.
            for ts in OpticalTransportSignal.objects.filter(
                a_interface__in=(line_a, line_z), z_interface__in=(line_a, line_z)
            ).select_related("mode"):
                slots = _line_slots(digital, signal, ts.mode.signal, end_a, end_z)
                if slots is not None:
                    plans.append(Plan(line_a.pk, line_z.pk, ts.pk, digital=_new_cross_connects(end_a, end_z, slots)))
            # A new one, on a mode both transceivers have: a line transceiver sends one carrier.
            if digital.transport_signals(line_a) or digital.transport_signals(line_z):
                continue
            enters_a, enters_z = tracer.first_port(line_a), tracer.first_port(line_z)
            if enters_a is None or enters_z is None:
                continue
            (port_a, position_a), (port_z, position_z) = enters_a, enters_z
            ends = {"a_port": port_a.pk, "a_position": position_a, "z_port": port_z.pk, "z_position": position_z}
            modes_z = {(m.signal, m.carrier_width) for m in _line_modes(digital, line_z)}
            for mode in _line_modes(digital, line_a):
                if (mode.signal, mode.carrier_width) not in modes_z:
                    continue
                slots = _line_slots(digital, signal, mode.signal, end_a, end_z)
                if slots is None:
                    continue
                net = routing.Network()
                request = routing.Request(**ends, width=mode.carrier_width, k=k, **constraints)
                for route in routes_any_band(request, net):
                    band, checked = _fit(net, request, route, mode.carrier_width)
                    if band is None:
                        continue
                    plans.append(Plan(
                        line_a.pk, line_z.pk, None, mode=mode.pk, central_frequency=(band[0] + band[1]) // 2,
                        spectrum={**ends, "band": band, "crossings": list(checked.crossings)},
                        digital=_new_cross_connects(end_a, end_z, slots), cost=checked.cost, hops=checked.hops,
                        sites=checked.sites,
                    ))
    plans.sort(key=lambda p: (p.transport_signal is None, p.cost, len(p.digital)))
    kept = []
    for plan in plans:
        if _complete_in_savepoint(plan, signal, a_client, z_client):
            kept.append(plan)
        if len(kept) >= k:
            break
    return kept


class _Rollback(Exception):
    pass


def _complete_in_savepoint(plan, signal, a_client, z_client):
    try:
        with transaction.atomic():
            service = write(plan, "routing-probe", signal, a_client, z_client)
            ok = state_of(service).complete and all(state_of(ts).complete for ts in service.transport_signals.all())
            raise _Rollback(ok)
    except _Rollback as rollback:
        return rollback.args[0]
    except Exception:  # noqa: BLE001 — a plan the database refuses is not offered
        return False


def write(plan, name, signal, a_client, z_client, description=""):
    """The digital service and everything its plan needs, in one transaction. Raises RouteGone, ValidationError, DatabaseError."""
    with transaction.atomic():
        if plan.transport_signal is not None:
            ts = OpticalTransportSignal.objects.get(pk=plan.transport_signal)
        else:
            mode = TransceiverMode.objects.get(pk=plan.mode)
            s = plan.spectrum
            request = routing.Request(a_port=s["a_port"], a_position=s["a_position"], z_port=s["z_port"],
                                      z_position=s["z_position"], band=tuple(s["band"]))
            spectrum = routing.create_with(request, [tuple(c) for c in s["crossings"]], name=f"{name}-OSS")
            ts = OpticalTransportSignal(
                name=f"{name}-OTS", central_frequency=plan.central_frequency, mode=mode, spectrum_service=spectrum,
                a_interface_id=plan.line_a, z_interface_id=plan.line_z,
            )
            ts.full_clean()
            ts.save()
        for x in plan.digital:
            xc = DigitalCrossConnect(
                a_interface=Interface.objects.get(pk=x.a_interface_id), a_tributary_slots=list(x.a_slots),
                z_interface=Interface.objects.get(pk=x.z_interface_id), z_tributary_slots=list(x.z_slots),
            )
            xc.full_clean()
            xc.save()
        service = OpticalDigitalService(name=name, signal=signal, a_interface=a_client, z_interface=z_client,
                                        description=description)
        service.full_clean()
        service.save()
    return service


def describe(plan):
    """A plan as people and the REST API read it."""
    from dcim.models import Site

    from .models import slot_runs

    interfaces = Interface.objects.in_bulk(
        [plan.line_a, plan.line_z, *(i for x in plan.digital for i in (x.a_interface_id, x.z_interface_id))]
    )

    def named(pk):
        return f"{interfaces[pk].device} {interfaces[pk]}"

    out = {
        "line_a": {"id": plan.line_a, "name": named(plan.line_a)},
        "line_z": {"id": plan.line_z, "name": named(plan.line_z)},
        "hops": plan.hops, "cost": round(plan.cost, 6),
        "sites": [{"id": s.pk, "name": str(s)} for s in sorted(Site.objects.filter(pk__in=plan.sites),
                                                                key=lambda s: plan.sites.index(s.pk))],
        "digital_cross_connects": [
            {"a_interface": named(x.a_interface_id), "a_slots": slot_runs(x.a_slots) or "whole",
             "z_interface": named(x.z_interface_id), "z_slots": slot_runs(x.z_slots) or "whole"}
            for x in plan.digital
        ],
        "plan": plan.as_dict(),
    }
    if plan.transport_signal is not None:
        out["transport_signal"] = {"id": plan.transport_signal,
                                   "name": str(OpticalTransportSignal.objects.get(pk=plan.transport_signal))}
    else:
        mode = TransceiverMode.objects.get(pk=plan.mode)
        out["new_transport_signal"] = {"mode": str(mode), "central_frequency": plan.central_frequency,
                                       "band": list(plan.spectrum["band"])}
    return out

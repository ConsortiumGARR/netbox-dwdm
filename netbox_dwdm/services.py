"""
The state of each service, worked out from the trace on every read: nothing about it is stored.

A service is stored by its ends and parameters (see the models). Whether the network carries it
is a question for the trace (light) and the digital walk (`digital.py`): from one end, does it reach
the other? Where it does not, they say where it stopped.
"""

from dataclasses import dataclass, field

from dcim.models import Interface

from .choices import DirectionChoices
from .digital import WHOLE, Digital
from .trace import DOWN, Tracer, TraceResult, Unit, _Walk

COMPLETE = "complete"
BROKEN = "broken"


@dataclass
class ServiceState:
    state: str
    trace: TraceResult
    issues: list = field(default_factory=list)  # sentences for people
    devices: list = field(default_factory=list)  # the devices the trace went through
    platforms: list = field(default_factory=list)  # the platforms they are on (a spectrum service)
    # Its way, for the service viewer: the trace without the light that spills off it (a spectrum
    # service's light by the chains that arrive; all of it, the way it does not arrive).
    way: TraceResult = None

    @property
    def complete(self):
        return self.state == COMPLETE


def _devices(tracer, result):
    """The devices a trace went through, by name."""
    devices = {}
    for unit, _ in result.pins:
        obj = tracer.unit(unit)
        device = obj if unit.kind == "device" else (obj.device if obj else None)
        if device is not None:
            devices[device.pk] = device
    return sorted(devices.values(), key=lambda d: d.name or "")


def light_from(tracer, port, position, span, until=()):
    """
    Where the light entering a front port position goes: from its pins that take light in (or a
    single fibre's), downstream. A port without pins of ours: its cabling, to its ends.
    """
    result = TraceResult()
    walk = _Walk(tracer, result, until=set(until), ways=(DOWN,))
    unit = Unit.of(port)
    hardware = tracer.hardware(unit)
    entering = [
        pin for pin in (walk.pins_on(unit, hardware, port, position) if hardware else [])
        if pin.direction in (DirectionChoices.DIRECTION_IN, DirectionChoices.DIRECTION_BIDI)
    ]
    for pin in entering:
        walk.optical(unit, pin.pk, span, DOWN, "surface")
    if not entering:
        walk.physical_start(("dcim.frontport", port.pk, position))
    walk.run()
    return result


def _claims_result(claims):
    """What a service's claims light up on the diagram: their pins, ports, cables, mappings, links, cross-connects."""
    result = TraceResult()
    for claim in claims:
        row = claim.pin
        unit = Unit("module", row.module_id) if row.module_id else Unit("device", row.device_id)
        if row.pin_id:
            result.pins.add((unit, row.pin_id))
            if row.pin.optical_block_id:
                result.blocks.add((unit, row.pin.optical_block_id))
        for kind, column in (("dcim.frontport", "front_port_id"), ("dcim.rearport", "rear_port_id"),
                             ("dcim.interface", "interface_id")):
            if getattr(row, column):
                result.lanes.add((kind, getattr(row, column), row.position))
        if claim.via_cable_id:
            result.cables.add(claim.via_cable_id)
        if claim.via_port_mapping_id:
            result.mappings.add(claim.via_port_mapping_id)
        if claim.via_link_id:
            result.links.add((unit, claim.via_link_id))
        if claim.via_cross_connect_id:
            result.cross_connects.add(("optical", claim.via_cross_connect_id))
    return result


def arriving_chain(claims, from_a, end, end_position, band):
    """
    The claims by which one way of a service arrives whole at its far end (`end`, the far end's
    front port), from its root down; None when it does not arrive.
    """
    by_pk = {c.pk: c for c in claims}
    for c in claims:
        if (
            c.from_a == from_a and c.pin.front_port_id == end.pk and c.pin.position == end_position
            and (c.pin.direction == "out" or (c.pin.direction == "bidi" and c.heading == "out"))
            and c.frequency_start <= band[0] and band[1] <= c.frequency_end
        ):
            chain = []
            while c is not None:
                chain.append(c)
                c = by_pk.get(c.parent_id)
            return chain[::-1]
    return None


def spectrum_service_state(service, user=None):
    """
    From its claims (docs/design/path-computation.md, decision 12): complete when its A→Z band
    arrives whole at the Z end and its Z→A band at the A end, the cross-connects on the chains by
    which they arrive are its own, and its own are all on them. Light that spills elsewhere (a
    splitter, an MCS drop) is claims, nothing more. Where it is broken, the trace says why the light
    stops.
    """
    from .models import SpectrumClaim

    tracer = Tracer(user)
    claims = list(
        SpectrumClaim.objects.filter(spectrum_service=service).select_related("pin__pin")
    )
    result = _claims_result(claims)
    issues = []
    on_chains, arrived_both = set(), True
    on_way = []  # the claims of its way
    for from_a, start, start_position, end, end_position, band, label in (
        (True, service.a_front_port, service.a_position, service.z_front_port, service.z_position,
         service.band_a_to_z, "A→Z"),
        (False, service.z_front_port, service.z_position, service.a_front_port, service.a_position,
         service.band_z_to_a, "Z→A"),
    ):
        chain = arriving_chain(claims, from_a, end, end_position, band)
        if chain is not None:
            on_chains |= {c.via_cross_connect_id for c in chain if c.via_cross_connect_id}
            on_way += chain
            continue
        on_way += [c for c in claims if c.from_a == from_a]
        arrived_both = False
        issues.append(f"{label}: the light does not reach {end.device} {end} whole.")
        why = light_from(tracer, start, start_position, band, until={("dcim.frontport", end.pk, end_position)})
        reasons = {
            "switch": "it stops at a switch with no matching cross-connect",
            "empty bay": "it stops at an empty bay",
            "not installed": "a component the type describes is missing on a unit",
        }
        for stop in why.stops:
            issues.append(f"{label}: {reasons.get(stop['reason'], stop['reason'])} ({stop.get('unit', '')}).")
            result.stop(stop["reason"], **{k: v for k, v in stop.items() if k != "reason"})

    own = {xc.pk: xc for xc in service.cross_connects.all()}
    if arrived_both:
        for pk in sorted(set(own) - on_chains):
            issues.append(f"Its cross-connect {own[pk]} is not on its light's way.")
    if strays := on_chains - set(own):
        from .models import OpticalCrossConnect

        for xc in OpticalCrossConnect.objects.filter(pk__in=strays).prefetch_related("spectrum_services"):
            owners = ", ".join(str(s) for s in xc.spectrum_services.all())
            issues.append(f"Its light arrives through {xc}, which belongs to {owners}.")

    state = ServiceState(BROKEN if issues else COMPLETE, result, issues, _devices(tracer, result),
                         way=_claims_result(on_way))
    state.platforms = sorted({d.platform for d in state.devices if d.platform_id}, key=str)
    return state


def transport_signal_state(signal, user=None):
    """
    Its spectrum service is complete, and each end's transceiver meets the service's end on its side:
    its light, on the carrier, from its interface (its cable, or the type's optics on it) reaches the
    service's end port.
    """
    tracer = Tracer(user)
    digital = Digital(tracer)
    service = signal.spectrum_service
    service_state = spectrum_service_state(service, user)
    result = TraceResult().merge(service_state.trace)
    way = TraceResult().merge(service_state.way)
    issues = [f"{service}: {issue}" for issue in service_state.issues]
    for label, interface, port, position, carrier in (
        ("A", signal.a_interface, service.a_front_port, service.a_position, signal.carrier),
        ("Z", signal.z_interface, service.z_front_port, service.z_position, signal.carrier_z_to_a),
    ):
        if digital.transceiver(interface) is None:
            issues.append(f"{label}: {interface.device} {interface} has no transceiver.")
            continue
        line = tracer.from_transceiver(interface, span=carrier)
        result.merge(line)
        # Its way: from the transceiver to the service's end, not where the light spills past it.
        way.merge(tracer.from_transceiver(interface, span=carrier, downstream_only=True,
                                          until={("dcim.frontport", port.pk, position)}))
        if ("dcim.frontport", port.pk, position) not in line.lanes:
            issues.append(f"{label}: the light of {interface.device} {interface} does not reach {port.device} {port}.")
    return ServiceState(BROKEN if issues else COMPLETE, result, issues, _devices(tracer, result), way=way)


DIGITAL_REASONS = {
    "no block": "it is neither a line nor a port of an ODU mux or switch",
    "empty bay": "a port's bay has nothing installed in it",
    "no signal": "a port has no transceiver, and its type in NetBox names no signal (400GBASE-SR4 does, for example)",
    "several transceivers": "a mux port's bay holds more than one transceiver",
    "no transport signal": "a line has no transport signal",
    "does not fit": "a mux client has no room in its line's mode",
    "switch": "an ODU switch has no cross-connect for it",
}


def digital_service_state(service, user=None):
    """
    The digital walk from the A client (`digital.py`), part by part when it is split over lines:
    into its mux or switch, across lines along their transport signals, out to the clients it
    reaches. Complete when every part reaches Z on the same part, the parts make the whole client,
    and the transport signals it crosses are complete. An end that is its own line (a coherent
    pluggable in a router) takes the whole line: its transport signal's mode carries just this client.
    """
    from . import g709
    from .digital import DigitalResult, walk_service
    from .models import slot_runs

    tracer = Tracer(user)
    digital = Digital(tracer)
    walks = walk_service(service, digital)
    walk = DigitalResult()
    for _part, part_walk in walks:
        walk.merge(part_walk)
    result = walk.into(TraceResult())
    way = walk.into(TraceResult())
    issues = []
    z = f"{service.z_interface.device} {service.z_interface}"
    for part, part_walk in walks:
        if (service.z_interface_id, part) in part_walk.arrivals:
            continue
        if part == WHOLE:
            issues.append(f"The signal does not reach {z}.")
        else:
            issues.append(f"Slots {slot_runs(part)} of the signal do not reach {z}.")
        if service.z_interface_id in part_walk.clients:
            issues.append(f"Where: it reaches {z} on other slots.")
        for stop in part_walk.stops:
            issues.append(f"Where: {DIGITAL_REASONS.get(stop['reason'], stop['reason'])}.")
    if walks[0][0] != WHOLE and (size := g709.client_slots(service.signal)):
        carried = set().union(*(part for part, _walk in walks))
        if carried != set(range(1, size + 1)):
            issues.append(f"Only slots {slot_runs(carried)} of the client's {size} are cross-connected.")
    from .models import OpticalTransportSignal

    for signal in OpticalTransportSignal.objects.filter(pk__in=walk.transport_signals).order_by("name"):
        if g709.carried(service.signal, signal.mode.signal) != WHOLE:
            for end in (signal.a_interface, signal.z_interface):
                if end.pk in (service.a_interface_id, service.z_interface_id) and digital.client_and_line(end):
                    issues.append(
                        f"{end.device} {end} has no ODU mux or switch: its line carries one client whole, and {signal} "
                        f"runs at {signal.mode.get_signal_display()}, not {service.get_signal_display() or 'its signal'}."
                    )
                    break
        signal_state = transport_signal_state(signal, user)
        result.merge(signal_state.trace)
        way.merge(signal_state.way)
        issues.extend(f"{signal}: {issue}" for issue in signal_state.issues)
    devices = {i.device for i in Interface.objects.filter(pk__in=walk.interfaces).select_related("device")}
    devices |= set(_devices(tracer, result))
    return ServiceState(
        BROKEN if issues else COMPLETE, result, issues, sorted(devices, key=lambda d: d.name or ""), way=way
    )


STATE_OF = {
    "opticalspectrumservice": spectrum_service_state,
    "opticaltransportsignal": transport_signal_state,
    "opticaldigitalservice": digital_service_state,
}


def state_of(obj, user=None):
    return STATE_OF[obj._meta.model_name](obj, user)

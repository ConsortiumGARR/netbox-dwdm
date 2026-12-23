from urllib.parse import urlencode

from dcim.models import FrontPortTemplate, InterfaceTemplate, ModuleBayTemplate, RearPortTemplate
from django.urls import reverse
from netbox.ui import attrs, panels

from . import models
from .units import mhz_to_thz
from . import g709
from .choices import DirectionChoices, SignalChoices, signal_of_type

IN = DirectionChoices.DIRECTION_IN
OUT = DirectionChoices.DIRECTION_OUT
BIDI = DirectionChoices.DIRECTION_BIDI


class THzAttr(attrs.NumericAttr):
    """A frequency stored in MHz, shown in THz."""

    def get_value(self, obj):
        return mhz_to_thz(super().get_value(obj))


class SlotsAttr(attrs.TextAttr):
    """Tributary slots as runs with their rate (`1-80 (100G)`), or the whole signal when there are none."""

    def get_value(self, obj):
        return models.slots_label(super().get_value(obj))


class OpticalBlockPanel(panels.ObjectAttributesPanel):
    hardware_type = attrs.RelatedObjectAttr("hardware_type", label="Hardware type", linkify=True)
    name = attrs.TextAttr("name")
    block_type = attrs.ChoiceAttr("block_type", label="Type")
    grid = attrs.ChoiceAttr("grid")
    description = attrs.TextAttr("description")


class DeviceOrModuleTypeOpticalPinPanel(panels.ObjectAttributesPanel):
    hardware_type = attrs.RelatedObjectAttr("hardware_type", label="Hardware type", linkify=True)
    optical_block = attrs.RelatedObjectAttr("optical_block", label="Block", linkify=True)
    name = attrs.TextAttr("name")
    direction = attrs.ChoiceAttr("direction")
    description = attrs.TextAttr("description")


class DeviceOrModuleTypeOpticalPinSignalPanel(panels.ObjectAttributesPanel):
    title = "Signal"
    passband_start = THzAttr("passband_start", label="Passband start (THz)")
    passband_end = THzAttr("passband_end", label="Passband end (THz)")
    insertion_loss_db = attrs.NumericAttr("insertion_loss_db", label="Insertion loss (dB)")


class DeviceOrModuleTypeOpticalPinSurfacePanel(panels.ObjectAttributesPanel):
    title = "Where it surfaces"
    front_port_template = attrs.RelatedObjectAttr("front_port_template", label="Front port", linkify=True)
    rear_port_template = attrs.RelatedObjectAttr("rear_port_template", label="Rear port", linkify=True)
    port_position = attrs.NumericAttr("port_position", label="Position")
    module_bay_template = attrs.RelatedObjectAttr("module_bay_template", label="Module bay", linkify=True)
    connector = attrs.TextAttr("connector", label="Bay connector")
    interface_template = attrs.RelatedObjectAttr("interface_template", label="Interface", linkify=True)


class DeviceOrModuleOpticalPinPanel(panels.ObjectAttributesPanel):
    unit = attrs.RelatedObjectAttr("unit", label="Device or module", linkify=True)
    pin = attrs.RelatedObjectAttr("pin", label="Pin of the type", linkify=True)
    direction = attrs.ChoiceAttr("direction")
    front_port = attrs.RelatedObjectAttr("front_port", label="Front port", linkify=True)
    rear_port = attrs.RelatedObjectAttr("rear_port", label="Rear port", linkify=True)
    interface = attrs.RelatedObjectAttr("interface", label="Interface", linkify=True)
    position = attrs.NumericAttr("position", label="Position")
    module_bay = attrs.RelatedObjectAttr("module_bay", label="Faces module bay", linkify=True)


class SpectrumPanel(panels.Panel):
    """An installed pin's spectrum: the light on it, and what is still free."""

    template_name = "netbox_dwdm/panels/spectrum.html"
    title = "Spectrum"

    def get_context(self, context):
        from .spectrum import free, occupied

        ctx = super().get_context(context)
        row = ctx["object"]
        ctx["occupied"] = occupied(row)
        ctx["free"] = free(row.pk)
        return ctx


class InternalOpticalLinkPanel(panels.ObjectAttributesPanel):
    hardware_type = attrs.RelatedObjectAttr("hardware_type", label="Hardware type", linkify=True)
    source_pin = attrs.RelatedObjectAttr("source_pin", label="Source pin", linkify=True)
    target_pin = attrs.RelatedObjectAttr("target_pin", label="Target pin", linkify=True)
    description = attrs.TextAttr("description")


class TransceiverPanel(panels.ObjectAttributesPanel):
    hardware_type = attrs.RelatedObjectAttr("hardware_type", label="Hardware type", linkify=True)
    interface_template = attrs.TextAttr("interface_template", label="Interface")
    grid = attrs.ChoiceAttr("grid")
    tuning_range_start = THzAttr("tuning_range_start", label="Tuning range start (THz)")
    tuning_range_end = THzAttr("tuning_range_end", label="Tuning range end (THz)")
    description = attrs.TextAttr("description")


class TransceiverModePanel(panels.ObjectAttributesPanel):
    transceiver = attrs.RelatedObjectAttr("transceiver", label="Transceiver", linkify=True)
    name = attrs.TextAttr("name")
    signal = attrs.ChoiceAttr("signal")
    signal_summary = attrs.TextAttr("signal_summary", label="G.709")
    carrier_width = attrs.NumericAttr("carrier_width", label="Carrier width (MHz)")
    description = attrs.TextAttr("description")


class OduBlockPanel(panels.ObjectAttributesPanel):
    hardware_type = attrs.RelatedObjectAttr("hardware_type", label="Hardware type", linkify=True)
    name = attrs.TextAttr("name")
    kind = attrs.ChoiceAttr("kind")
    line = attrs.TextAttr("line", label="Line")
    client_signal = attrs.ChoiceAttr("client_signal", label="Client signal")
    description = attrs.TextAttr("description")


def _line_signals(block):
    """The signals a mux's line may run at: its transceiver's line modes, or every line mode described."""
    modes = models.TransceiverMode.objects.filter(carrier_width__isnull=False)
    if block.line_interface_template_id:
        modes = modes.filter(transceiver__interface_template=block.line_interface_template_id)
    signals = sorted({m.signal for m in modes if g709.line_slots(m.signal) is not None},
                     key=lambda s: (g709.line_slots(s), s))
    return signals


class OduPortsPanel(panels.Panel):
    """
    An ODU block's ports. For a mux, the tributary slots each client takes in its line at each line
    signal, as G.709 works them out (nothing about slots is stored): "—" where it has no room.
    """

    template_name = "netbox_dwdm/panels/odu_ports.html"
    title = "Ports"

    def get_context(self, context):
        from .digital import Digital
        from .models import slots_label

        ctx = super().get_context(context)
        block = ctx["object"]
        signals = _line_signals(block) if block.is_mux else []
        rows = []
        for i, port in enumerate(block.ports()):
            cells = []
            for signal in signals:
                slots = Digital.mux_slots(block, i + 1, signal)
                cells.append("whole line" if slots == g709.WHOLE else slots_label(slots) if slots else "—")
            rows.append({"index": i + 1, "port": port, "kind": type(port)._meta.verbose_name, "cells": cells})
        ctx.update({
            "rows": rows,
            "signals": [models.TransceiverMode(signal=s).get_signal_display() for s in signals],
            "line": block.line,
            "is_mux": block.is_mux,
        })
        return ctx


class OpticalDiagramPanel(panels.Panel):
    """
    The blocks, pins and internal links of the hardware type being viewed, drawn as a diagram,
    with its front ports, rear ports, interfaces and bay connectors as elements that show each
    position's Rx and Tx side by side.

    The drawing is worked out from the rows on every view. Where blocks and ports sit is the
    exception: people may move them and save the arrangement (an `OpticalLayout`), which everyone
    then sees; what was never placed is laid out automatically. Dragging from one pin to another
    creates an internal link through the REST API, checked by the same rules as everywhere else.
    """

    template_name = "netbox_dwdm/panels/optical_diagram.html"
    title = "Diagram"

    def __init__(self, hardware_type_field, **kwargs):
        self.hardware_type_field = hardware_type_field
        super().__init__(**kwargs)

    def get_context(self, context):
        ctx = super().get_context(context)
        request, hardware_type = ctx["request"], ctx["object"]
        user = request.user

        def add_url(model, **params):
            return _add_url(request, self.hardware_type_field, hardware_type, model, **params)

        layout_api = reverse("plugins-api:netbox_dwdm-api:opticallayout-list")
        diagram = type_diagram(user, self.hardware_type_field, hardware_type)
        for block in diagram["blocks"]:
            if isinstance(block["id"], int):  # an ODU block's ports are its pins
                block["add_pin_url"] = add_url("deviceormoduletypeopticalpin", optical_block=block["id"])
        layout = diagram["layout"]

        ctx["diagram"] = {
            **diagram,
            "add_pin_url": add_url("deviceormoduletypeopticalpin"),
            # Dragging a pin onto a free Rx or Tx moves the pin there.
            "pins_api": (
                reverse("plugins-api:netbox_dwdm-api:deviceormoduletypeopticalpin-list")
                if user.has_perm("netbox_dwdm.change_deviceormoduletypeopticalpin")
                else None
            ),
            "links_api": (
                reverse("plugins-api:netbox_dwdm-api:internalopticallink-list")
                if user.has_perm("netbox_dwdm.add_internalopticallink")
                else None
            ),
            # Whether this user may save or reset the saved arrangement.
            "layout_api": layout_api,
            "can_save_layout": user.has_perm(
                "netbox_dwdm.change_opticallayout" if layout else "netbox_dwdm.add_opticallayout"
            ),
            "can_reset_layout": bool(layout) and user.has_perm("netbox_dwdm.delete_opticallayout"),
        }
        ctx["add_block_url"] = add_url("opticalblock")
        ctx["add_pin_url"] = add_url("deviceormoduletypeopticalpin")
        return ctx


def type_diagram(user, hardware_type_field, hardware_type):
    """
    What the Optical Internals diagram of a hardware type draws: its blocks, pins and internal
    links, its ports, interfaces and bay connectors as elements, and the saved arrangement (None
    when there is none). Its ODU blocks are drawn as blocks too, with a pin (`fixed`, not a row) on
    each port, on the port's interface or module bay; a transceiver on its interface's pad. The site
    diagram draws every unit of the type the same way.
    """
    this_type = {hardware_type_field: hardware_type}
    blocks = models.OpticalBlock.objects.restrict(user, "view").filter(**this_type)
    pins = list(
        models.DeviceOrModuleTypeOpticalPin.objects.restrict(user, "view")
        .filter(**this_type)
        .select_related("front_port_template", "rear_port_template", "module_bay_template", "interface_template")
    )
    links = models.InternalOpticalLink.objects.restrict(user, "view").filter(
        **{f"source_pin__{hardware_type_field}": hardware_type}
    )
    layout = models.OpticalLayout.objects.restrict(user, "view").filter(**this_type).first()
    odu_blocks, odu_pins, bays = odu_drawing(user, hardware_type_field, hardware_type)
    return {
        "key": f"{hardware_type_field}:{hardware_type.pk}",
        "hardware_type": {"field": hardware_type_field, "id": hardware_type.pk},
        "blocks": [
            {
                "id": block.pk,
                "key": f"block:{block.pk}",
                "name": block.name,
                "type": block.get_block_type_display(),
                "kind": block.block_type,
                "url": block.get_absolute_url(),
            }
            for block in blocks
        ] + odu_blocks,
        "pins": [
            {
                "id": pin.pk,
                "name": pin.name,
                "block": pin.optical_block_id,
                "digital": False,
                "direction": pin.direction,
                "sends": pin.sends_into_links,
                "surface": _surface(pin),
                "element": _element_key(pin),
                "position": pin.port_position or 1,
                "url": pin.get_absolute_url(),
            }
            for pin in pins
        ] + odu_pins,
        "links": [
            {"id": link.pk, "source": link.source_pin_id, "target": link.target_pin_id, "url": link.get_absolute_url()}
            for link in links
        ],
        "elements": _elements(user, hardware_type_field, hardware_type, pins, bays),
        "layout": {"id": layout.pk, "positions": layout.positions} if layout else None,
    }


def odu_pin_id(block, port):
    """The drawn pin of an ODU block on one of its ports (an interface or a module bay template)."""
    kind = "bay" if isinstance(port, ModuleBayTemplate) else "if"
    return f"odu-{block.pk}-{kind}-{port.pk}"


def odu_ports(block):
    """A block's ports, the line first: [(port template, name of its pin)]."""
    ports = [(block.line, "line")] if block.line is not None else []
    return ports + [(port, port.name.replace("{module}/", "")) for port in block.ports()]


def odu_drawing(user, hardware_type_field, hardware_type):
    """The ODU blocks of a type, drawn as blocks: [blocks], [pins], {bay template id: bay template} they are on."""
    blocks, pins, bays = [], [], {}
    found = (
        models.OduBlock.objects.restrict(user, "view").filter(**{hardware_type_field: hardware_type})
        .select_related("line_interface_template", "line_module_bay_template")
        .prefetch_related("interface_templates", "module_bay_templates")
    )
    for block in found:
        key = f"odu-{block.pk}"
        url = block.get_absolute_url()
        blocks.append({
            "id": key, "key": f"block:{key}", "name": block.name, "type": block.get_kind_display(),
            "kind": f"odu-{block.kind}", "url": url,
        })
        for port, name in odu_ports(block):
            is_bay = isinstance(port, ModuleBayTemplate)
            if is_bay:
                bays[port.pk] = port
            pins.append({
                "id": odu_pin_id(block, port), "name": name, "block": key, "digital": True, "direction": "bidi",
                "sends": False, "surface": port.name, "fixed": True, "position": 1, "url": url,
                "element": f"connector:{port.pk}:" if is_bay else f"port:dcim.interface:{port.pk}",
            })
    return blocks, pins, bays


class PortsPanel(panels.Panel):
    """
    Every position of the hardware type's front ports and rear ports, and every interface, with
    the pin it holds in each direction, or its BiDi pin (a single fibre), and an interface's
    transceiver.

    Worked out from NetBox's templates and the pins on them: nothing is stored. A free slot links
    to a new pin with the port, position and direction filled in.
    """

    template_name = "netbox_dwdm/panels/ports.html"
    title = "Ports"

    def __init__(self, hardware_type_field, **kwargs):
        self.hardware_type_field = hardware_type_field
        super().__init__(**kwargs)

    def get_context(self, context):
        ctx = super().get_context(context)
        request, hardware_type = ctx["request"], ctx["object"]
        pins = models.DeviceOrModuleTypeOpticalPin.objects.restrict(request.user, "view").filter(
            **{self.hardware_type_field: hardware_type}
        ).select_related("optical_block")
        held = {}
        for pin in pins:
            if key := _element_key(pin):
                held[(key, pin.port_position or 1, pin.direction)] = pin
        transceivers = {
            t.interface_template_id: t
            for t in models.Transceiver.objects.restrict(request.user, "view").filter(
                **{f"interface_template__{self.hardware_type_field}": hardware_type}
            )
        }

        def slot(element, position, direction):
            pin = held.get((element["key"], position, direction))
            add_url = None
            if pin is None:
                add_url = _add_url(
                    request, self.hardware_type_field, hardware_type, "deviceormoduletypeopticalpin",
                    **{element["field"]: element["id"]},
                    **({"port_position": position} if element["kind"] != "dcim.interface" else {}),
                    direction=direction,
                )
            return {"pin": pin, "add_url": add_url}

        elements = [
            e for e in _elements(request.user, self.hardware_type_field, hardware_type, pins)
            if e["kind"] != "connector"
        ]
        ctx["rows"] = [
            {
                "element": element,
                "position": position,
                "slots": [slot(element, position, IN), slot(element, position, OUT)],
                "bidi": held.get((element["key"], position, BIDI)),
                "transceiver": transceivers.get(element["id"]) if element["kind"] == "dcim.interface" else None,
            }
            for element in elements
            for position in range(1, element["positions"] + 1)
        ]
        return ctx


# The NetBox templates a pin can surface on: (model label, the pin's field, the template model).
PORT_TEMPLATES = (
    ("dcim.frontport", "front_port_template", FrontPortTemplate),
    ("dcim.rearport", "rear_port_template", RearPortTemplate),
    ("dcim.interface", "interface_template", InterfaceTemplate),
)
KIND_LABELS = {"dcim.frontport": "Front port", "dcim.rearport": "Rear port", "dcim.interface": "Interface"}


def _element_key(pin):
    """The drawn element a pin is on: a port, an interface or a bay connector; None for none."""
    for kind, field, _ in PORT_TEMPLATES:
        if getattr(pin, f"{field}_id"):
            return f"port:{kind}:{getattr(pin, f'{field}_id')}"
    if pin.connector:
        return f"connector:{pin.module_bay_template_id or 0}:{pin.connector}"
    return None


def _elements(user, hardware_type_field, hardware_type, pins, bays=None):
    """
    The hardware type's front ports, rear ports and interfaces, the bay connectors its pins are on,
    and the module bays its ODU blocks have as ports, as drawn elements. Front ports, interfaces and
    an ODU block's bays face the front; rear ports and bay connectors the back. An interface with a
    transceiver says so, and one without the signal NetBox's type names, if any.
    """
    elements = []
    transceivers = {
        t.interface_template_id: t
        for t in models.Transceiver.objects.restrict(user, "view")
        .filter(**{f"interface_template__{hardware_type_field}": hardware_type}).prefetch_related("modes")
    }
    for kind, field, model in PORT_TEMPLATES:
        for template in model.objects.restrict(user, "view").filter(**{hardware_type_field: hardware_type}):
            extra = {}
            if kind == "dcim.interface" and (transceiver := transceivers.get(template.pk)):
                extra = {
                    "transceiver": {
                        "url": transceiver.get_absolute_url(),
                        "modes": ", ".join(m.name for m in transceiver.modes.all()),
                    },
                    "digital_label": "Transceiver",
                }
            elif kind == "dcim.interface" and (signal := signal_of_type(template)):
                extra = {"signal": models._label(SignalChoices, signal)}
            elements.append({
                **extra,
                "key": f"port:{kind}:{template.pk}",
                "kind": kind,
                "kind_label": KIND_LABELS[kind],
                "field": field,
                "id": template.pk,
                "name": template.name,
                "positions": getattr(template, "positions", 1) or 1,
                "side": "rear" if kind == "dcim.rearport" else "front",
                # NetBox's component templates have no page of their own: their edit form is it.
                "url": reverse(f"dcim:{model._meta.model_name}_edit", kwargs={"pk": template.pk}),
            })
    if hardware_type_field == "module_type" and len(elements) == 1 and (signal := elements[0].get("signal")):
        # A grey pluggable: a module type of one interface, whose NetBox type names its signal.
        elements[0].update(transceiver={"modes": signal}, digital_label="Transceiver")
    connectors = {}
    for bay in (bays or {}).values():
        connectors[f"connector:{bay.pk}:"] = {
            "key": f"connector:{bay.pk}:",
            "kind": "connector",
            "kind_label": "Module bay",
            "name": bay.name,
            "positions": 1,
            "side": "front",
            "lanes": ["digital"],
            "digital_label": "Cage",
            "url": reverse("dcim:modulebaytemplate_edit", kwargs={"pk": bay.pk}),
        }
    for pin in pins:
        if pin.connector:
            key = _element_key(pin)
            bay = pin.module_bay_template
            connectors.setdefault(key, {
                "key": key,
                "kind": "connector",
                "kind_label": "Bay connector",
                "name": f"{bay.name} {pin.connector}" if bay else pin.connector,
                "positions": 1,
                "side": "rear",
                "url": reverse("dcim:modulebaytemplate_edit", kwargs={"pk": bay.pk}) if bay else None,
            })
    return elements + sorted(connectors.values(), key=lambda e: e["name"])


def _add_url(request, hardware_type_field, hardware_type, model, **params):
    """The add form of a plugin model, filled in for this hardware type; None without permission."""
    if not request.user.has_perm(f"netbox_dwdm.add_{model}"):
        return None
    params = {hardware_type_field: hardware_type.pk, **params, "return_url": request.path}
    return f"{reverse(f'plugins:netbox_dwdm:{model}_add')}?{urlencode(params)}"


def _surface(pin):
    """Where a pin meets other hardware, for example `L1`, `MPO:3`, `Slot 1 BP1` or `c1`; empty when nowhere."""
    if port := pin.front_port_template or pin.rear_port_template:
        return port.name if port.positions == 1 else f"{port.name}:{pin.port_position}"
    if pin.interface_template:
        return pin.interface_template.name
    bay = pin.module_bay_template
    return (f"{bay.name} {pin.connector}" if bay else pin.connector) if pin.connector else ""


class CrossConnectPanel(panels.ObjectAttributesPanel):
    unit = attrs.RelatedObjectAttr("unit", label="Unit", linkify=True)
    hardware_type = attrs.RelatedObjectAttr("hardware_type", label="Hardware type", linkify=True)
    source_pin = attrs.RelatedObjectAttr("source_pin", label="From", linkify=True)
    target_pin = attrs.RelatedObjectAttr("target_pin", label="To", linkify=True)


class OpticalCrossConnectPanel(CrossConnectPanel):
    frequency_start = THzAttr("frequency_start", label="Start (THz)")
    frequency_end = THzAttr("frequency_end", label="End (THz)")
    description = attrs.TextAttr("description")


class DigitalCrossConnectPanel(panels.ObjectAttributesPanel):
    device = attrs.RelatedObjectAttr("device", label="Device", linkify=True)
    a_interface = attrs.RelatedObjectAttr("a_interface", label="A", linkify=True)
    a_tributary_slots = SlotsAttr("a_tributary_slots", label="A slots")
    z_interface = attrs.RelatedObjectAttr("z_interface", label="Z", linkify=True)
    z_tributary_slots = SlotsAttr("z_tributary_slots", label="Z slots")
    description = attrs.TextAttr("description")


class OpticalSpectrumServicePanel(panels.ObjectAttributesPanel):
    name = attrs.TextAttr("name")
    frequency_start = THzAttr("frequency_start", label="Start (THz)")
    frequency_end = THzAttr("frequency_end", label="End (THz)")
    z_to_a_frequency_start = THzAttr("z_to_a_frequency_start", label="Z→A start (THz)")
    z_to_a_frequency_end = THzAttr("z_to_a_frequency_end", label="Z→A end (THz)")
    a_device = attrs.RelatedObjectAttr(
        "a_front_port.device", label="A device", linkify=True, grouped_by="virtual_chassis"
    )
    a_front_port = attrs.RelatedObjectAttr("a_front_port", label="A add/drop", linkify=True)
    a_position = attrs.NumericAttr("a_position", label="A position")
    z_device = attrs.RelatedObjectAttr(
        "z_front_port.device", label="Z device", linkify=True, grouped_by="virtual_chassis"
    )
    z_front_port = attrs.RelatedObjectAttr("z_front_port", label="Z add/drop", linkify=True)
    z_position = attrs.NumericAttr("z_position", label="Z position")
    description = attrs.TextAttr("description")


class OpticalTransportSignalPanel(panels.ObjectAttributesPanel):
    name = attrs.TextAttr("name")
    spectrum_service = attrs.RelatedObjectAttr("spectrum_service", label="Spectrum service", linkify=True)
    mode = attrs.RelatedObjectAttr("mode", label="Mode", linkify=True)
    capacity = attrs.TextAttr("capacity", label="G.709")
    central_frequency = THzAttr("central_frequency", label="Centre (THz)")
    z_to_a_central_frequency = THzAttr("z_to_a_central_frequency", label="Z→A centre (THz)")
    a_device = attrs.RelatedObjectAttr(
        "a_interface.device", label="A device", linkify=True, grouped_by="virtual_chassis"
    )
    a_interface = attrs.RelatedObjectAttr("a_interface", label="A interface", linkify=True)
    z_device = attrs.RelatedObjectAttr(
        "z_interface.device", label="Z device", linkify=True, grouped_by="virtual_chassis"
    )
    z_interface = attrs.RelatedObjectAttr("z_interface", label="Z interface", linkify=True)
    description = attrs.TextAttr("description")


class OpticalDigitalServicePanel(panels.ObjectAttributesPanel):
    name = attrs.TextAttr("name")
    signal = attrs.ChoiceAttr("signal")
    a_device = attrs.RelatedObjectAttr(
        "a_interface.device", label="A device", linkify=True, grouped_by="virtual_chassis"
    )
    a_interface = attrs.RelatedObjectAttr("a_interface", label="A interface", linkify=True)
    z_device = attrs.RelatedObjectAttr(
        "z_interface.device", label="Z device", linkify=True, grouped_by="virtual_chassis"
    )
    z_interface = attrs.RelatedObjectAttr("z_interface", label="Z interface", linkify=True)
    description = attrs.TextAttr("description")


class ServiceStatePanel(panels.Panel):
    """
    Whether the network carries the service: the trace from one end, with the service's spectrum
    or slots, and whether it reaches the other. Worked out on every view; nothing is stored.
    """

    template_name = "netbox_dwdm/panels/service_state.html"
    title = "State"

    def get_context(self, context):
        from .services import state_of

        ctx = super().get_context(context)
        obj, request = ctx["object"], ctx["request"]
        ctx["service_state"] = state_of(obj, request.user)
        device = next(iter(ctx["service_state"].devices), None)
        if device is not None:
            query = urlencode({"site": device.site_id, obj._meta.model_name: obj.pk})
            ctx["diagram_url"] = f"{reverse('plugins:netbox_dwdm:site_diagram')}?{query}"
        ctx["viewer_url"] = f"{reverse('plugins:netbox_dwdm:service_viewer')}?{urlencode({obj._meta.model_name: obj.pk})}"
        return ctx

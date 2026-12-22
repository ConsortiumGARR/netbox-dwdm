"""Small hardware types shared by the tests."""

from dcim.models import DeviceType, FrontPortTemplate, InterfaceTemplate, Manufacturer, ModuleBayTemplate, ModuleType


def make_hardware_types():
    """
    Return a chassis (device type) with one module bay, and an amplifier card (module type)
    with two simplex front ports: LINE-IN and LINE-OUT, one position each.
    """
    manufacturer = Manufacturer.objects.create(name="Acme", slug="acme")
    chassis = DeviceType.objects.create(manufacturer=manufacturer, model="Chassis", slug="chassis")
    bay = ModuleBayTemplate.objects.create(device_type=chassis, name="Slot 1")
    card = ModuleType.objects.create(manufacturer=manufacturer, model="Amplifier card")
    line_in = FrontPortTemplate.objects.create(module_type=card, name="LINE-IN", type="lc", positions=1)
    line_out = FrontPortTemplate.objects.create(module_type=card, name="LINE-OUT", type="lc", positions=1)
    return chassis, bay, card, line_in, line_out


def make_roadm():
    """
    Return an installed ROADM (a device) with a flex-grid WSS (COM in; OUT1..OUT4 out), as a dict
    of the device and its pins by name.
    """
    from dcim.models import Device, DeviceRole, Site

    from netbox_dwdm.models import OpticalBlock, DeviceOrModuleTypeOpticalPin

    manufacturer, _ = Manufacturer.objects.get_or_create(name="Acme", slug="acme")
    roadm = DeviceType.objects.create(manufacturer=manufacturer, model="ROADM", slug="roadm")
    wss = OpticalBlock.objects.create(device_type=roadm, name="WSS", block_type="wss", grid="itu-flex")
    pins = {"COM": DeviceOrModuleTypeOpticalPin.objects.create(device_type=roadm, optical_block=wss, name="COM", direction="in")}
    for n in range(1, 5):
        pins[f"OUT{n}"] = DeviceOrModuleTypeOpticalPin.objects.create(
            device_type=roadm, optical_block=wss, name=f"OUT{n}", direction="out"
        )
    site = Site.objects.create(name="Site", slug="site")
    role = DeviceRole.objects.create(name="ROADM", slug="roadm")
    device = Device.objects.create(name="roadm-1", device_type=roadm, site=site, role=role)
    return {"device": device, **pins}


def flex_slot(n, width=50_000):
    """The n-th slot of `width` MHz above 193.1 THz on the flexible grid, as (start, end)."""
    centre = 193_100_000 + n * width
    return centre - width // 2, centre + width // 2


def transceiver(interface_template, *modes, tuning=None, grid=None):
    """A transceiver on an interface template, with modes given as (name, signal, carrier width or None)."""
    from netbox_dwdm.models import Transceiver, TransceiverMode

    found = Transceiver.objects.create(
        interface_template=interface_template, grid=grid or ("itu-flex" if tuning else ""),
        tuning_range_start=tuning[0] if tuning else None, tuning_range_end=tuning[1] if tuning else None,
    )
    for name, signal, width in modes:
        TransceiverMode.objects.create(transceiver=found, name=name, signal=signal, carrier_width=width)
    return found


def make_switchponder():
    """
    An installed switchponder: two coherent lines (interfaces L1, L2: OTUC2 at 200G, OTU4 at 100G),
    four clients (C1..C3: 100GE, C4: 10GE), and an ODU switch with all six as ports. Returns a dict
    of the device, its interfaces by name, the switch and the line modes.
    """
    from dcim.models import Device, DeviceRole, Interface, Site

    from netbox_dwdm.models import OduBlock

    manufacturer, _ = Manufacturer.objects.get_or_create(name="Acme", slug="acme")
    swp = DeviceType.objects.create(manufacturer=manufacturer, model="Switchponder", slug="switchponder")
    templates = {}
    for n in (1, 2):
        templates[f"L{n}"] = InterfaceTemplate.objects.create(device_type=swp, name=f"L{n}", type="other")
        transceiver(templates[f"L{n}"], ("200G", "otuc2", 75_000), ("100G", "otu4", 50_000),
                    tuning=(191_000_000, 196_500_000))
    for n in range(1, 5):
        templates[f"C{n}"] = InterfaceTemplate.objects.create(device_type=swp, name=f"C{n}", type="other")
        transceiver(templates[f"C{n}"], ("10GE", "10ge", None) if n == 4 else ("100GE", "100ge", None))
    switch = OduBlock.objects.create(device_type=swp, name="SW", kind="switch")
    switch.interface_templates.set(templates.values())
    site, _ = Site.objects.get_or_create(name="Switchponder site", slug="swp-site")
    role, _ = DeviceRole.objects.get_or_create(name="Transponder", slug="transponder")
    device = Device.objects.create(name="swp-1", device_type=swp, site=site, role=role)
    return {
        "device": device, "switch": switch, "type": swp,
        **{name: Interface.objects.get(device=device, name=name) for name in templates},
    }


def make_line():
    """
    Two transponders on a line through two ROADMs of one platform, every link duplex:

        TA (c1, line) ── ROADM-A (AD ⇄ LINE) ══ ROADM-B (LINE ⇄ AD) ── TB (line, c1)

    A ROADM's add/drop port AD takes the client's light into its MUX towards LINE, and gives it
    the light its DEMUX takes from LINE. `add` is ROADM-A's AD, `drop` ROADM-B's.

    A transponder has a 100GE client transceiver on interface c1 and a coherent line transceiver
    on interface `line`, cabled to the add/drop port; an ODU mux puts c1 on the line. Returns a dict
    of the objects by name.
    """
    from dcim.models import Cable, Device, DeviceRole, FrontPort, Interface, Platform, Site

    from netbox_dwdm.models import DeviceOrModuleTypeOpticalPin, OduBlock, OpticalBlock

    manufacturer, _ = Manufacturer.objects.get_or_create(name="Acme", slug="acme")
    site = Site.objects.create(name="Line site", slug="line-site")
    role = DeviceRole.objects.create(name="Optical", slug="optical")
    platform = Platform.objects.create(name="Line system", slug="line-system")

    txp = DeviceType.objects.create(manufacturer=manufacturer, model="Transponder", slug="transponder")
    client = InterfaceTemplate.objects.create(device_type=txp, name="c1", type="100gbase-x-qsfp28")
    line_if = InterfaceTemplate.objects.create(device_type=txp, name="line", type="other")
    line = transceiver(line_if, ("100G-QPSK", "otuc1", 50_000), tuning=(191_000_000, 196_000_000))
    mode = line.modes.get()
    transceiver(client, ("100GE", "100ge", None))
    odu_mux = OduBlock.objects.create(device_type=txp, name="MUX", kind="mux", line_interface_template=line_if,
                                      client_signal="100ge")
    odu_mux.interface_templates.set([client])

    roadm = DeviceType.objects.create(manufacturer=manufacturer, model="Degree", slug="degree")
    ports = {name: FrontPortTemplate.objects.create(device_type=roadm, name=name, type="lc", positions=1)
             for name in ("AD", "LINE")}
    mux = OpticalBlock.objects.create(device_type=roadm, name="MUX", block_type="amplifier")
    DeviceOrModuleTypeOpticalPin.objects.create(device_type=roadm, optical_block=mux, name="IN", direction="in",
                              front_port_template=ports["AD"], port_position=1)
    DeviceOrModuleTypeOpticalPin.objects.create(device_type=roadm, optical_block=mux, name="OUT", direction="out",
                              front_port_template=ports["LINE"], port_position=1)
    demux = OpticalBlock.objects.create(device_type=roadm, name="DEMUX", block_type="amplifier")
    DeviceOrModuleTypeOpticalPin.objects.create(device_type=roadm, optical_block=demux, name="IN", direction="in",
                              front_port_template=ports["LINE"], port_position=1)
    DeviceOrModuleTypeOpticalPin.objects.create(device_type=roadm, optical_block=demux, name="OUT", direction="out",
                              front_port_template=ports["AD"], port_position=1)

    def device(name, device_type, platform=None):
        return Device.objects.create(name=name, device_type=device_type, site=site, role=role, platform=platform)

    objs = {
        "ta": device("ta", txp), "tb": device("tb", txp),
        "roadm_a": device("roadm-a", roadm, platform), "roadm_b": device("roadm-b", roadm, platform),
        "mode": mode, "platform": platform, "site": site,
    }
    port = lambda d, name: FrontPort.objects.get(device=objs[d], name=name)  # noqa: E731
    for name in ("ta", "tb"):
        objs[f"{name}_c1"] = Interface.objects.get(device=objs[name], name="c1")
        objs[f"{name}_line"] = Interface.objects.get(device=objs[name], name="line")
    objs["add"], objs["drop"] = port("roadm_a", "AD"), port("roadm_b", "AD")
    for a, b in ((objs["ta_line"], objs["add"]), (port("roadm_a", "LINE"), port("roadm_b", "LINE")),
                 (objs["drop"], objs["tb_line"])):
        Cable(a_terminations=[a], b_terminations=[b]).save()
    objs["span"] = FrontPort.objects.get(device=objs["roadm_a"], name="LINE").cable
    return objs


def owner_service(name="Owner", band=(184_000_000, 197_000_000)):
    """
    A spectrum service for cross-connects to belong to (each must belong to one), between the two
    ports of a patch panel of its own: its light reaches nothing else.
    """
    from dcim.models import Device, DeviceRole, FrontPort, Site

    from netbox_dwdm.models import OpticalSpectrumService

    if (existing := OpticalSpectrumService.objects.filter(name=name).first()) is not None:
        return existing
    manufacturer, _ = Manufacturer.objects.get_or_create(name="Acme", slug="acme")
    panel_type, _ = DeviceType.objects.get_or_create(manufacturer=manufacturer, model="Owner panel", slug="owner-panel")
    site, _ = Site.objects.get_or_create(name="Owner site", slug="owner-site")
    role, _ = DeviceRole.objects.get_or_create(name="Owner", slug="owner")
    panel = Device.objects.create(name=f"panel-{name}", device_type=panel_type, site=site, role=role)
    a = FrontPort.objects.create(device=panel, name="A", type="lc", positions=1)
    z = FrontPort.objects.create(device=panel, name="Z", type="lc", positions=1)
    return OpticalSpectrumService.objects.create(
        name=name, frequency_start=band[0], frequency_end=band[1], a_front_port=a, z_front_port=z
    )


def line_service(line, name, band, **kwargs):
    """A spectrum service on the line of `make_line`: from ROADM-A's ADD to ROADM-B's DROP."""
    from netbox_dwdm.models import OpticalSpectrumService

    return OpticalSpectrumService.objects.create(
        name=name, frequency_start=band[0], frequency_end=band[1], a_front_port=line["add"],
        z_front_port=line["drop"], **kwargs,
    )

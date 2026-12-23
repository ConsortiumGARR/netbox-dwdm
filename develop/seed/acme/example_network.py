"""
Example network on the Acme hardware of this directory (import its YAML files first, see README.md):
a ring of three sites, a line system at each, transponders and routers at Site A and Site B.

        ols-a ═══════ ols-b        each ols-x: a ROADM degree in slot 1 (to the next site) and
          ╚═══ ols-c ═══╝          in slot 2 (to the previous one), the controller in slot 9
                                   each ols-x-passive: chassis 101 of the same virtual chassis,
                                   a splitter-combiner card in slot 1, a shuffle panel in slot 2

    rtr-a ETH 1/0/1  [ZR+] ───────────────────────────────────────── ADD-DROP 101/1/1
    rtr-a ETH 1/0/2  [SR4] ── TRIB 1/1/1 trx-a (switch) LINE 1/1/1 ── ADD-DROP 101/1/2
    rtr-a ETH 1/0/3  [LR4] ── TRIB 1/2/1 trx-a (mux)    LINE 1/2/1 ── ADD-DROP 101/1/3

and the same at Site B. Three services run from A to B, routed by the plugin: a 400GE straight between
the routers on their ZR+ (each is client and line at once), a 400GE through the ODU switch of the card
with embedded lines (the plugin sets its digital cross-connect) and a 100GE through the fixed mux of the
card with pluggable lines.

Inside a site, the shuffle panel joins each degree's first MPO to the splitter-combiner card, and
the two degrees to each other. Run it in the NetBox container (here the develop stack's):

    docker cp develop/seed/acme/example_network.py netbox_dwdm-netbox-1:/tmp/
    docker exec netbox_dwdm-netbox-1 python /opt/netbox/netbox/manage.py shell \\
        -c "exec(open('/tmp/example_network.py').read())"

What is there already is kept, so it can be run again.
"""

from decimal import Decimal

from dcim.models import (
    Cable, Device, DeviceRole, DeviceType, FrontPort, Interface, Module, ModuleBay, ModuleType, RearPort, Site,
    VirtualChassis,
)
from django.db import transaction

from netbox_dwdm import routing, routing_digital
from netbox_dwdm.models import OpticalDigitalService, OpticalSpectrumService, OpticalTransportSignal, TransceiverMode
from netbox_dwdm.services import state_of
from netbox_dwdm.spectrum_assignment import first_fit


def role(name, color):
    return DeviceRole.objects.get_or_create(name=name, defaults={"slug": name.lower().replace(" ", "-"), "color": color})[0]


def device(name, model, site, device_role, **chassis):
    return Device.objects.get_or_create(name=name, defaults={
        "device_type": DeviceType.objects.get(manufacturer__name="Acme", model=model), "site": site,
        "role": device_role, **chassis})[0]


def install(device, bay_name, model, parent=None):
    bay = ModuleBay.objects.get(device=device, name=bay_name, module=parent)
    return Module.objects.filter(module_bay=bay).first() or Module.objects.create(
        device=device, module_bay=bay, module_type=ModuleType.objects.get(manufacturer__name="Acme", model=model))


def cable(a, b, **kwargs):
    if a.cable_id is None and b.cable_id is None:
        Cable(a_terminations=[a], b_terminations=[b], **kwargs).save()


def front(device_name, name):
    return FrontPort.objects.get(device__name=device_name, name=name)


def rear(device_name, name):
    return RearPort.objects.get(device__name=device_name, name=name)


def interface(device_name, name):
    return Interface.objects.get(device__name=device_name, name=name)


LINE_SYSTEM, TRANSPONDER, ROUTER = role("Line system", "009688"), role("Transponder", "9c27b0"), role("Router", "2196f3")
FIBRE, MPO = {"type": "smf-os2"}, {"type": "smf-os2", "profile": "single-1c4p"}

# -- The line system ---------------------------------------------------------------------------------

# Where the network map draws the sites: Milan, Rome and Venice.
PLACES = {"a": ("45.464200", "9.190000"), "b": ("41.902800", "12.496400"), "c": ("45.440800", "12.315500")}

for x in "abc":
    with transaction.atomic():
        site = Site.objects.get_or_create(name=f"Site {x.upper()}", defaults={"slug": f"site-{x}"})[0]
        if site.latitude is None and site.longitude is None:
            site.latitude, site.longitude = map(Decimal, PLACES[x])
            site.save()
        # The ports take the chassis number when they are made: a device joins its virtual chassis first.
        vc = VirtualChassis.objects.get_or_create(name=f"ols-{x}")[0]
        ols = device(f"ols-{x}", "Modular Line System Chassis", site, LINE_SYSTEM, virtual_chassis=vc, vc_position=1)
        shelf = device(f"ols-{x}-passive", "Modular Line System Passive Shelf", site, LINE_SYSTEM,
                       virtual_chassis=vc, vc_position=101)
        if vc.master_id is None:
            vc.master = ols
            vc.save()
        for slot in (1, 2):
            install(ols, f"Slot {slot}", "ROADM degree 1x20 twinWSS")
        install(ols, "Slot 9", "OLS CTRL card")
        install(shelf, "Slot 1", "Splitter-combiner card")
        install(shelf, "Slot 2", "Shuffle Panel")
        # Shuffle panel: position n of MPO m meets position m of MPO 4 + n. MPO 1 and 2 are the degrees';
        # MPO 7 takes position 3 of each to the splitter-combiner card, MPO 6 position 2 of degree 1 to degree 2.
        cable(front(ols.name, "SYS 1/1/1"), front(shelf.name, "MPO 101/2/1"), **MPO)
        cable(front(ols.name, "SYS 1/2/1"), front(shelf.name, "MPO 101/2/2"), **MPO)
        cable(front(ols.name, "SYS 1/2/2"), rear(shelf.name, "MPO 101/2/6"), **MPO)
        cable(front(shelf.name, "SYS 101/1/1"), rear(shelf.name, "MPO 101/2/7"), **MPO)

for x, following in ("ab", "bc", "ca"):
    cable(front(f"ols-{x}", "LINE 1/1/1"), front(f"ols-{following}", "LINE 1/2/1"), **FIBRE)

# -- Transponders and routers ------------------------------------------------------------------------

for x in "ab":
    with transaction.atomic():
        site, add_drop = Site.objects.get(name=f"Site {x.upper()}"), f"ols-{x}-passive"
        trx = device(f"trx-{x}", "Modular Transponder Chassis", site, TRANSPONDER)
        rtr = device(f"rtr-{x}", "Router with QSFP-DD cages", site, ROUTER)
        embedded = install(trx, "Slot 1", "Transponder card with embedded lines")
        pluggable = install(trx, "Slot 2", "Transponder card with pluggable lines")
        install(trx, "Slot 5", "TRX CTRL card")
        install(trx, "TRIB 1", "QSFP-DD 400G SR4", parent=embedded)
        install(trx, "LINE 1", "CFP2-DCO 200G", parent=pluggable)
        install(trx, "TRIB 1", "QSFP28 100G LR4", parent=pluggable)
        for cage, model in (("Cage 1", "QSFP-DD 400G ZR+"), ("Cage 2", "QSFP-DD 400G SR4"), ("Cage 3", "QSFP28 100G LR4")):
            install(rtr, cage, model)
        cable(interface(rtr.name, "ETH 1/0/1"), front(add_drop, "ADD-DROP 101/1/1"), **FIBRE)
        cable(interface(trx.name, "LINE 1/1/1"), front(add_drop, "ADD-DROP 101/1/2"), **FIBRE)
        cable(interface(trx.name, "LINE 1/2/1"), front(add_drop, "ADD-DROP 101/1/3"), **FIBRE)
        cable(interface(rtr.name, "ETH 1/0/2"), interface(trx.name, "TRIB 1/1/1"), type="mmf-om4")
        cable(interface(rtr.name, "ETH 1/0/3"), interface(trx.name, "TRIB 1/2/1"), **FIBRE)

# -- Services ----------------------------------------------------------------------------------------


def digital_service(name, signal, a, z):
    """A digital service between two clients, as the plugin routes it: the first plan it offers."""
    found = OpticalDigitalService.objects.filter(name=name).first()
    if found is None:
        plans = routing_digital.candidates(a, z, signal)
        if not plans:
            raise RuntimeError(f"{name}: no route")
        found = routing_digital.write(plans[0], name, signal, a, z)
    return found


with transaction.atomic():
    # The ZR+ light between the routers, on the lowest 75 GHz free on the shortest routes.
    a, z = interface("rtr-a", "ETH 1/0/1"), interface("rtr-b", "ETH 1/0/1")
    ip_spectrum = OpticalSpectrumService.objects.filter(name="IP A-B OSS").first()
    if ip_spectrum is None:
        ends = {"a_port": front("ols-a-passive", "ADD-DROP 101/1/1").pk, "z_port": front("ols-b-passive", "ADD-DROP 101/1/1").pk}
        band, route = first_fit(routing.Request(**ends, width=75_000))
        ip_spectrum = routing.create_service(routing.Request(**ends, band=band), route, name="IP A-B OSS")
    ip_signal = OpticalTransportSignal.objects.filter(name="IP A-B OTS").first()
    if ip_signal is None:
        ip_signal = OpticalTransportSignal(
            name="IP A-B OTS", spectrum_service=ip_spectrum, a_interface=a, z_interface=z,
            mode=TransceiverMode.objects.get(transceiver__interface_template__module_type=a.module.module_type,
                                             name="OpenZR+ 400G-16QAM"),
            central_frequency=(ip_spectrum.frequency_start + ip_spectrum.frequency_end) // 2)
        ip_signal.full_clean()
        ip_signal.save()
    ip = digital_service("IP A-B", "400ge", a, z)  # on that transport signal
    switched = digital_service("400GE A-B", "400ge", interface("trx-a", "TRIB 1/1/1"), interface("trx-b", "TRIB 1/1/1"))
    muxed = digital_service("100GE A-B", "100ge", interface("trx-a", "TRIB 1/2/1"), interface("trx-b", "TRIB 1/2/1"))

for obj in (ip_spectrum, ip_signal, ip, switched, *switched.transport_signals.all(), muxed, *muxed.transport_signals.all()):
    state = state_of(obj)
    print(f"{obj._meta.verbose_name}: {obj} [{state.state}]", *state.issues, sep="\n  ")

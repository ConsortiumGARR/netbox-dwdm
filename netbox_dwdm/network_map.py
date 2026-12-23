"""
The network map's data (docs/map.md): the sites with optical hardware, where NetBox says they are,
the cables between them, and the way of a service. Worked out from the rows each time, nothing stored.
"""

from collections import defaultdict

from dcim.models import Cable, CableTermination, Device, Module, Site
from django.conf import settings
from django.db.models import Exists, OuterRef, Q
from django.urls import reverse
from django.utils.http import urlencode

from .models import DeviceOrModuleTypeOpticalPin, OpticalSpectrumService, SpectrumClaim, Transceiver
from .services import state_of

TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
TILE_ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'

# A cable whose type is not set may be a fibre; one of copper is not.
MAYBE_FIBRE = (
    Q(type__isnull=True) | Q(type="") | Q(type__startswith="smf") | Q(type__startswith="mmf") | Q(type="aoc")
)


def tiles():
    """The background's tiles, or None where `map_tile_url` is set to None."""
    config = settings.PLUGINS_CONFIG.get("netbox_dwdm", {})
    url = config.get("map_tile_url", TILE_URL)
    if not url:
        return None
    return {"url": url, "attribution": config.get("map_tile_attribution", TILE_ATTRIBUTION if url == TILE_URL else "")}


def optical_devices(user):
    """The devices of, or holding a module of, a type with optical pins or transceivers."""
    pins, transceivers = DeviceOrModuleTypeOpticalPin.objects, Transceiver.objects
    modules = Module.objects.filter(
        Q(module_type__in=pins.filter(module_type__isnull=False).values("module_type"))
        | Q(module_type__in=transceivers.filter(interface_template__module_type__isnull=False).values(
            "interface_template__module_type"))
    )
    return Device.objects.restrict(user, "view").filter(
        Q(device_type__in=pins.filter(device_type__isnull=False).values("device_type"))
        | Q(device_type__in=transceivers.filter(interface_template__device_type__isnull=False).values(
            "interface_template__device_type"))
        | Q(pk__in=modules.values("device"))
    )


def inter_site_cables(user, way=()):
    """
    The cables from one site to another that may be part of the optical network: fibres with a front
    or rear port at an end, and whatever cables are on a service's way.
    """
    far = CableTermination.objects.filter(cable=OuterRef("cable"), cable_end="B", _site__isnull=False).exclude(
        _site=OuterRef("_site")
    )
    crossing = CableTermination.objects.filter(Exists(far), cable_end="A", _site__isnull=False).values("cable")
    on_port = CableTermination.objects.filter(
        cable=OuterRef("pk"), termination_type__app_label="dcim", termination_type__model__in=("frontport", "rearport")
    )
    return Cable.objects.restrict(user, "view").filter(pk__in=crossing).filter(
        (MAYBE_FIBRE & Exists(on_port)) | Q(pk__in=way)
    )


def _end(terminations):
    """One end of a cable, for people: its device and ports."""
    devices = list(dict.fromkeys(str(t._device) for t in terminations if t._device_id))
    return " ".join([*devices, ", ".join(str(t.termination) for t in terminations)])


def _cable(cable, ends, services):
    return {
        "id": cable.pk,
        "name": str(cable),
        "url": cable.get_absolute_url(),
        "type": str(cable.get_type_display() or ""),
        "status": "" if cable.status == "connected" else str(cable.get_status_display()),
        "length": f"{cable.length.normalize():f} {cable.length_unit}" if cable.length is not None else "",
        "a": _end(ends["A"]),
        "b": _end(ends["B"]),
        "services": services,
    }


def _service(service, state):
    query = urlencode({service._meta.model_name: service.pk})
    return {
        "name": str(service),
        "url": service.get_absolute_url(),
        "kind": str(service._meta.verbose_name),
        "state": state.state,
        "issues": state.issues,
        "viewer_url": f"{reverse('plugins:netbox_dwdm:service_viewer')}?{query}",
        "cables": sorted(state.way.cables),
        "sites": sorted(set(
            CableTermination.objects.filter(cable__in=state.way.cables, _site__isnull=False).values_list("_site", flat=True)
        )),
    }


def network_map(user, service=None):
    """The map: its sites, the lines between them (one per pair of sites), and the service to light up."""
    page = reverse("plugins:netbox_dwdm:network_map")
    state = state_of(service, user) if service else None

    devices = defaultdict(list)
    for device in optical_devices(user).select_related("role").order_by("name", "pk"):
        devices[device.site_id].append({
            "name": str(device), "url": device.get_absolute_url(), "role": str(device.role), "color": device.role.color,
        })

    cables = {c.pk: c for c in inter_site_cables(user, state.way.cables if state else ())}
    ends = {pk: {"A": [], "B": []} for pk in cables}
    for termination in CableTermination.objects.filter(cable__in=cables).select_related("_device").prefetch_related(
        "termination"
    ).order_by("pk"):
        ends[termination.cable_id][termination.cable_end].append(termination)

    # The spectrum services with light on each cable: their claims.
    services = {
        s.pk: {"name": s.name, "url": f"{page}?{urlencode({'opticalspectrumservice': s.pk})}"}
        for s in OpticalSpectrumService.objects.restrict(user, "view").only("name")
    }
    carried = defaultdict(list)
    for cable_id, service_id in SpectrumClaim.objects.filter(via_cable__in=cables).order_by(
        "spectrum_service__name"
    ).values_list("via_cable", "spectrum_service").distinct():
        if service_id in services:
            carried[cable_id].append(services[service_id])

    line_cables = defaultdict(list)  # by the pair of sites
    for pk, cable in cables.items():
        described = _cable(cable, ends[pk], carried[pk])
        pairs = {tuple(sorted((a._site_id, b._site_id))) for a in ends[pk]["A"] for b in ends[pk]["B"]
                 if a._site_id and b._site_id and a._site_id != b._site_id}
        for pair in pairs:
            line_cables[pair].append(described)

    can_edit = user.has_perm("dcim.change_site")
    diagram = reverse("plugins:netbox_dwdm:site_diagram")
    sites = {}
    for site in Site.objects.restrict(user, "view").filter(pk__in={*devices, *(s for pair in line_cables for s in pair)}):
        placed = site.latitude is not None and site.longitude is not None
        sites[site.pk] = {
            "id": site.pk,
            "name": site.name,
            "url": site.get_absolute_url(),
            "position": [float(site.latitude), float(site.longitude)] if placed else None,
            "place_url": f"{reverse('dcim:site_edit', args=[site.pk])}?{urlencode({'return_url': page})}"
            if can_edit else site.get_absolute_url(),
            "diagram_url": f"{diagram}?{urlencode({'site': site.pk})}",
            "devices": devices[site.pk],
        }
    return {
        "sites": list(sites.values()),
        "lines": [{"sites": pair, "cables": described} for pair, described in sorted(line_cables.items())
                  if pair[0] in sites and pair[1] in sites],
        "service": _service(service, state) if service else None,
        "tiles": tiles(),
    }

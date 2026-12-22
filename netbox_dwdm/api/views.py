from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from netbox.api.viewsets import NetBoxModelViewSet, NetBoxReadOnlyModelViewSet
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .. import filtersets, models
from . import serializers


class OpticalBlockViewSet(NetBoxModelViewSet):
    queryset = models.OpticalBlock.objects.all()
    serializer_class = serializers.OpticalBlockSerializer
    filterset_class = filtersets.OpticalBlockFilterSet


class DeviceOrModuleTypeOpticalPinViewSet(NetBoxModelViewSet):
    # A pin's display name ("BLOCK.PIN") reads its block.
    queryset = models.DeviceOrModuleTypeOpticalPin.objects.select_related("optical_block")
    serializer_class = serializers.DeviceOrModuleTypeOpticalPinSerializer
    filterset_class = filtersets.DeviceOrModuleTypeOpticalPinFilterSet


class InternalOpticalLinkViewSet(NetBoxModelViewSet):
    # A link's display name ("BLOCK.PIN → BLOCK.PIN") reads both pins and their blocks.
    queryset = models.InternalOpticalLink.objects.select_related(
        "source_pin__optical_block", "target_pin__optical_block"
    )
    serializer_class = serializers.InternalOpticalLinkSerializer
    filterset_class = filtersets.InternalOpticalLinkFilterSet


class TransceiverViewSet(NetBoxModelViewSet):
    queryset = models.Transceiver.objects.select_related("interface_template")
    serializer_class = serializers.TransceiverSerializer
    filterset_class = filtersets.TransceiverFilterSet


class OduBlockViewSet(NetBoxModelViewSet):
    queryset = models.OduBlock.objects.all()
    serializer_class = serializers.OduBlockSerializer
    filterset_class = filtersets.OduBlockFilterSet


class TransceiverModeViewSet(NetBoxModelViewSet):
    queryset = models.TransceiverMode.objects.all()
    serializer_class = serializers.TransceiverModeSerializer
    filterset_class = filtersets.TransceiverModeFilterSet


class OpticalCrossConnectViewSet(NetBoxModelViewSet):
    # The display name reads both pins and their blocks.
    queryset = models.OpticalCrossConnect.objects.select_related(
        "source_pin__optical_block", "target_pin__optical_block"
    )
    serializer_class = serializers.OpticalCrossConnectSerializer
    filterset_class = filtersets.OpticalCrossConnectFilterSet


class DigitalCrossConnectViewSet(NetBoxModelViewSet):
    queryset = models.DigitalCrossConnect.objects.select_related("a_interface__device", "z_interface__device")
    serializer_class = serializers.DigitalCrossConnectSerializer
    filterset_class = filtersets.DigitalCrossConnectFilterSet


class OpticalSpectrumServiceViewSet(NetBoxModelViewSet):
    queryset = models.OpticalSpectrumService.objects.all()
    serializer_class = serializers.OpticalSpectrumServiceSerializer
    filterset_class = filtersets.OpticalSpectrumServiceFilterSet

    def _routes(self, request, service):
        from .. import routing

        if not request.user.has_perm("netbox_dwdm.view_opticalspectrumservice"):
            raise PermissionDenied
        asked = serializers.RouteRequestSerializer(data=request.data)
        asked.is_valid(raise_exception=True)
        req = asked.routing_request(service)
        found = routing.reroute_candidates(service, req) if service is not None else routing.routes(req)
        return Response([routing.describe(r) for r in found])

    @extend_schema(request=serializers.RouteRequestSerializer, responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["post"], url_path="routes")
    def routes(self, request):
        """
        Candidate routes for a new spectrum service, best first (docs/design/path-computation.md):
        each with its crossings (to post back as `route`), hops, sites, cross-connects, and the free
        spectrum when only a width was given. Nothing is written.
        """
        return self._routes(request, None)

    @extend_schema(request=serializers.RouteRequestSerializer, responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"], url_path="routes")
    def reroutes(self, request, pk=None):
        """Candidate routes for this service, changed as asked, as if it had none of its cross-connects."""
        return self._routes(request, self.get_object())


class OpticalTransportSignalViewSet(NetBoxModelViewSet):
    queryset = models.OpticalTransportSignal.objects.all()
    serializer_class = serializers.OpticalTransportSignalSerializer
    filterset_class = filtersets.OpticalTransportSignalFilterSet


class OpticalDigitalServiceViewSet(NetBoxModelViewSet):
    queryset = models.OpticalDigitalService.objects.all()
    serializer_class = serializers.OpticalDigitalServiceSerializer
    filterset_class = filtersets.OpticalDigitalServiceFilterSet

    @extend_schema(request=serializers.DigitalRouteRequestSerializer, responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["post"], url_path="routes")
    def routes(self, request):
        """
        Plans for a new digital service, best first (docs/design/path-computation.md §8): an
        existing transport signal with room, or a new one with its spectrum service; each checked.
        Nothing is written: post a plan back to routes/create/.
        """
        from .. import routing_digital

        asked = serializers.DigitalRouteRequestSerializer(data=request.data)
        asked.is_valid(raise_exception=True)
        d = asked.validated_data
        found = routing_digital.candidates(
            d["a_interface"], d["z_interface"], d["signal"], k=d.get("k"),
            exclude_sites=frozenset(x.pk for x in d.get("exclude_sites", ())),
            exclude_devices=frozenset(x.pk for x in d.get("exclude_devices", ())),
            exclude_cables=frozenset(x.pk for x in d.get("exclude_cables", ())),
        )
        return Response([routing_digital.describe(p) for p in found])

    @extend_schema(request=serializers.DigitalRouteWriteSerializer, responses={201: serializers.OpticalDigitalServiceSerializer})
    @action(detail=False, methods=["post"], url_path="routes/create")
    def create_routed(self, request):
        """Write a digital service on a plan, with everything it needs, in one transaction."""
        from django.core.exceptions import ValidationError as DjangoValidationError
        from rest_framework.exceptions import ValidationError

        from .. import routing, routing_digital

        needs = ("add_opticaltransportsignal", "add_opticalspectrumservice", "add_opticalcrossconnect",
                 "add_digitalcrossconnect")
        if not all(request.user.has_perm(f"netbox_dwdm.{p}") for p in needs):
            raise PermissionDenied
        asked = serializers.DigitalRouteWriteSerializer(data=request.data)
        asked.is_valid(raise_exception=True)
        d = asked.validated_data
        try:
            plan = routing_digital.Plan.from_dict(d["plan"])
            service = routing_digital.write(plan, d["name"], d["signal"], d["a_interface"], d["z_interface"],
                                            description=d.get("description", ""))
        except (KeyError, TypeError, ValueError) as error:
            raise ValidationError({"plan": f"Not a plan: {error}"})
        except routing.RouteGone as error:
            raise ValidationError({"plan": str(error)})
        except DjangoValidationError as error:
            raise ValidationError({"plan": error.messages})
        data = serializers.OpticalDigitalServiceSerializer(service, context={"request": request}).data
        return Response(data, status=201)


class OpticalLayoutViewSet(NetBoxModelViewSet):
    queryset = models.OpticalLayout.objects.select_related("device_type", "module_type")
    serializer_class = serializers.OpticalLayoutSerializer
    filterset_class = filtersets.OpticalLayoutFilterSet


class SiteDiagramLayoutViewSet(NetBoxModelViewSet):
    queryset = models.SiteDiagramLayout.objects.select_related("site", "location", "rack", "virtual_chassis")
    serializer_class = serializers.SiteDiagramLayoutSerializer
    filterset_class = filtersets.SiteDiagramLayoutFilterSet


class DeviceOrModuleOpticalPinViewSet(NetBoxReadOnlyModelViewSet):
    # The display name reads the unit, the pin and where it surfaces.
    queryset = models.DeviceOrModuleOpticalPin.objects.select_related(
        "device", "module__module_bay", "module__device", "pin__optical_block", "front_port", "rear_port", "interface"
    )
    serializer_class = serializers.DeviceOrModuleOpticalPinSerializer
    filterset_class = filtersets.DeviceOrModuleOpticalPinFilterSet


class SpectrumClaimViewSet(NetBoxReadOnlyModelViewSet):
    queryset = models.SpectrumClaim.objects.select_related("spectrum_service", "pin")
    serializer_class = serializers.SpectrumClaimSerializer
    filterset_class = filtersets.SpectrumClaimFilterSet

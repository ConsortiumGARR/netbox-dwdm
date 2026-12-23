from dcim.api.serializers import (
    DeviceSerializer,
    DeviceTypeSerializer,
    FrontPortSerializer,
    FrontPortTemplateSerializer,
    InterfaceSerializer,
    InterfaceTemplateSerializer,
    LocationSerializer,
    ModuleBaySerializer,
    ModuleBayTemplateSerializer,
    ModuleSerializer,
    ModuleTypeSerializer,
    RackSerializer,
    RearPortSerializer,
    RearPortTemplateSerializer,
    SiteSerializer,
    VirtualChassisSerializer,
)
from dcim.models import Cable, Device, FrontPort, Interface, Site
from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import extend_schema_field
from netbox.api.fields import ChoiceField, SerializedPKRelatedField
from netbox.api.serializers import BaseModelSerializer, NetBoxModelSerializer
from rest_framework import serializers

from .. import models
from ..choices import BlockTypeChoices, DirectionChoices, GridChoices, OduBlockKindChoices, SignalChoices


class OpticalBlockSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:opticalblock-detail")
    device_type = DeviceTypeSerializer(nested=True, required=False, allow_null=True, default=None)
    module_type = ModuleTypeSerializer(nested=True, required=False, allow_null=True, default=None)
    block_type = ChoiceField(choices=BlockTypeChoices)
    grid = ChoiceField(choices=GridChoices, required=False, allow_blank=True)

    class Meta:
        model = models.OpticalBlock
        fields = (
            "id", "url", "display", "device_type", "module_type", "name", "block_type", "grid",
            "description", "tags", "custom_fields", "created", "last_updated",
        )
        brief_fields = ("id", "url", "display", "name", "block_type", "description")


class DeviceOrModuleTypeOpticalPinSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:deviceormoduletypeopticalpin-detail")
    device_type = DeviceTypeSerializer(nested=True, required=False, allow_null=True, default=None)
    module_type = ModuleTypeSerializer(nested=True, required=False, allow_null=True, default=None)
    optical_block = OpticalBlockSerializer(nested=True, required=False, allow_null=True, default=None)
    direction = ChoiceField(choices=DirectionChoices)
    front_port_template = FrontPortTemplateSerializer(nested=True, required=False, allow_null=True, default=None)
    rear_port_template = RearPortTemplateSerializer(nested=True, required=False, allow_null=True, default=None)
    module_bay_template = ModuleBayTemplateSerializer(nested=True, required=False, allow_null=True, default=None)
    interface_template = InterfaceTemplateSerializer(nested=True, required=False, allow_null=True, default=None)

    class Meta:
        model = models.DeviceOrModuleTypeOpticalPin
        fields = (
            "id", "url", "display", "device_type", "module_type", "optical_block", "name",
            "direction", "passband_start", "passband_end", "insertion_loss_db",
            "front_port_template", "rear_port_template", "port_position", "module_bay_template", "connector",
            "interface_template",
            "description", "tags", "custom_fields", "created", "last_updated",
        )
        brief_fields = ("id", "url", "display", "name", "direction", "description")


class InternalOpticalLinkSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:internalopticallink-detail")
    source_pin = DeviceOrModuleTypeOpticalPinSerializer(nested=True)
    target_pin = DeviceOrModuleTypeOpticalPinSerializer(nested=True)

    class Meta:
        model = models.InternalOpticalLink
        fields = (
            "id", "url", "display", "source_pin", "target_pin",
            "description", "tags", "custom_fields", "created", "last_updated",
        )
        brief_fields = ("id", "url", "display", "description")


class TransceiverSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:transceiver-detail")
    interface_template = InterfaceTemplateSerializer(nested=True)
    device_type = DeviceTypeSerializer(nested=True, read_only=True)
    module_type = ModuleTypeSerializer(nested=True, read_only=True)
    grid = ChoiceField(choices=GridChoices, required=False, allow_blank=True)

    class Meta:
        model = models.Transceiver
        fields = (
            "id", "url", "display", "device_type", "module_type", "interface_template", "grid",
            "tuning_range_start", "tuning_range_end", "description", "tags", "custom_fields", "created",
            "last_updated",
        )
        brief_fields = ("id", "url", "display", "description")


class TransceiverModeSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:transceivermode-detail")
    transceiver = TransceiverSerializer(nested=True)
    signal = ChoiceField(choices=SignalChoices)
    signal_summary = serializers.CharField(read_only=True)

    class Meta:
        model = models.TransceiverMode
        fields = (
            "id", "url", "display", "transceiver", "name", "signal", "signal_summary", "carrier_width",
            "description", "tags", "custom_fields", "created", "last_updated",
        )
        brief_fields = ("id", "url", "display", "name", "signal", "description")


class OduBlockSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:odublock-detail")
    device_type = DeviceTypeSerializer(nested=True, required=False, allow_null=True, default=None)
    module_type = ModuleTypeSerializer(nested=True, required=False, allow_null=True, default=None)
    kind = ChoiceField(choices=OduBlockKindChoices)
    client_signal = ChoiceField(choices=SignalChoices, required=False, allow_blank=True)
    line_interface_template = InterfaceTemplateSerializer(nested=True, required=False, allow_null=True, default=None)
    line_module_bay_template = ModuleBayTemplateSerializer(nested=True, required=False, allow_null=True, default=None)
    interface_templates = SerializedPKRelatedField(
        queryset=InterfaceTemplateSerializer.Meta.model.objects.all(), serializer=InterfaceTemplateSerializer,
        nested=True, many=True, required=False,
    )
    module_bay_templates = SerializedPKRelatedField(
        queryset=ModuleBayTemplateSerializer.Meta.model.objects.all(), serializer=ModuleBayTemplateSerializer,
        nested=True, many=True, required=False,
    )

    class Meta:
        model = models.OduBlock
        fields = (
            "id", "url", "display", "device_type", "module_type", "name", "kind", "line_interface_template",
            "line_module_bay_template", "client_signal", "interface_templates", "module_bay_templates",
            "description", "tags", "custom_fields", "created", "last_updated",
        )
        brief_fields = ("id", "url", "display", "name", "kind", "description")

    def validate(self, data):
        if data.get("kind") == OduBlockKindChoices.KIND_MUX and not data.get("client_signal") and not (
            self.instance and "client_signal" not in data  # an update that leaves it out keeps it
        ):
            data["client_signal"] = models.OduBlock.client_signal_of(data.get("interface_templates", ()))
        data = super().validate(data)
        instance = self.instance or models.OduBlock()
        fields = ("device_type", "module_type", "name", "kind", "line_interface_template", "line_module_bay_template",
                  "client_signal")
        probe = models.OduBlock(pk=instance.pk, **{f: data.get(f, getattr(instance, f, None)) for f in fields})
        probe.client_signal = probe.client_signal or ""
        interfaces = data.get("interface_templates", list(instance.interface_templates.all()) if instance.pk else [])
        bays = data.get("module_bay_templates", list(instance.module_bay_templates.all()) if instance.pk else [])
        try:
            probe.check_ports(list(interfaces), list(bays))
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.message_dict)
        return data


class OpticalSpectrumServiceSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:opticalspectrumservice-detail")
    a_front_port = FrontPortSerializer(nested=True)
    z_front_port = FrontPortSerializer(nested=True)
    route = serializers.ListField(
        child=serializers.ListField(child=serializers.IntegerField(), min_length=2, max_length=2),
        write_only=True, required=False,
        help_text="The crossings of a route from optical-spectrum-services/routes/: the service is written with "
                  "its cross-connects, checked again first (a re-route replaces its cross-connects).",
    )

    class Meta:
        model = models.OpticalSpectrumService
        fields = (
            "id", "url", "display", "name", "frequency_start", "frequency_end", "z_to_a_frequency_start",
            "z_to_a_frequency_end", "a_front_port", "a_position", "z_front_port", "z_position", "description",
            "tags", "custom_fields", "created", "last_updated", "route",
        )
        brief_fields = ("id", "url", "display", "name", "description")

    def validate(self, data):
        # NetBox validates by building the model, which has no `route`.
        route = data.pop("route", None)
        if self.instance is not None:
            self.instance.replacing_route = route is not None
        data = super().validate(data)
        if route is not None:
            data["route"] = route
        return data

    def _route(self, instance, crossings, replace):
        from django.db import transaction

        from .. import routing
        from ..spectrum_assignment import with_band

        request = routing.request_for(instance)
        with transaction.atomic():
            if replace:
                routing._drop_cross_connects(instance)
            route = with_band(routing.Network(exclude_service=instance.pk), request, [tuple(c) for c in crossings],
                              request.band, request.z_to_a)
            if route is None:
                raise serializers.ValidationError({"route": "The route no longer fits: something changed since it was offered."})
            routing._set_cross_connects(instance, route)

    def create(self, validated_data):
        from django.db import transaction

        crossings = validated_data.pop("route", None)
        with transaction.atomic():
            instance = super().create(validated_data)
            if crossings is not None:
                self._route(instance, crossings, replace=False)
        return instance

    def update(self, instance, validated_data):
        from django.db import transaction

        from .. import routing

        crossings = validated_data.pop("route", None)
        with transaction.atomic():
            if crossings is not None:
                routing._drop_cross_connects(instance)  # first: its new band is not lit through its old slots
            instance = super().update(instance, validated_data)
            if crossings is not None:
                self._route(instance, crossings, replace=False)
        return instance


class RouteRequestSerializer(serializers.Serializer):
    """
    What to route (docs/design/path-computation.md §9): the ends, a band (MHz) or only a width (MHz),
    constraints. Re-routing a service, what is not given is the service's.
    """

    a_front_port = serializers.PrimaryKeyRelatedField(queryset=FrontPort.objects.all(), required=False)
    a_position = serializers.IntegerField(min_value=1, required=False)
    z_front_port = serializers.PrimaryKeyRelatedField(queryset=FrontPort.objects.all(), required=False)
    z_position = serializers.IntegerField(min_value=1, required=False)
    frequency_start = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    frequency_end = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    z_to_a_frequency_start = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    z_to_a_frequency_end = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    width = serializers.IntegerField(min_value=1, required=False, allow_null=True,
                                     help_text="MHz, when no band is given: routes regardless of frequency.")
    k = serializers.IntegerField(min_value=1, max_value=20, required=False, allow_null=True)
    exclude_sites = serializers.PrimaryKeyRelatedField(queryset=Site.objects.all(), many=True, required=False)
    exclude_devices = serializers.PrimaryKeyRelatedField(queryset=Device.objects.all(), many=True, required=False)
    exclude_cables = serializers.PrimaryKeyRelatedField(queryset=Cable.objects.all(), many=True, required=False)
    waypoints = serializers.PrimaryKeyRelatedField(queryset=Site.objects.all(), many=True, required=False,
                                                   help_text="Sites to cross, in order.")

    def routing_request(self, service=None):
        from ..routing import Request, request_for

        d = self.validated_data
        base = request_for(service).__dict__ if service is not None else {}

        def band(start, end, default):
            if start in d or end in d:
                if d.get(start) is None and d.get(end) is None:
                    return None
                if d.get(start) is None or d.get(end) is None or d[start] >= d[end]:
                    raise serializers.ValidationError({end: "Give both ends of the band, the start below the end."})
                return (d[start], d[end])
            return default

        a2z = band("frequency_start", "frequency_end", base.get("band"))
        z2a = band("z_to_a_frequency_start", "z_to_a_frequency_end", base.get("z_to_a") if "frequency_start" not in d else None)
        if a2z is None and not d.get("width"):
            raise serializers.ValidationError({"width": "Give a band, or a width."})
        for field in ("a_front_port", "z_front_port"):
            if field not in d and service is None:
                raise serializers.ValidationError({field: "Required."})
        return Request(
            a_port=d["a_front_port"].pk if "a_front_port" in d else base["a_port"],
            z_port=d["z_front_port"].pk if "z_front_port" in d else base["z_port"],
            a_position=d.get("a_position", base.get("a_position", 1)),
            z_position=d.get("z_position", base.get("z_position", 1)),
            band=a2z, z_to_a=z2a if a2z is not None else None,
            width=d.get("width") if a2z is None else None, k=d.get("k"),
            exclude_sites=frozenset(x.pk for x in d.get("exclude_sites", ())),
            exclude_devices=frozenset(x.pk for x in d.get("exclude_devices", ())),
            exclude_cables=frozenset(x.pk for x in d.get("exclude_cables", ())),
            waypoints=tuple(x.pk for x in d.get("waypoints", ())),
            service=service.pk if service is not None else None,
        )


class CrossConnectSerializer(NetBoxModelSerializer):
    device = DeviceSerializer(nested=True, required=False, allow_null=True, default=None)
    module = ModuleSerializer(nested=True, required=False, allow_null=True, default=None)
    source_pin = DeviceOrModuleTypeOpticalPinSerializer(nested=True)
    target_pin = DeviceOrModuleTypeOpticalPinSerializer(nested=True)


class OpticalCrossConnectSerializer(CrossConnectSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:opticalcrossconnect-detail")
    spectrum_services = SerializedPKRelatedField(
        queryset=models.OpticalSpectrumService.objects.all(),
        serializer=OpticalSpectrumServiceSerializer,
        nested=True,
        many=True,
        help_text="The spectrum services that use it (at least one).",
    )

    class Meta:
        model = models.OpticalCrossConnect
        fields = (
            "id", "url", "display", "device", "module", "source_pin", "target_pin", "frequency_start",
            "frequency_end", "spectrum_services", "description", "tags", "custom_fields", "created", "last_updated",
        )
        brief_fields = ("id", "url", "display", "frequency_start", "frequency_end", "description")


class DigitalCrossConnectSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:digitalcrossconnect-detail")
    a_interface = InterfaceSerializer(nested=True)
    a_tributary_slots = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, default=list)
    z_interface = InterfaceSerializer(nested=True)
    z_tributary_slots = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, default=list)

    class Meta:
        model = models.DigitalCrossConnect
        fields = (
            "id", "url", "display", "a_interface", "a_tributary_slots", "z_interface", "z_tributary_slots",
            "description", "tags", "custom_fields", "created", "last_updated",
        )
        brief_fields = ("id", "url", "display", "description")


class OpticalTransportSignalSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:opticaltransportsignal-detail")
    spectrum_service = OpticalSpectrumServiceSerializer(nested=True)
    mode = TransceiverModeSerializer(nested=True)
    a_interface = InterfaceSerializer(nested=True)
    z_interface = InterfaceSerializer(nested=True)
    capacity = serializers.CharField(read_only=True)

    class Meta:
        model = models.OpticalTransportSignal
        fields = (
            "id", "url", "display", "name", "spectrum_service", "mode", "central_frequency",
            "z_to_a_central_frequency", "capacity",
            "a_interface", "z_interface", "description", "tags", "custom_fields", "created", "last_updated",
        )
        brief_fields = ("id", "url", "display", "name", "description")


class OpticalDigitalServiceSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:opticaldigitalservice-detail")
    a_interface = InterfaceSerializer(nested=True)
    z_interface = InterfaceSerializer(nested=True)
    signal = ChoiceField(choices=SignalChoices, required=False, allow_blank=True)
    # Worked out from the digital layer (the service's walk), never written.
    transport_signals = serializers.SerializerMethodField()

    class Meta:
        model = models.OpticalDigitalService
        fields = (
            "id", "url", "display", "name", "signal", "a_interface", "z_interface", "transport_signals",
            "description", "tags", "custom_fields", "created", "last_updated",
        )
        brief_fields = ("id", "url", "display", "name", "description")

    def validate(self, data):
        from ..digital import resolve_client_signal

        data = super().validate(data)
        a = data.get("a_interface", getattr(self.instance, "a_interface", None))
        z = data.get("z_interface", getattr(self.instance, "z_interface", None))
        if a is not None and z is not None:
            try:
                data["signal"] = resolve_client_signal(data.get("signal", getattr(self.instance, "signal", "")), a, z)
            except DjangoValidationError as error:
                raise serializers.ValidationError(error.message_dict) from error
        return data

    @extend_schema_field(OpticalTransportSignalSerializer(nested=True, many=True))
    def get_transport_signals(self, obj):
        return OpticalTransportSignalSerializer(
            obj.transport_signals, nested=True, many=True, context=self.context
        ).data


class OpticalLayoutSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:opticallayout-detail")
    device_type = DeviceTypeSerializer(nested=True, required=False, allow_null=True, default=None)
    module_type = ModuleTypeSerializer(nested=True, required=False, allow_null=True, default=None)

    class Meta:
        model = models.OpticalLayout
        fields = (
            "id", "url", "display", "device_type", "module_type", "positions", "tags", "custom_fields", "created",
            "last_updated",
        )
        brief_fields = ("id", "url", "display")


class SiteDiagramLayoutSerializer(NetBoxModelSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:sitediagramlayout-detail")
    # The view has no page of its own: its site diagram, with its scope and filters.
    display_url = serializers.SerializerMethodField(read_only=True)
    site = SiteSerializer(nested=True, required=False, allow_null=True, default=None)
    location = LocationSerializer(nested=True, required=False, allow_null=True, default=None)
    rack = RackSerializer(nested=True, required=False, allow_null=True, default=None)
    virtual_chassis = VirtualChassisSerializer(nested=True, required=False, allow_null=True, default=None)

    class Meta:
        model = models.SiteDiagramLayout
        fields = (
            "id", "url", "display_url", "display", "name", "site", "location", "rack", "virtual_chassis", "filters",
            "positions", "expanded", "tags", "custom_fields", "created", "last_updated",
        )
        brief_fields = ("id", "url", "display_url", "display", "name")

    def get_display_url(self, obj):
        request = self.context.get("request")
        url = obj.get_absolute_url()
        return request.build_absolute_uri(url) if request else url


class DeviceOrModuleOpticalPinSerializer(BaseModelSerializer):
    """Read only: the database keeps these rows."""

    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:deviceormoduleopticalpin-detail")
    device = DeviceSerializer(nested=True, read_only=True)
    module = ModuleSerializer(nested=True, read_only=True)
    pin = DeviceOrModuleTypeOpticalPinSerializer(nested=True, read_only=True)
    front_port = FrontPortSerializer(nested=True, read_only=True)
    rear_port = RearPortSerializer(nested=True, read_only=True)
    interface = InterfaceSerializer(nested=True, read_only=True)
    module_bay = ModuleBaySerializer(nested=True, read_only=True)
    direction = ChoiceField(choices=DirectionChoices, read_only=True)
    free_spectrum = serializers.SerializerMethodField(
        help_text="The spectrum still free on it, as [{start, end}] in MHz (null: unbounded)."
    )

    class Meta:
        model = models.DeviceOrModuleOpticalPin
        fields = (
            "id", "url", "display", "device", "module", "pin", "front_port", "rear_port", "interface", "position",
            "direction", "module_bay", "free_spectrum",
        )
        read_only_fields = fields
        brief_fields = ("id", "url", "display", "position", "direction")

    def get_free_spectrum(self, obj):
        from ..spectrum import free

        return [band.as_dict() for band in free(obj.pk)]


class SpectrumClaimSerializer(BaseModelSerializer):
    """Read only: the database keeps these rows."""

    url = serializers.HyperlinkedIdentityField(view_name="plugins-api:netbox_dwdm-api:spectrumclaim-detail")
    pin = DeviceOrModuleOpticalPinSerializer(nested=True, read_only=True)
    spectrum_service = OpticalSpectrumServiceSerializer(nested=True, read_only=True)

    class Meta:
        model = models.SpectrumClaim
        fields = (
            "id", "url", "display", "pin", "frequency_start", "frequency_end", "spectrum_service", "from_a", "root",
            "heading", "parent", "via_cable", "via_port_mapping", "via_link", "via_cross_connect", "via_module",
        )
        read_only_fields = fields
        brief_fields = ("id", "url", "display", "frequency_start", "frequency_end", "from_a")


class _ClientSignal:
    """An empty signal is the one client signal both ends have."""

    def validate(self, data):
        from ..digital import resolve_client_signal

        data = super().validate(data)
        try:
            data["signal"] = resolve_client_signal(data.get("signal"), data["a_interface"], data["z_interface"])
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.message_dict) from error
        return data


class DigitalRouteRequestSerializer(_ClientSignal, serializers.Serializer):
    """What to route for a digital service (docs/design/path-computation.md §8)."""

    a_interface = serializers.PrimaryKeyRelatedField(queryset=Interface.objects.all())
    z_interface = serializers.PrimaryKeyRelatedField(queryset=Interface.objects.all())
    signal = serializers.ChoiceField(choices=SignalChoices, required=False, allow_blank=True)
    k = serializers.IntegerField(min_value=1, max_value=20, required=False, allow_null=True)
    exclude_sites = serializers.PrimaryKeyRelatedField(queryset=Site.objects.all(), many=True, required=False)
    exclude_devices = serializers.PrimaryKeyRelatedField(queryset=Device.objects.all(), many=True, required=False)
    exclude_cables = serializers.PrimaryKeyRelatedField(queryset=Cable.objects.all(), many=True, required=False)


class DigitalRouteWriteSerializer(_ClientSignal, serializers.Serializer):
    """A plan from optical-digital-services/routes/, to write with the service's name."""

    name = serializers.CharField(max_length=100)
    description = serializers.CharField(max_length=200, required=False, allow_blank=True)
    a_interface = serializers.PrimaryKeyRelatedField(queryset=Interface.objects.all())
    z_interface = serializers.PrimaryKeyRelatedField(queryset=Interface.objects.all())
    signal = serializers.ChoiceField(choices=SignalChoices, required=False, allow_blank=True)
    plan = serializers.JSONField()

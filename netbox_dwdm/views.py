from decimal import Decimal, InvalidOperation

from dcim.choices import CableProfileChoices, CableTypeChoices
from dcim.models import DeviceType, ModuleType
from django.apps import apps
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views import View
from extras.ui.panels import CustomFieldsPanel, TagsPanel
from django.core.exceptions import PermissionDenied, ValidationError
from netbox.object_actions import (
    AddObject,
    BulkDelete,
    BulkEdit,
    BulkExport,
    BulkImport,
    CloneObject,
    DeleteObject,
    EditObject,
    ObjectAction,
)
from netbox.ui import actions, layout
from netbox.ui.panels import ObjectsTablePanel
from netbox.views import generic
from utilities.views import ConditionalLoginRequiredMixin, ViewTab, register_model_view

from . import diagram, filtersets, forms, models, panels, services, tables
from .network_map import network_map
from .trace import Tracer
from .trace import label as trace_label


def _this_object(context):
    return context["object"].pk


#
# Blocks
#


@register_model_view(models.OpticalBlock, "list", path="", detail=False)
class OpticalBlockListView(generic.ObjectListView):
    # The "Hardware type" column reads both foreign keys.
    queryset = models.OpticalBlock.objects.select_related("device_type", "module_type")
    table = tables.OpticalBlockTable
    filterset = filtersets.OpticalBlockFilterSet
    filterset_form = forms.OpticalBlockFilterForm


@register_model_view(models.OpticalBlock)
class OpticalBlockView(generic.ObjectView):
    queryset = models.OpticalBlock.objects.all()
    template_name = "generic/object.html"
    layout = layout.SimpleLayout(
        left_panels=[panels.OpticalBlockPanel()],
        right_panels=[CustomFieldsPanel(), TagsPanel()],
        bottom_panels=[
            ObjectsTablePanel(
                model="netbox_dwdm.DeviceOrModuleTypeOpticalPin",
                title="Pins",
                filters={"optical_block_id": _this_object},
                exclude_columns=["hardware_type", "optical_block"],
                actions=[actions.AddObject("netbox_dwdm.DeviceOrModuleTypeOpticalPin", url_params={
                    "device_type": lambda ctx: ctx["object"].device_type_id,
                    "module_type": lambda ctx: ctx["object"].module_type_id,
                    "optical_block": _this_object,
                })],
            ),
            ObjectsTablePanel(
                model="netbox_dwdm.InternalOpticalLink",
                title="Links",
                filters={"optical_block_id": _this_object},
                exclude_columns=["hardware_type"],
            ),
        ],
    )


@register_model_view(models.OpticalBlock, "add", detail=False)
@register_model_view(models.OpticalBlock, "edit")
class OpticalBlockEditView(generic.ObjectEditView):
    queryset = models.OpticalBlock.objects.all()
    form = forms.OpticalBlockForm


@register_model_view(models.OpticalBlock, "delete")
class OpticalBlockDeleteView(generic.ObjectDeleteView):
    queryset = models.OpticalBlock.objects.all()


@register_model_view(models.OpticalBlock, "bulk_import", path="import", detail=False)
class OpticalBlockBulkImportView(generic.BulkImportView):
    queryset = models.OpticalBlock.objects.all()
    model_form = forms.OpticalBlockImportForm


@register_model_view(models.OpticalBlock, "bulk_edit", path="edit", detail=False)
class OpticalBlockBulkEditView(generic.BulkEditView):
    queryset = models.OpticalBlock.objects.all()
    filterset = filtersets.OpticalBlockFilterSet
    table = tables.OpticalBlockTable
    form = forms.OpticalBlockBulkEditForm


@register_model_view(models.OpticalBlock, "bulk_delete", path="delete", detail=False)
class OpticalBlockBulkDeleteView(generic.BulkDeleteView):
    queryset = models.OpticalBlock.objects.all()
    filterset = filtersets.OpticalBlockFilterSet
    table = tables.OpticalBlockTable


#
# Pins
#


@register_model_view(models.DeviceOrModuleTypeOpticalPin, "list", path="", detail=False)
class DeviceOrModuleTypeOpticalPinListView(generic.ObjectListView):
    # The "Hardware type" column and the pin names ("BLOCK.PIN") read these.
    queryset = models.DeviceOrModuleTypeOpticalPin.objects.select_related("device_type", "module_type", "optical_block")
    table = tables.DeviceOrModuleTypeOpticalPinTable
    filterset = filtersets.DeviceOrModuleTypeOpticalPinFilterSet
    filterset_form = forms.DeviceOrModuleTypeOpticalPinFilterForm


@register_model_view(models.DeviceOrModuleTypeOpticalPin)
class DeviceOrModuleTypeOpticalPinView(generic.ObjectView):
    queryset = models.DeviceOrModuleTypeOpticalPin.objects.all()
    template_name = "generic/object.html"
    layout = layout.SimpleLayout(
        left_panels=[panels.DeviceOrModuleTypeOpticalPinPanel(), panels.DeviceOrModuleTypeOpticalPinSignalPanel()],
        right_panels=[panels.DeviceOrModuleTypeOpticalPinSurfacePanel(), CustomFieldsPanel(), TagsPanel()],
        bottom_panels=[
            ObjectsTablePanel(
                model="netbox_dwdm.InternalOpticalLink",
                title="Links",
                filters={"pin_id": _this_object},
                exclude_columns=["hardware_type"],
            ),
        ],
    )


@register_model_view(models.DeviceOrModuleTypeOpticalPin, "add", detail=False)
@register_model_view(models.DeviceOrModuleTypeOpticalPin, "edit")
class DeviceOrModuleTypeOpticalPinEditView(generic.ObjectEditView):
    queryset = models.DeviceOrModuleTypeOpticalPin.objects.all()
    form = forms.DeviceOrModuleTypeOpticalPinForm


@register_model_view(models.DeviceOrModuleTypeOpticalPin, "delete")
class DeviceOrModuleTypeOpticalPinDeleteView(generic.ObjectDeleteView):
    queryset = models.DeviceOrModuleTypeOpticalPin.objects.all()


@register_model_view(models.DeviceOrModuleTypeOpticalPin, "bulk_import", path="import", detail=False)
class DeviceOrModuleTypeOpticalPinBulkImportView(generic.BulkImportView):
    queryset = models.DeviceOrModuleTypeOpticalPin.objects.all()
    model_form = forms.DeviceOrModuleTypeOpticalPinImportForm


@register_model_view(models.DeviceOrModuleTypeOpticalPin, "bulk_edit", path="edit", detail=False)
class DeviceOrModuleTypeOpticalPinBulkEditView(generic.BulkEditView):
    queryset = models.DeviceOrModuleTypeOpticalPin.objects.all()
    filterset = filtersets.DeviceOrModuleTypeOpticalPinFilterSet
    table = tables.DeviceOrModuleTypeOpticalPinTable
    form = forms.DeviceOrModuleTypeOpticalPinBulkEditForm


@register_model_view(models.DeviceOrModuleTypeOpticalPin, "bulk_delete", path="delete", detail=False)
class DeviceOrModuleTypeOpticalPinBulkDeleteView(generic.BulkDeleteView):
    queryset = models.DeviceOrModuleTypeOpticalPin.objects.all()
    filterset = filtersets.DeviceOrModuleTypeOpticalPinFilterSet
    table = tables.DeviceOrModuleTypeOpticalPinTable


#
# Internal links
#


@register_model_view(models.InternalOpticalLink, "list", path="", detail=False)
class InternalOpticalLinkListView(generic.ObjectListView):
    # The "Hardware type" column and the pin names ("BLOCK.PIN") read these.
    queryset = models.InternalOpticalLink.objects.select_related(
        "source_pin__device_type", "source_pin__module_type", "source_pin__optical_block",
        "target_pin__optical_block",
    )
    table = tables.InternalOpticalLinkTable
    filterset = filtersets.InternalOpticalLinkFilterSet
    filterset_form = forms.InternalOpticalLinkFilterForm


@register_model_view(models.InternalOpticalLink)
class InternalOpticalLinkView(generic.ObjectView):
    queryset = models.InternalOpticalLink.objects.all()
    template_name = "generic/object.html"
    layout = layout.SimpleLayout(
        left_panels=[panels.InternalOpticalLinkPanel()],
        right_panels=[CustomFieldsPanel(), TagsPanel()],
    )


@register_model_view(models.InternalOpticalLink, "add", detail=False)
@register_model_view(models.InternalOpticalLink, "edit")
class InternalOpticalLinkEditView(generic.ObjectEditView):
    queryset = models.InternalOpticalLink.objects.all()
    form = forms.InternalOpticalLinkForm


@register_model_view(models.InternalOpticalLink, "delete")
class InternalOpticalLinkDeleteView(generic.ObjectDeleteView):
    queryset = models.InternalOpticalLink.objects.all()


@register_model_view(models.InternalOpticalLink, "bulk_import", path="import", detail=False)
class InternalOpticalLinkBulkImportView(generic.BulkImportView):
    queryset = models.InternalOpticalLink.objects.all()
    model_form = forms.InternalOpticalLinkImportForm


@register_model_view(models.InternalOpticalLink, "bulk_edit", path="edit", detail=False)
class InternalOpticalLinkBulkEditView(generic.BulkEditView):
    queryset = models.InternalOpticalLink.objects.all()
    filterset = filtersets.InternalOpticalLinkFilterSet
    table = tables.InternalOpticalLinkTable
    form = forms.InternalOpticalLinkBulkEditForm


@register_model_view(models.InternalOpticalLink, "bulk_delete", path="delete", detail=False)
class InternalOpticalLinkBulkDeleteView(generic.BulkDeleteView):
    queryset = models.InternalOpticalLink.objects.all()
    filterset = filtersets.InternalOpticalLinkFilterSet
    table = tables.InternalOpticalLinkTable


#
# Transceivers, their modes, ODU blocks: the digital layer (docs/design/digital-layer.md)
#


def _crud(model, form, table, filterset, import_form, bulk_edit_form, queryset=None):
    """The add/edit, delete, import, bulk edit and bulk delete views of a model, as NetBox registers them."""
    name = model.__name__
    queryset = queryset if queryset is not None else model.objects.all()
    edit = type(f"{name}EditView", (generic.ObjectEditView,), {"queryset": queryset, "form": form})
    register_model_view(model, "add", detail=False)(edit)
    register_model_view(model, "edit")(edit)
    register_model_view(model, "delete")(type(f"{name}DeleteView", (generic.ObjectDeleteView,), {"queryset": queryset}))
    register_model_view(model, "bulk_import", path="import", detail=False)(
        type(f"{name}BulkImportView", (generic.BulkImportView,), {"queryset": queryset, "model_form": import_form})
    )
    register_model_view(model, "bulk_edit", path="edit", detail=False)(type(
        f"{name}BulkEditView", (generic.BulkEditView,),
        {"queryset": queryset, "filterset": filterset, "table": table, "form": bulk_edit_form},
    ))
    register_model_view(model, "bulk_delete", path="delete", detail=False)(type(
        f"{name}BulkDeleteView", (generic.BulkDeleteView,), {"queryset": queryset, "filterset": filterset, "table": table}
    ))


@register_model_view(models.Transceiver, "list", path="", detail=False)
class TransceiverListView(generic.ObjectListView):
    queryset = models.Transceiver.objects.select_related(
        "interface_template__device_type", "interface_template__module_type"
    ).prefetch_related("modes")
    table = tables.TransceiverTable
    filterset = filtersets.TransceiverFilterSet
    filterset_form = forms.TransceiverFilterForm


@register_model_view(models.Transceiver)
class TransceiverView(generic.ObjectView):
    queryset = models.Transceiver.objects.all()
    template_name = "generic/object.html"
    layout = layout.SimpleLayout(
        left_panels=[panels.TransceiverPanel()],
        right_panels=[CustomFieldsPanel(), TagsPanel()],
        bottom_panels=[
            ObjectsTablePanel(
                model="netbox_dwdm.TransceiverMode",
                title="Modes",
                filters={"transceiver_id": _this_object},
                exclude_columns=["transceiver"],
                actions=[actions.AddObject("netbox_dwdm.TransceiverMode", url_params={"transceiver": _this_object})],
            ),
        ],
    )


_crud(models.Transceiver, forms.TransceiverForm, tables.TransceiverTable, filtersets.TransceiverFilterSet,
      forms.TransceiverImportForm, forms.TransceiverBulkEditForm)


@register_model_view(models.TransceiverMode, "list", path="", detail=False)
class TransceiverModeListView(generic.ObjectListView):
    queryset = models.TransceiverMode.objects.select_related(
        "transceiver__interface_template__device_type", "transceiver__interface_template__module_type"
    )
    table = tables.TransceiverModeTable
    filterset = filtersets.TransceiverModeFilterSet
    filterset_form = forms.TransceiverModeFilterForm


@register_model_view(models.TransceiverMode)
class TransceiverModeView(generic.ObjectView):
    queryset = models.TransceiverMode.objects.all()
    template_name = "generic/object.html"
    layout = layout.SimpleLayout(
        left_panels=[panels.TransceiverModePanel()],
        right_panels=[CustomFieldsPanel(), TagsPanel()],
    )


_crud(models.TransceiverMode, forms.TransceiverModeForm, tables.TransceiverModeTable,
      filtersets.TransceiverModeFilterSet, forms.TransceiverModeImportForm, forms.TransceiverModeBulkEditForm)


@register_model_view(models.OduBlock, "list", path="", detail=False)
class OduBlockListView(generic.ObjectListView):
    queryset = models.OduBlock.objects.select_related(
        "device_type", "module_type", "line_interface_template", "line_module_bay_template"
    ).prefetch_related("interface_templates", "module_bay_templates")
    table = tables.OduBlockTable
    filterset = filtersets.OduBlockFilterSet
    filterset_form = forms.OduBlockFilterForm


@register_model_view(models.OduBlock)
class OduBlockView(generic.ObjectView):
    queryset = models.OduBlock.objects.all()
    template_name = "generic/object.html"
    layout = layout.SimpleLayout(
        left_panels=[panels.OduBlockPanel()],
        right_panels=[panels.OduPortsPanel(), CustomFieldsPanel(), TagsPanel()],
    )


_crud(models.OduBlock, forms.OduBlockForm, tables.OduBlockTable, filtersets.OduBlockFilterSet,
      forms.OduBlockImportForm, forms.OduBlockBulkEditForm)


#
# The "Optical Internals" tab on device types and module types: the whole description in one place
#


def _optical_internals_tab_layout(hardware_type_field):
    """
    Blocks, pins, links, front ports, transceivers and ODU blocks of the device type or module type
    being viewed.
    """
    this_type = {f"{hardware_type_field}_id": _this_object}
    add_here = {hardware_type_field: _this_object}

    def table(model, title, **kwargs):
        return ObjectsTablePanel(
            model=f"netbox_dwdm.{model}",
            title=title,
            filters=this_type,
            exclude_columns=["hardware_type"],
            **kwargs,
        )

    # The diagram first, across the page; then the same objects as tables.
    return layout.Layout(
        layout.Row(layout.Column(panels.OpticalDiagramPanel(hardware_type_field))),
        layout.Row(
            layout.Column(
                table("OpticalBlock", "Blocks", actions=[actions.AddObject("netbox_dwdm.OpticalBlock", url_params=add_here)]),
            ),
            layout.Column(
                panels.PortsPanel(hardware_type_field),
            ),
        ),
        layout.Row(
            layout.Column(
                ObjectsTablePanel(
                    model="netbox_dwdm.Transceiver", title="Transceivers", filters=this_type,
                    exclude_columns=["hardware_type"],
                    actions=[actions.AddObject("netbox_dwdm.Transceiver", url_params=add_here)],
                ),
            ),
            layout.Column(
                table("OduBlock", "ODU muxes and switches", actions=[
                    actions.AddObject("netbox_dwdm.OduBlock", url_params=add_here),
                ]),
            ),
        ),
        layout.Row(
            layout.Column(
                table("DeviceOrModuleTypeOpticalPin", "Pins", actions=[actions.AddObject("netbox_dwdm.DeviceOrModuleTypeOpticalPin", url_params=add_here)]),
                table("InternalOpticalLink", "Internal links", actions=[
                    actions.AddObject("netbox_dwdm.InternalOpticalLink", url_params=add_here),
                ]),
            ),
        ),
    )


def _optical_internals_tab(hardware_type_field):
    return ViewTab(
        label="Optical Internals",
        badge=lambda obj: (
            models.OpticalBlock.objects.filter(**{hardware_type_field: obj}).count()
            + models.OduBlock.objects.filter(**{hardware_type_field: obj}).count()
            + models.Transceiver.objects.filter(**{f"interface_template__{hardware_type_field}": obj}).count()
        ),
        permission="netbox_dwdm.view_opticalblock",
        weight=1500,
    )


@register_model_view(DeviceType, "optical_internals", path="optical-internals")
class DeviceTypeOpticalInternalsView(generic.ObjectView):
    queryset = DeviceType.objects.all()
    template_name = "generic/object.html"
    tab = _optical_internals_tab("device_type")
    layout = _optical_internals_tab_layout("device_type")


@register_model_view(ModuleType, "optical_internals", path="optical-internals")
class ModuleTypeOpticalInternalsView(generic.ObjectView):
    queryset = ModuleType.objects.all()
    template_name = "generic/object.html"
    tab = _optical_internals_tab("module_type")
    layout = _optical_internals_tab_layout("module_type")


#
# Optical cross-connects
#


@register_model_view(models.DeviceOrModuleOpticalPin, "list", path="", detail=False)
class DeviceOrModuleOpticalPinListView(generic.ObjectListView):
    """Kept by the database (docs/design/spectrum-claims.md §3.1): listed and shown, never edited."""

    queryset = models.DeviceOrModuleOpticalPin.objects.select_related(
        "device", "module__module_bay", "module__device", "pin__optical_block", "front_port", "rear_port", "interface",
        "module_bay",
    )
    table = tables.DeviceOrModuleOpticalPinTable
    filterset = filtersets.DeviceOrModuleOpticalPinFilterSet
    actions = (BulkExport,)


@register_model_view(models.DeviceOrModuleOpticalPin)
class DeviceOrModuleOpticalPinView(generic.ObjectView):
    queryset = models.DeviceOrModuleOpticalPin.objects.all()
    template_name = "generic/object.html"
    layout = layout.SimpleLayout(
        left_panels=[panels.DeviceOrModuleOpticalPinPanel()],
        right_panels=[panels.SpectrumPanel()],
    )


@register_model_view(models.OpticalCrossConnect, "list", path="", detail=False)
class OpticalCrossConnectListView(generic.ObjectListView):
    # The unit and block columns read these.
    queryset = models.OpticalCrossConnect.objects.select_related(
        "device", "module__module_bay", "module__device", "source_pin__optical_block", "target_pin__optical_block"
    )
    table = tables.OpticalCrossConnectTable
    filterset = filtersets.OpticalCrossConnectFilterSet
    filterset_form = forms.OpticalCrossConnectFilterForm


@register_model_view(models.OpticalCrossConnect)
class OpticalCrossConnectView(generic.ObjectView):
    queryset = models.OpticalCrossConnect.objects.all()
    template_name = "generic/object.html"
    layout = layout.SimpleLayout(
        left_panels=[panels.OpticalCrossConnectPanel()],
        right_panels=[CustomFieldsPanel(), TagsPanel()],
        bottom_panels=[
            ObjectsTablePanel(
                model="netbox_dwdm.OpticalSpectrumService",
                title="Spectrum services",
                filters={"cross_connect_id": _this_object},
            ),
        ],
    )


@register_model_view(models.OpticalCrossConnect, "add", detail=False)
@register_model_view(models.OpticalCrossConnect, "edit")
class OpticalCrossConnectEditView(generic.ObjectEditView):
    queryset = models.OpticalCrossConnect.objects.all()
    form = forms.OpticalCrossConnectForm


@register_model_view(models.OpticalCrossConnect, "delete")
class OpticalCrossConnectDeleteView(generic.ObjectDeleteView):
    queryset = models.OpticalCrossConnect.objects.all()


@register_model_view(models.OpticalCrossConnect, "bulk_import", path="import", detail=False)
class OpticalCrossConnectBulkImportView(generic.BulkImportView):
    queryset = models.OpticalCrossConnect.objects.all()
    model_form = forms.OpticalCrossConnectImportForm


@register_model_view(models.OpticalCrossConnect, "bulk_edit", path="edit", detail=False)
class OpticalCrossConnectBulkEditView(generic.BulkEditView):
    queryset = models.OpticalCrossConnect.objects.all()
    filterset = filtersets.OpticalCrossConnectFilterSet
    table = tables.OpticalCrossConnectTable
    form = forms.OpticalCrossConnectBulkEditForm


@register_model_view(models.OpticalCrossConnect, "bulk_delete", path="delete", detail=False)
class OpticalCrossConnectBulkDeleteView(generic.BulkDeleteView):
    queryset = models.OpticalCrossConnect.objects.all()
    filterset = filtersets.OpticalCrossConnectFilterSet
    table = tables.OpticalCrossConnectTable


#
# Digital cross-connects
#


@register_model_view(models.DigitalCrossConnect, "list", path="", detail=False)
class DigitalCrossConnectListView(generic.ObjectListView):
    queryset = models.DigitalCrossConnect.objects.select_related("a_interface__device", "z_interface__device")
    table = tables.DigitalCrossConnectTable
    filterset = filtersets.DigitalCrossConnectFilterSet
    filterset_form = forms.DigitalCrossConnectFilterForm


@register_model_view(models.DigitalCrossConnect)
class DigitalCrossConnectView(generic.ObjectView):
    queryset = models.DigitalCrossConnect.objects.all()
    template_name = "generic/object.html"
    layout = layout.SimpleLayout(
        left_panels=[panels.DigitalCrossConnectPanel()],
        right_panels=[CustomFieldsPanel(), TagsPanel()],
    )


@register_model_view(models.DigitalCrossConnect, "add", detail=False)
@register_model_view(models.DigitalCrossConnect, "edit")
class DigitalCrossConnectEditView(generic.ObjectEditView):
    queryset = models.DigitalCrossConnect.objects.all()
    form = forms.DigitalCrossConnectForm


@register_model_view(models.DigitalCrossConnect, "delete")
class DigitalCrossConnectDeleteView(generic.ObjectDeleteView):
    queryset = models.DigitalCrossConnect.objects.all()


@register_model_view(models.DigitalCrossConnect, "bulk_import", path="import", detail=False)
class DigitalCrossConnectBulkImportView(generic.BulkImportView):
    queryset = models.DigitalCrossConnect.objects.all()
    model_form = forms.DigitalCrossConnectImportForm


@register_model_view(models.DigitalCrossConnect, "bulk_edit", path="edit", detail=False)
class DigitalCrossConnectBulkEditView(generic.BulkEditView):
    queryset = models.DigitalCrossConnect.objects.all()
    filterset = filtersets.DigitalCrossConnectFilterSet
    table = tables.DigitalCrossConnectTable
    form = forms.DigitalCrossConnectBulkEditForm


@register_model_view(models.DigitalCrossConnect, "bulk_delete", path="delete", detail=False)
class DigitalCrossConnectBulkDeleteView(generic.BulkDeleteView):
    queryset = models.DigitalCrossConnect.objects.all()
    filterset = filtersets.DigitalCrossConnectFilterSet
    table = tables.DigitalCrossConnectTable


#
# Spectrum services
#


class FindRoute(ObjectAction):
    """A new spectrum service, routed: the route finder (docs/design/path-computation.md §9)."""

    name = "route"
    label = "Find a route"
    permissions_required = {"add"}
    template_name = "netbox_dwdm/buttons/route.html"


class Reroute(ObjectAction):
    """The same service on another route, band or ends."""

    name = "reroute"
    label = "Re-route"
    permissions_required = {"change"}
    url_kwargs = ["pk"]
    template_name = "netbox_dwdm/buttons/route.html"


@register_model_view(models.OpticalSpectrumService, "list", path="", detail=False)
class OpticalSpectrumServiceListView(generic.ObjectListView):
    queryset = models.OpticalSpectrumService.objects.select_related("a_front_port__device", "z_front_port__device")
    table = tables.OpticalSpectrumServiceTable
    filterset = filtersets.OpticalSpectrumServiceFilterSet
    filterset_form = forms.OpticalSpectrumServiceFilterForm
    actions = (FindRoute, AddObject, BulkImport, BulkExport, BulkEdit, BulkDelete)


@register_model_view(models.OpticalSpectrumService)
class OpticalSpectrumServiceView(generic.ObjectView):
    queryset = models.OpticalSpectrumService.objects.all()
    template_name = "generic/object.html"
    actions = (Reroute, CloneObject, EditObject, DeleteObject)
    layout = layout.SimpleLayout(
        left_panels=[panels.OpticalSpectrumServicePanel()],
        right_panels=[panels.ServiceStatePanel(), CustomFieldsPanel(), TagsPanel()],
        bottom_panels=[
            ObjectsTablePanel(
                model="netbox_dwdm.OpticalTransportSignal",
                title="Transport signals",
                filters={"spectrum_service_id": _this_object},
            ),
            ObjectsTablePanel(
                model="netbox_dwdm.OpticalCrossConnect",
                title="Cross-connects",
                filters={"spectrum_service_id": _this_object},
            ),
        ],
    )


@register_model_view(models.OpticalSpectrumService, "add", detail=False)
@register_model_view(models.OpticalSpectrumService, "edit")
class OpticalSpectrumServiceEditView(generic.ObjectEditView):
    queryset = models.OpticalSpectrumService.objects.all()
    form = forms.OpticalSpectrumServiceForm


@register_model_view(models.OpticalSpectrumService, "delete")
class OpticalSpectrumServiceDeleteView(generic.ObjectDeleteView):
    queryset = models.OpticalSpectrumService.objects.all()


@register_model_view(models.OpticalSpectrumService, "route", path="route", detail=False)
@register_model_view(models.OpticalSpectrumService, "reroute", path="reroute")
class OpticalSpectrumServiceRouteView(ConditionalLoginRequiredMixin, View):
    """
    The route finder (docs/design/path-computation.md §9): what to route, then the candidates;
    choosing one (and its band, when only a width was given) writes the service and its
    cross-connects in one transaction, checked again first. Re-routing a service, the candidates
    come from a savepoint where it has none of its cross-connects (decision 18).
    """

    template_name = "netbox_dwdm/route_finder.html"

    def _service(self, request, pk):
        if pk is None:
            if not (request.user.has_perm("netbox_dwdm.add_opticalspectrumservice")
                    and request.user.has_perm("netbox_dwdm.add_opticalcrossconnect")):
                raise PermissionDenied
            return None
        service = get_object_or_404(
            models.OpticalSpectrumService.objects.restrict(request.user, "change"), pk=pk
        )
        if not all(request.user.has_perm(f"netbox_dwdm.{p}_opticalcrossconnect") for p in ("add", "change", "delete")):
            raise PermissionDenied
        return service

    def _initial(self, service):
        if service is None:
            return {}
        band_z = service.band_z_to_a if service.z_to_a_frequency_start is not None else (None, None)
        return {
            "a_device": service.a_front_port.device_id, "a_front_port": service.a_front_port_id,
            "a_position": service.a_position,
            "z_device": service.z_front_port.device_id, "z_front_port": service.z_front_port_id,
            "z_position": service.z_position,
            "frequency_start": service.frequency_start, "frequency_end": service.frequency_end,
            "z_to_a_frequency_start": band_z[0], "z_to_a_frequency_end": band_z[1],
        }

    def _candidates(self, service, req):
        from . import routing

        import json

        found = routing.reroute_candidates(service, req) if service is not None else routing.routes(req)
        return [
            {**routing.describe(r), "index": i, "choice": json.dumps({"index": i, "crossings": r.crossings}),
             "diagram_url": f"{reverse('plugins:netbox_dwdm:site_diagram')}?site={r.sites[0]}&route={routing.route_token(req, r)}"}
            for i, r in enumerate(found)
        ]

    def _render(self, request, service, form, candidates=None):
        return render(request, self.template_name, {
            "object": service, "form": form, "candidates": candidates, "searched": candidates is not None,
            "return_url": service.get_absolute_url() if service else reverse("plugins:netbox_dwdm:opticalspectrumservice_list"),
        })

    def get(self, request, pk=None):
        service = self._service(request, pk)
        return self._render(request, service, forms.RouteForm(initial=self._initial(service), service=service))

    def post(self, request, pk=None):
        import json

        from django.contrib import messages
        from django.db import DatabaseError
        from django.shortcuts import redirect

        from . import routing
        from .middleware import refusal
        from .units import thz_to_mhz

        service = self._service(request, pk)
        form = forms.RouteForm(request.POST, service=service)
        if not form.is_valid():
            return self._render(request, service, form)
        req = form.routing_request()
        if "choose" not in request.POST:
            return self._render(request, service, form, self._candidates(service, req))
        try:
            choice = json.loads(request.POST["choose"])
            crossings = [(int(a), int(b)) for a, b in choice["crossings"]]
        except (ValueError, KeyError, TypeError):
            return self._render(request, service, form, self._candidates(service, req))
        if req.band is None:
            # Only a width was asked: the band chosen on the candidate.
            try:
                start = thz_to_mhz(Decimal(request.POST.get(f"band_start_{choice.get('index')}")))
                band = (start, start + req.width)
            except (TypeError, ValueError, ArithmeticError, InvalidOperation):
                messages.error(request, "Give the start of the band, in THz, inside the free spectrum.")
                return self._render(request, service, form, self._candidates(service, req))
            req = routing.Request(**{**req.__dict__, "band": band, "width": None})
        try:
            if service is None:
                d = form.cleaned_data
                written = routing.create_with(req, crossings, name=d["name"], description=d.get("description") or "")
            else:
                written = routing.reroute_with(service, req, crossings)
        except routing.RouteGone as error:
            messages.error(request, str(error))
            return self._render(request, service, form, self._candidates(service, req))
        except DatabaseError as error:
            sentence = refusal(error)
            if sentence is None:
                raise
            messages.error(request, sentence)
            return self._render(request, service, form, self._candidates(service, req))
        except ValidationError as error:
            messages.error(request, "; ".join(error.messages))
            return self._render(request, service, form, self._candidates(service, req))
        messages.success(request, f"{written} is on its route.")
        return redirect(written.get_absolute_url())


@register_model_view(models.OpticalSpectrumService, "bulk_import", path="import", detail=False)
class OpticalSpectrumServiceBulkImportView(generic.BulkImportView):
    queryset = models.OpticalSpectrumService.objects.all()
    model_form = forms.OpticalSpectrumServiceImportForm


@register_model_view(models.OpticalSpectrumService, "bulk_edit", path="edit", detail=False)
class OpticalSpectrumServiceBulkEditView(generic.BulkEditView):
    queryset = models.OpticalSpectrumService.objects.all()
    filterset = filtersets.OpticalSpectrumServiceFilterSet
    table = tables.OpticalSpectrumServiceTable
    form = forms.OpticalSpectrumServiceBulkEditForm


@register_model_view(models.OpticalSpectrumService, "bulk_delete", path="delete", detail=False)
class OpticalSpectrumServiceBulkDeleteView(generic.BulkDeleteView):
    queryset = models.OpticalSpectrumService.objects.all()
    filterset = filtersets.OpticalSpectrumServiceFilterSet
    table = tables.OpticalSpectrumServiceTable


#
# Transport signals
#


@register_model_view(models.OpticalTransportSignal, "list", path="", detail=False)
class OpticalTransportSignalListView(generic.ObjectListView):
    queryset = models.OpticalTransportSignal.objects.select_related(
        "spectrum_service", "mode", "a_interface__device", "z_interface__device"
    )
    table = tables.OpticalTransportSignalTable
    filterset = filtersets.OpticalTransportSignalFilterSet
    filterset_form = forms.OpticalTransportSignalFilterForm


@register_model_view(models.OpticalTransportSignal)
class OpticalTransportSignalView(generic.ObjectView):
    queryset = models.OpticalTransportSignal.objects.all()
    template_name = "generic/object.html"
    layout = layout.SimpleLayout(
        left_panels=[panels.OpticalTransportSignalPanel()],
        right_panels=[panels.ServiceStatePanel(), CustomFieldsPanel(), TagsPanel()],
        bottom_panels=[
            ObjectsTablePanel(
                model="netbox_dwdm.OpticalDigitalService",
                title="Digital services",
                filters={"transport_signal_id": _this_object},
            ),
        ],
    )


@register_model_view(models.OpticalTransportSignal, "add", detail=False)
@register_model_view(models.OpticalTransportSignal, "edit")
class OpticalTransportSignalEditView(generic.ObjectEditView):
    queryset = models.OpticalTransportSignal.objects.all()
    form = forms.OpticalTransportSignalForm


@register_model_view(models.OpticalTransportSignal, "delete")
class OpticalTransportSignalDeleteView(generic.ObjectDeleteView):
    queryset = models.OpticalTransportSignal.objects.all()


@register_model_view(models.OpticalTransportSignal, "bulk_import", path="import", detail=False)
class OpticalTransportSignalBulkImportView(generic.BulkImportView):
    queryset = models.OpticalTransportSignal.objects.all()
    model_form = forms.OpticalTransportSignalImportForm


@register_model_view(models.OpticalTransportSignal, "bulk_edit", path="edit", detail=False)
class OpticalTransportSignalBulkEditView(generic.BulkEditView):
    queryset = models.OpticalTransportSignal.objects.all()
    filterset = filtersets.OpticalTransportSignalFilterSet
    table = tables.OpticalTransportSignalTable
    form = forms.OpticalTransportSignalBulkEditForm


@register_model_view(models.OpticalTransportSignal, "bulk_delete", path="delete", detail=False)
class OpticalTransportSignalBulkDeleteView(generic.BulkDeleteView):
    queryset = models.OpticalTransportSignal.objects.all()
    filterset = filtersets.OpticalTransportSignalFilterSet
    table = tables.OpticalTransportSignalTable


#
# Digital services
#


@register_model_view(models.OpticalDigitalService, "list", path="", detail=False)
class OpticalDigitalServiceListView(generic.ObjectListView):
    queryset = models.OpticalDigitalService.objects.select_related("a_interface__device", "z_interface__device")
    table = tables.OpticalDigitalServiceTable
    filterset = filtersets.OpticalDigitalServiceFilterSet
    filterset_form = forms.OpticalDigitalServiceFilterForm
    actions = (FindRoute, AddObject, BulkImport, BulkExport, BulkEdit, BulkDelete)


@register_model_view(models.OpticalDigitalService, "route", path="route", detail=False)
class OpticalDigitalServiceRouteView(ConditionalLoginRequiredMixin, View):
    """
    Routing a digital service (docs/design/path-computation.md §8): the plans that carry it (an
    existing transport signal with room, or a new one with its spectrum service), each checked in a
    savepoint; choosing one writes everything in one transaction.
    """

    template_name = "netbox_dwdm/digital_route_finder.html"
    needs = ("add_opticaldigitalservice", "add_opticaltransportsignal", "add_opticalspectrumservice",
             "add_opticalcrossconnect", "add_digitalcrossconnect")

    def dispatch(self, request, *args, **kwargs):
        if not all(request.user.has_perm(f"netbox_dwdm.{p}") for p in self.needs):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def _render(self, request, form, plans=None):
        return render(request, self.template_name, {
            "form": form, "plans": plans, "searched": plans is not None,
            "return_url": reverse("plugins:netbox_dwdm:opticaldigitalservice_list"),
        })

    def _plans(self, form):
        import json

        from . import routing_digital

        d = form.cleaned_data
        found = routing_digital.candidates(d["a_interface"], d["z_interface"], d["signal"], k=d.get("k"), **form.constraints())
        return [{**routing_digital.describe(p), "choice": json.dumps(p.as_dict())} for p in found]

    def get(self, request):
        return self._render(request, forms.DigitalRouteForm())

    def post(self, request):
        import json

        from django.contrib import messages
        from django.db import DatabaseError
        from django.shortcuts import redirect

        from . import routing_digital
        from .middleware import refusal

        form = forms.DigitalRouteForm(request.POST)
        if not form.is_valid():
            return self._render(request, form)
        if "choose" not in request.POST:
            return self._render(request, form, self._plans(form))
        d = form.cleaned_data
        try:
            plan = routing_digital.Plan.from_dict(json.loads(request.POST["choose"]))
            service = routing_digital.write(plan, d["name"], d["signal"], d["a_interface"], d["z_interface"],
                                            description=d.get("description") or "")
        except (ValueError, KeyError, TypeError):
            return self._render(request, form, self._plans(form))
        except DatabaseError as error:
            if (sentence := refusal(error)) is None:
                raise
            messages.error(request, sentence)
            return self._render(request, form, self._plans(form))
        except ValidationError as error:
            messages.error(request, "; ".join(error.messages))
            return self._render(request, form, self._plans(form))
        except Exception as error:  # noqa: BLE001 — RouteGone
            from .routing import RouteGone

            if not isinstance(error, RouteGone):
                raise
            messages.error(request, str(error))
            return self._render(request, form, self._plans(form))
        messages.success(request, f"{service} is on its route.")
        return redirect(service.get_absolute_url())


@register_model_view(models.OpticalDigitalService)
class OpticalDigitalServiceView(generic.ObjectView):
    queryset = models.OpticalDigitalService.objects.all()
    template_name = "generic/object.html"
    layout = layout.SimpleLayout(
        left_panels=[panels.OpticalDigitalServicePanel()],
        right_panels=[panels.ServiceStatePanel(), CustomFieldsPanel(), TagsPanel()],
        bottom_panels=[
            ObjectsTablePanel(
                model="netbox_dwdm.OpticalTransportSignal",
                title="Transport signals",
                filters={"digital_service_id": _this_object},
            ),
        ],
    )


@register_model_view(models.OpticalDigitalService, "add", detail=False)
@register_model_view(models.OpticalDigitalService, "edit")
class OpticalDigitalServiceEditView(generic.ObjectEditView):
    queryset = models.OpticalDigitalService.objects.all()
    form = forms.OpticalDigitalServiceForm


@register_model_view(models.OpticalDigitalService, "delete")
class OpticalDigitalServiceDeleteView(generic.ObjectDeleteView):
    queryset = models.OpticalDigitalService.objects.all()


@register_model_view(models.OpticalDigitalService, "bulk_import", path="import", detail=False)
class OpticalDigitalServiceBulkImportView(generic.BulkImportView):
    queryset = models.OpticalDigitalService.objects.all()
    model_form = forms.OpticalDigitalServiceImportForm


@register_model_view(models.OpticalDigitalService, "bulk_edit", path="edit", detail=False)
class OpticalDigitalServiceBulkEditView(generic.BulkEditView):
    queryset = models.OpticalDigitalService.objects.all()
    filterset = filtersets.OpticalDigitalServiceFilterSet
    table = tables.OpticalDigitalServiceTable
    form = forms.OpticalDigitalServiceBulkEditForm


@register_model_view(models.OpticalDigitalService, "bulk_delete", path="delete", detail=False)
class OpticalDigitalServiceBulkDeleteView(generic.BulkDeleteView):
    queryset = models.OpticalDigitalService.objects.all()
    filterset = filtersets.OpticalDigitalServiceFilterSet
    table = tables.OpticalDigitalServiceTable


#
# Site diagram
#


class SiteDiagramView(ConditionalLoginRequiredMixin, View):
    """A block diagram of every unit in a site, location, rack or virtual chassis."""

    def get(self, request):
        # Bound, so the pickers show what the URL holds; the saved view, the one the page opens.
        data = request.GET.copy()
        view = diagram.saved_view(request.user, request.GET)
        data.setlist("view", [str(view.pk)] if view else [])
        form = forms.SiteDiagramForm(data)
        form.is_valid()
        return render(request, "netbox_dwdm/site_diagram.html", {
            "form": form,
            "config": _diagram_config(request, reverse("plugins:netbox_dwdm:site_diagram_data")),
        })


def _choice_groups(choices):
    """NetBox's grouped choices, for a menu: [{group, choices: [[value, label], ...]}]."""
    return [
        {"group": str(group), "choices": [[value, str(label)] for value, label in members]}
        for group, members in choices.CHOICES
    ]


def _diagram_config(request, data_url, saving=True):
    """What the site diagram's script needs: where its data is, the APIs it uses, what the user may do."""
    return {
        "data_url": data_url,
        "trace_url": reverse("plugins:netbox_dwdm:site_diagram_trace"),
        # Dragging between two pins of an ODU switch sets a cross-connect, where the user may.
        # Optical ones come with their spectrum service (docs/design/spectrum-claims.md).
        "digital_cross_connects_api": (
            reverse("plugins-api:netbox_dwdm-api:digitalcrossconnect-list")
            if request.user.has_perm("netbox_dwdm.add_digitalcrossconnect") else None
        ),
        # Cabling and modules are NetBox's own: the page uses NetBox's API and forms.
        "cables_api": reverse("dcim-api:cable-list"),
        # The types and profiles a cable's label offers, in NetBox's groups.
        "cable_types": _choice_groups(CableTypeChoices),
        "cable_profiles": _choice_groups(CableProfileChoices),
        "modules_api": reverse("dcim-api:module-list"),
        "module_add_url": reverse("dcim:module_add"),
        # The arrangement people save for the scope, for everyone.
        "layouts_api": reverse("plugins-api:netbox_dwdm-api:sitediagramlayout-list") if saving else None,
        # What a selected port or pin carries.
        "claims_api": (
            reverse("plugins-api:netbox_dwdm-api:spectrumclaim-list")
            if request.user.has_perm("netbox_dwdm.view_spectrumclaim") else None
        ),
        "can": {
            "add_layout": saving and request.user.has_perm("netbox_dwdm.add_sitediagramlayout"),
            "change_layout": saving and request.user.has_perm("netbox_dwdm.change_sitediagramlayout"),
            "delete_layout": saving and request.user.has_perm("netbox_dwdm.delete_sitediagramlayout"),
            "add_cable": request.user.has_perm("dcim.add_cable"),
            "change_cable": request.user.has_perm("dcim.change_cable"),
            "delete_cable": request.user.has_perm("dcim.delete_cable"),
            "add_module": request.user.has_perm("dcim.add_module"),
            "delete_module": request.user.has_perm("dcim.delete_module"),
        },
    }


class ServiceViewerView(ConditionalLoginRequiredMixin, View):
    """
    The devices and modules a service goes through, in the order it goes through them, drawn as
    the site diagram draws them, with the service lit up.
    """

    def get(self, request):
        form = forms.ServiceViewerForm(request.GET)
        form.is_valid()
        config = _diagram_config(request, reverse("plugins:netbox_dwdm:service_viewer_data"), saving=False)
        config["choose"] = "Choose a spectrum service, a transport signal or a digital service."
        return render(request, "netbox_dwdm/site_diagram.html", {
            "form": form, "config": config, "title": "Service viewer", "choose": "Choose a service",
        })


class ServiceViewerDataView(ConditionalLoginRequiredMixin, View):
    """The service viewer's devices, modules and cables for the service in the query string, as JSON."""

    def get(self, request):
        return JsonResponse(diagram.ServiceChainData(request.user, request.GET).build())


class NetworkMapView(ConditionalLoginRequiredMixin, View):
    """The sites with optical hardware on a map, the fibres between them, and the way of a service."""

    def get(self, request):
        form = forms.ServiceViewerForm(request.GET)
        form.is_valid()
        return render(request, "netbox_dwdm/network_map.html", {
            "form": form, "map": network_map(request.user, diagram.find_service(request.user, request.GET)),
        })


class SiteDiagramDataView(ConditionalLoginRequiredMixin, View):
    """The diagram's units, components and cabling for the scope in the query string, as JSON."""

    def get(self, request):
        return JsonResponse(diagram.DiagramData(request.user, request.GET).build())


class SiteDiagramTraceView(ConditionalLoginRequiredMixin, View):
    """
    What a pin of a unit (`unit=module:3&pin=12`) or a component
    (`component=dcim.frontport:12&position=1`) reaches, as JSON.
    """

    def get(self, request):
        tracer = Tracer(request.user)
        if token := request.GET.get("route"):
            from django.core import signing

            from .routing import route_trace

            try:
                result = route_trace(token)
            except signing.BadSignature:
                raise Http404
            if result is None:
                return JsonResponse({"error": "The route no longer fits."}, status=409)
            return JsonResponse({**result.as_dict(), "service": {
                "name": "A candidate route", "url": "", "kind": "route, not created", "state": "complete", "issues": [],
            }})
        service_name, _, service_pk = request.GET.get("service", "").partition(":")
        if service_name in services.STATE_OF and service_pk.isdigit():
            model = apps.get_model("netbox_dwdm", service_name)
            obj = get_object_or_404(model.objects.restrict(request.user, "view"), pk=service_pk)
            state = services.state_of(obj, request.user)
            return JsonResponse({
                **state.trace.as_dict(),
                "service": {
                    "name": str(obj), "url": obj.get_absolute_url(), "kind": model._meta.verbose_name,
                    "state": state.state, "issues": state.issues,
                },
            })
        unit = diagram.parse_unit(request.GET.get("unit"))
        if unit and request.GET.get("pin", "").isdigit():
            pin = models.DeviceOrModuleTypeOpticalPin.objects.restrict(request.user, "view").filter(pk=request.GET["pin"]).first()
            if pin is None or tracer.hardware(unit) is None or pin.pk not in tracer.hardware(unit).pins:
                raise Http404
            return JsonResponse(tracer.from_pin(unit, pin).as_dict())
        kind, _, pk = request.GET.get("component", "").rpartition(":")
        models_by_label = {trace_label(model): model for model in diagram.COMPONENT_MODELS}
        if kind in models_by_label and pk.isdigit():
            component = get_object_or_404(models_by_label[kind].objects.restrict(request.user, "view"), pk=pk)
            position = request.GET.get("position", "")
            result = tracer.from_component(component, int(position) if position.isdigit() else None)
            return JsonResponse(result.as_dict())
        return JsonResponse({"error": "Give unit and pin, or component."}, status=400)

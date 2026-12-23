from django.urls import include, path
from utilities.urls import get_model_urls

from . import views  # registers the model views too

urlpatterns = [
    path("map/", views.NetworkMapView.as_view(), name="network_map"),
    path("diagram/", views.SiteDiagramView.as_view(), name="site_diagram"),
    path("diagram/data/", views.SiteDiagramDataView.as_view(), name="site_diagram_data"),
    path("diagram/trace/", views.SiteDiagramTraceView.as_view(), name="site_diagram_trace"),
    path("service-viewer/", views.ServiceViewerView.as_view(), name="service_viewer"),
    path("service-viewer/data/", views.ServiceViewerDataView.as_view(), name="service_viewer_data"),
    path("optical-blocks/", include(get_model_urls("netbox_dwdm", "opticalblock", detail=False))),
    path("optical-blocks/<int:pk>/", include(get_model_urls("netbox_dwdm", "opticalblock"))),
    path("device-or-module-type-optical-pins/", include(get_model_urls("netbox_dwdm", "deviceormoduletypeopticalpin", detail=False))),
    path("device-or-module-type-optical-pins/<int:pk>/", include(get_model_urls("netbox_dwdm", "deviceormoduletypeopticalpin"))),
    path("internal-optical-links/", include(get_model_urls("netbox_dwdm", "internalopticallink", detail=False))),
    path("internal-optical-links/<int:pk>/", include(get_model_urls("netbox_dwdm", "internalopticallink"))),
    path("transceivers/", include(get_model_urls("netbox_dwdm", "transceiver", detail=False))),
    path("transceivers/<int:pk>/", include(get_model_urls("netbox_dwdm", "transceiver"))),
    path("odu-blocks/", include(get_model_urls("netbox_dwdm", "odublock", detail=False))),
    path("odu-blocks/<int:pk>/", include(get_model_urls("netbox_dwdm", "odublock"))),
    path("transceiver-modes/", include(get_model_urls("netbox_dwdm", "transceivermode", detail=False))),
    path("transceiver-modes/<int:pk>/", include(get_model_urls("netbox_dwdm", "transceivermode"))),
    path("device-or-module-optical-pins/", include(get_model_urls("netbox_dwdm", "deviceormoduleopticalpin", detail=False))),
    path("device-or-module-optical-pins/<int:pk>/", include(get_model_urls("netbox_dwdm", "deviceormoduleopticalpin"))),
    path("optical-cross-connects/", include(get_model_urls("netbox_dwdm", "opticalcrossconnect", detail=False))),
    path("optical-cross-connects/<int:pk>/", include(get_model_urls("netbox_dwdm", "opticalcrossconnect"))),
    path("digital-cross-connects/", include(get_model_urls("netbox_dwdm", "digitalcrossconnect", detail=False))),
    path("digital-cross-connects/<int:pk>/", include(get_model_urls("netbox_dwdm", "digitalcrossconnect"))),
    path("optical-spectrum-services/", include(get_model_urls("netbox_dwdm", "opticalspectrumservice", detail=False))),
    path("optical-spectrum-services/<int:pk>/", include(get_model_urls("netbox_dwdm", "opticalspectrumservice"))),
    path("optical-transport-signals/", include(get_model_urls("netbox_dwdm", "opticaltransportsignal", detail=False))),
    path("optical-transport-signals/<int:pk>/", include(get_model_urls("netbox_dwdm", "opticaltransportsignal"))),
    path("optical-digital-services/", include(get_model_urls("netbox_dwdm", "opticaldigitalservice", detail=False))),
    path("optical-digital-services/<int:pk>/", include(get_model_urls("netbox_dwdm", "opticaldigitalservice"))),
]

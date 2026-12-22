from netbox.api.routers import NetBoxRouter

from . import views

router = NetBoxRouter()
router.register("optical-blocks", views.OpticalBlockViewSet)
router.register("device-or-module-type-optical-pins", views.DeviceOrModuleTypeOpticalPinViewSet)
router.register("internal-optical-links", views.InternalOpticalLinkViewSet)
router.register("transceivers", views.TransceiverViewSet)
router.register("transceiver-modes", views.TransceiverModeViewSet)
router.register("odu-blocks", views.OduBlockViewSet)
router.register("device-or-module-optical-pins", views.DeviceOrModuleOpticalPinViewSet)
router.register("spectrum-claims", views.SpectrumClaimViewSet)
router.register("optical-cross-connects", views.OpticalCrossConnectViewSet)
router.register("digital-cross-connects", views.DigitalCrossConnectViewSet)
router.register("optical-spectrum-services", views.OpticalSpectrumServiceViewSet)
router.register("optical-transport-signals", views.OpticalTransportSignalViewSet)
router.register("optical-digital-services", views.OpticalDigitalServiceViewSet)
router.register("optical-layouts", views.OpticalLayoutViewSet)
router.register("site-diagram-layouts", views.SiteDiagramLayoutViewSet)

urlpatterns = router.urls

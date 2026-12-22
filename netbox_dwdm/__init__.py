from netbox.plugins import PluginConfig
from .version import __version__


class DWDMConfig(PluginConfig):
    name = 'netbox_dwdm'
    verbose_name = 'DWDM'
    description = 'Subsystem for tracking DWDM optical network objects'
    version = __version__
    author = 'Consortium GARR'
    base_url = 'dwdm'
    required_settings = []
    min_version = '4.7.0'
    max_version = '4.7.99'
    default_settings = {}
    middleware = ["netbox_dwdm.middleware.DatabaseRuleMiddleware"]

    def ready(self):
        super().ready()
        from django.db.models.signals import post_migrate

        from . import signals  # noqa: F401  (connects the receivers)

        post_migrate.connect(signals.copy_cable_profiles, sender=self, dispatch_uid="netbox_dwdm_cable_profiles")


config = DWDMConfig # noqa

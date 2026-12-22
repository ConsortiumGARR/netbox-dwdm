"""
Tells the database which template each component came from, when NetBox knows it: as it makes
the component, or as a module adopts it (see `installed.py`). And keeps the units of a type in
step with the type's pins.
"""

from dcim.models import FrontPort, Interface, ModuleBay, RearPort
from django.db import transaction
from django.db.models.signals import post_save, pre_delete, pre_save

from . import installed
from .models import DeviceOrModuleTypeOpticalPin


def component_saved(sender, instance, created, update_fields=None, raw=False, **kwargs):
    if raw:
        return
    adopted = not created and update_fields is not None and "module" in update_fields
    if created or adopted:
        installed.install(instance, sender)


def type_pin_saving(sender, instance, raw=False, **kwargs):
    instance._netbox_dwdm_moves = not raw and installed.placement_changed(instance)


def type_pin_saved(sender, instance, raw=False, **kwargs):
    # Only a change of where the pin is moves it: editing a description leaves the units alone.
    if getattr(instance, "_netbox_dwdm_moves", False):
        installed.sync(instance)


def type_pin_deleting(sender, instance, **kwargs):
    installed.unplace(instance)


for model in (FrontPort, RearPort, Interface, ModuleBay):
    post_save.connect(component_saved, sender=model, dispatch_uid=f"netbox_dwdm_installed_{model.__name__}")
pre_save.connect(type_pin_saving, sender=DeviceOrModuleTypeOpticalPin, dispatch_uid="netbox_dwdm_type_pin_saving")
post_save.connect(type_pin_saved, sender=DeviceOrModuleTypeOpticalPin, dispatch_uid="netbox_dwdm_type_pin_saved")
pre_delete.connect(type_pin_deleting, sender=DeviceOrModuleTypeOpticalPin, dispatch_uid="netbox_dwdm_type_pin_deleting")


def copy_cable_profiles(apps=None, **kwargs):
    """
    After `migrate`: copy NetBox's cable profiles (Python classes) to `CableProfileLaneCopy`, so
    the database can follow a profiled cable. Every profile NetBox knows, every connector and
    position each side declares, where `get_mapped_position` sends it. Not after
    `migrate netbox_dwdm zero` (uninstalling the plugin), whose state has no such table; `flush`
    sends no state.
    """
    if apps is not None:
        try:
            apps.get_model("netbox_dwdm", "CableProfileLaneCopy")
        except LookupError:
            return
    from dcim.choices import CableProfileChoices
    from dcim.models import Cable
    from utilities.choices import unpack_grouped_choices

    from .models import CableProfileLaneCopy

    rows = []
    for profile, _ in unpack_grouped_choices(CableProfileChoices.CHOICES):
        profile_class = Cable(profile=profile).profile_class
        if profile_class is None:
            continue
        instance = profile_class()
        for side, connectors in (("A", profile_class.a_connectors), ("B", profile_class.b_connectors)):
            for connector, positions in connectors.items():
                for position in range(1, positions + 1):
                    mapped = instance.get_mapped_position(side, connector, position)
                    if mapped:
                        rows.append(CableProfileLaneCopy(
                            profile=profile, side=side, connector=connector, position=position,
                            far_connector=mapped[0], far_position=mapped[1],
                        ))
    with transaction.atomic():
        CableProfileLaneCopy.objects.all().delete()
        CableProfileLaneCopy.objects.bulk_create(rows)

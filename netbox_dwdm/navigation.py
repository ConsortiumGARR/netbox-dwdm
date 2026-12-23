from netbox.plugins import PluginMenu, PluginMenuButton, PluginMenuItem


def _item(model_name, label):
    return PluginMenuItem(
        link=f"plugins:netbox_dwdm:{model_name}_list",
        link_text=label,
        permissions=[f"netbox_dwdm.view_{model_name}"],
        buttons=(
            PluginMenuButton(
                link=f"plugins:netbox_dwdm:{model_name}_add",
                title="Add",
                icon_class="mdi mdi-plus-thick",
                permissions=[f"netbox_dwdm.add_{model_name}"],
            ),
            PluginMenuButton(
                link=f"plugins:netbox_dwdm:{model_name}_bulk_import",
                title="Import",
                icon_class="mdi mdi-upload",
                permissions=[f"netbox_dwdm.add_{model_name}"],
            ),
        ),
    )


menu = PluginMenu(
    label="DWDM",
    icon_class="mdi mdi-sine-wave",
    groups=(
        (
            "Network",
            (
                PluginMenuItem(link="plugins:netbox_dwdm:network_map", link_text="Network map"),
                PluginMenuItem(link="plugins:netbox_dwdm:site_diagram", link_text="Site diagram"),
                _item("opticalcrossconnect", "Optical cross-connects"),
                _item("digitalcrossconnect", "Digital cross-connects"),
            ),
        ),
        (
            "Services",
            (
                _item("opticalspectrumservice", "Spectrum services"),
                _item("opticaltransportsignal", "Transport signals"),
                _item("opticaldigitalservice", "Digital services"),
                PluginMenuItem(link="plugins:netbox_dwdm:service_viewer", link_text="Service viewer"),
            ),
        ),
        (
            "Hardware description",
            (
                _item("opticalblock", "Blocks"),
                _item("deviceormoduletypeopticalpin", "Device/module type pins"),
                _item("internalopticallink", "Internal links"),
                _item("transceiver", "Transceivers"),
                _item("transceivermode", "Transceiver modes"),
                _item("odublock", "ODU muxes and switches"),
            ),
        ),
    ),
)

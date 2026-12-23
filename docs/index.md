# NetBox DWDM

[NetBox](https://github.com/netbox-community/netbox) models the physical and logical
network, but it has no native representation of a DWDM optical layer. This plugin adds
one:

- a description of the hardware: what each device type and module type can do with light and
  with OTN signals ([Describing hardware](hardware.md));
- the pins of every installed device and module, and the fibres of every port position, kept by
  the database;
- the cross-connects set on the WSS, OXC and ODU switches of installed devices and modules (an
  optical one belongs to the spectrum services that use it);
- services, stored by their ends; the database follows each spectrum service's light pin by pin
  and **refuses anything that would make two lights overlap in frequency on one fibre**, however
  the hardware is built ([Services](services.md), [Spectrum claims](models/spectrumclaim.md));
- path computation: routes and free spectrum for new and changed services, each checked against
  every light already there ([Path computation](routing.md));
- a map of the sites and the fibres between them ([Network map](map.md));
- a block diagram of a site, location, rack or virtual chassis, and of a service end to end, the
  devices in the order it goes through them ([Site diagram](diagram.md)).

!!! note
    The plugin is in early development (0.x): the data model may still change between minor
    releases.

## Installation

### 1. Virtual Environment

Activate the Python virtual environment used by NetBox (typically located at
`/opt/netbox/venv/`):

```bash
source /opt/netbox/venv/bin/activate
```

### 2. Python Package

```bash
pip install netbox-dwdm
```

Check the [compatibility matrix](https://github.com/ConsortiumGARR/netbox-dwdm/blob/main/COMPATIBILITY.md)
first: the NetBox ⇄ plugin version pairing is strict.

### 3. Enable Plugin

Add `netbox_dwdm` to the `PLUGINS` list in `configuration.py`:

```python
PLUGINS = [
    # ...
    'netbox_dwdm',
]
```

### 4. Persist the Requirement

Add `netbox-dwdm` to `local_requirements.txt` in the NetBox root directory, so that the
plugin is reinstalled when NetBox is upgraded:

```
echo netbox-dwdm >> /opt/netbox/local_requirements.txt
```

### 5. Database Migrations

The migrations create PostgreSQL's `btree_gist` extension (it ships with PostgreSQL), which
the optical cross-connects' overlap constraint needs.

```bash
cd /opt/netbox/netbox
./manage.py migrate
```

### 6. Static Files

The diagrams' scripts and styles are static files:

```bash
./manage.py collectstatic --no-input
```

### 7. Restart NetBox

```bash
sudo systemctl restart netbox netbox-rq
```

See the [NetBox plugin documentation](https://docs.netbox.dev/en/stable/plugins/#installing-plugins)
for general guidance on installing plugins.

## Uninstalling

First, while the plugin is still installed and enabled, reverse its migrations. Only they know
what the plugin added to the database: its tables, its functions, its triggers (some on NetBox's
own tables) and the `btree_gist` extension.

```bash
cd /opt/netbox/netbox
./manage.py migrate netbox_dwdm zero
```

Everything the plugin stored is deleted. NetBox's own objects (devices, modules, cables, …) stay
as they were. Then take `netbox_dwdm` out of `PLUGINS` and `netbox-dwdm` out of
`local_requirements.txt`, run `pip uninstall netbox-dwdm`, and restart NetBox.

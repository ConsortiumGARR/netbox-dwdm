# Device or module optical pins

`DeviceOrModuleOpticalPin`: a pin of an installed device or module, or one fibre of a port
position. These are the points of the installed hardware light can be at; the spectrum each
service uses will be recorded on them (see `docs/design/spectrum-claims.md`).

**Nobody writes them.** The database keeps them, and refuses any change that would leave a unit
without them. They are listed under **DWDM → Network → Device/module pins**, shown, exported, and
read through the REST API (`device-or-module-optical-pins`, read only) and GraphQL
(`netbox_dwdm_device_or_module_optical_pin(_list)`).

| Field | Meaning |
|---|---|
| Device / Module | The installed unit, exactly one. A port's rows are on the unit the port belongs to. |
| Pin of the type | The `DeviceOrModuleTypeOpticalPin` this is. Empty on a port position no pin of the unit's type is on (a patch panel's ports, for example). |
| Front port / Rear port / Interface, Position | Where it surfaces. |
| Direction | `in`: light enters the unit (or the block) there; `out`: it leaves; *both ways*: a single fibre. |
| Faces module bay | For a chassis pin on a bay connector: the installed bay. |

What there is:

- Every position of every front and rear port has an `in` and an `out` row (a duplex pair), or one
  *both ways* row when a BiDi pin of the unit's type is on it (a single fibre).
- Every pin of the unit's type has one row on the unit: the port row where it surfaces, a row on
  the interface it surfaces on, or a row of its own (a block's internal pin, a bay connector).

How they are kept:

- The database adds the rows when a device, a module or a port is created, follows a port whose
  number of positions changes or that a module adopts, and removes them with what they are on.
- NetBox does not record which template a component came from, but knows it while it creates the
  component: the plugin is told then, and puts the type's pins on it.
- When a type's pin is added, moved or removed, every installed unit of the type follows. A unit
  whose component was renamed or removed cannot follow, and the change is refused, naming it.
- At every commit the database checks each unit it touched: every pin of its type installed with
  it, every port position with its fibres. Otherwise the transaction is refused with a sentence
  saying what is missing; NetBox's pages show it as an error message, the REST API answers 409.
  So deleting a component that carries a pin of the unit's type is refused: delete the unit, or
  change the type.
- A device or module is created **inside a transaction**, with its components: NetBox's pages, REST
  API, imports and scripts do so. Code using NetBox's models directly (`nbshell`, a Django script)
  wraps the creation in `transaction.atomic()`; in autocommit, NetBox commits the device before it
  creates its components, and the check at commit refuses it.

## Light and free spectrum

The [spectrum claims](spectrumclaim.md) on an installed pin say which services' light is on it.
Its page has a **Spectrum** panel: the light on it, and what is still free (its passband, or
everything where its type gives none, minus the claims). The REST API and GraphQL give the same as
`free_spectrum`: a list of `{start, end}` in MHz, `null` where unbounded.

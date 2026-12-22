# Device or module type optical pins

`DeviceOrModuleTypeOpticalPin` (formerly `OpticalPin`): one fibre end of a block, or of the hardware type itself, as the type describes it. On an installed device or module it becomes a `DeviceOrModuleOpticalPin`. See [Describing hardware](../hardware.md#pins).

| Field | Meaning |
|---|---|
| Device type / Module type | The hardware type the pin belongs to (exactly one). |
| Block | The block the pin belongs to. Empty for an end point of the hardware type itself. |
| Name | Unique within the block. Shown as `BLOCK.NAME`, for example `WSS1.COM-IN`. |
| Direction | `in`, `out`, or both ways (a BiDi pin: one fibre, both ways). |
| Passband start / end | THz in the UI, forms and imports, to the MHz; whole MHz in the database, the REST API and GraphQL; the end not included: a filter or mux port, an amplifier's band. |
| Insertion loss | dB between the core of the block and this pin. |
| Front port / Position | Where the pin surfaces on the faceplate. A position is one lane: an `in` and an `out` pin, or one BiDi pin. |
| Rear port / Position | Where the pin surfaces on a rear port, the same way. |
| Module bay / Connector | Where the pin surfaces on a bay connector. On a card, give the connector only; on a chassis, also the module bay it faces. |
| Interface | Where the pin surfaces on an interface: the fibre between the type's optics and the transceiver on it. At most one `in` and one `out` pin (or one BiDi pin) per interface. |
| Description | Free text. |

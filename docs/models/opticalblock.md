# Blocks

An optical stage inside a device type or module type. See [Describing hardware](../hardware.md).

| Field | Meaning |
|---|---|
| Device type / Module type | The hardware type the block belongs to (exactly one). |
| Name | Unique within the hardware type, for example `WSS1`. |
| Type | What the block does to the light: see the block types in [Describing hardware](../hardware.md#block-types). |
| Grid | WSS only: *free*, or *ITU-T G.694.1 flex-grid*. |
| Inputs / Outputs | Only when adding a block: the number of in and out pins to create on the sides its [shape](../hardware.md#block-types) leaves open. Not kept. |
| Description | Free text. |

The block's page lists its pins and its links. Transceivers and ODU muxes and switches are not blocks: see [Transceivers](transceiver.md) and [ODU blocks](odublock.md).

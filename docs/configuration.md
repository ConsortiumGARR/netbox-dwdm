# Configuration Parameters

Plugin settings are set under the `netbox_dwdm` key of NetBox's `PLUGINS_CONFIG`
dictionary:

```python
PLUGINS_CONFIG = {
    'netbox_dwdm': {
        'path_k': 5,
        'spectrum_window': (191_300_000, 196_100_000),
        'map_tile_url': 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    },
}
```

| Parameter | Default | Meaning |
|---|---|---|
| `path_k` | `5` | How many routes [path computation](routing.md) offers at most, unless a request says otherwise. |
| `spectrum_window` | `(191_300_000, 196_100_000)` | MHz, end not included: the spectrum path computation looks for bands in when only a width is given (the C band by default). |
| `map_tile_url` | OpenStreetMap's | The images behind the [network map](map.md), as a URL with `{z}`, `{x}` and `{y}`. `None`: no background, and nothing asked of another server. |
| `map_tile_attribution` | OpenStreetMap's, for its own tiles | The credit shown on the map for another tile server, as HTML. |

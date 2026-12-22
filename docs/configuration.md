# Configuration Parameters

Plugin settings are set under the `netbox_dwdm` key of NetBox's `PLUGINS_CONFIG`
dictionary:

```python
PLUGINS_CONFIG = {
    'netbox_dwdm': {
        'path_k': 5,
        'spectrum_window': (191_300_000, 196_100_000),
    },
}
```

| Parameter | Default | Meaning |
|---|---|---|
| `path_k` | `5` | How many routes [path computation](routing.md) offers at most, unless a request says otherwise. |
| `spectrum_window` | `(191_300_000, 196_100_000)` | MHz, end not included: the spectrum path computation looks for bands in when only a width is given (the C band by default). |

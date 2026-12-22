# Compatibility Matrix

| Release | Minimum NetBox Version | Maximum NetBox Version |
|---------|------------------------|------------------------|
| 0.1.0   | 4.7.0                  | 4.7.x                  |

The plugin installs PostgreSQL triggers on some of NetBox's tables (`dcim_device`, `dcim_module`,
`dcim_frontport`, `dcim_rearport`, `dcim_interface`, `dcim_cable`, `dcim_cabletermination`,
`dcim_portmapping`) and reads others (`dcim_modulebay`, `django_content_type`). Before allowing a
new NetBox release, run the whole test suite against it: the trigger tests (`test_installed.py`,
`test_claims.py`, the parity tests in `test_trace.py`) are what catch a changed table.

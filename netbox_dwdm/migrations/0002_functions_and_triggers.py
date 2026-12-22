# Written by hand: Django cannot generate SQL functions and triggers. The SQL is in versioned
# files, sql/0002_*.sql, loaded in this order (a file may use what the ones before it create), so
# this migration always runs the same text; a later change is a new file and a new migration. They
# hold the functions, the triggers (on NetBox's tables too), the ON DELETE CASCADE constraints of
# the foreign keys Django declares DO_NOTHING, and the fibres of the ports NetBox has already. See
# docs/design/spectrum-claims.md.
from pathlib import Path

from django.db import migrations

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
FILES = (
    "0002_installed_pins.sql",
    "0002_optical_next.sql",
    "0002_cross_connect_services.sql",
    "0002_spectrum_claims.sql",
    "0002_routing.sql",
)

# Everything the files create, NetBox's tables first: reversed, NetBox's tables are as NetBox made
# them, and the plugin's are as 0001 made them.
REVERSE = """
DROP TRIGGER IF EXISTS netbox_dwdm_port_fibres ON dcim_frontport;
DROP TRIGGER IF EXISTS netbox_dwdm_port_fibres ON dcim_rearport;
DROP TRIGGER IF EXISTS netbox_dwdm_component_unit ON dcim_frontport;
DROP TRIGGER IF EXISTS netbox_dwdm_component_unit ON dcim_rearport;
DROP TRIGGER IF EXISTS netbox_dwdm_component_unit ON dcim_interface;
DROP TRIGGER IF EXISTS netbox_dwdm_unit_pins ON dcim_device;
DROP TRIGGER IF EXISTS netbox_dwdm_unit_pins ON dcim_module;
DROP TRIGGER IF EXISTS netbox_dwdm_check_rows ON dcim_device;
DROP TRIGGER IF EXISTS netbox_dwdm_check_rows ON dcim_module;
DROP TRIGGER IF EXISTS netbox_dwdm_module_installed ON dcim_module;
DROP TRIGGER IF EXISTS netbox_dwdm_cable_changed ON dcim_cabletermination;
DROP TRIGGER IF EXISTS netbox_dwdm_cable_changed ON dcim_cable;
DROP TRIGGER IF EXISTS netbox_dwdm_port_mapping_changed ON dcim_portmapping;

DROP TRIGGER IF EXISTS netbox_dwdm_check_rows ON netbox_dwdm_deviceormoduleopticalpin;
DROP TRIGGER IF EXISTS netbox_dwdm_check_rows ON netbox_dwdm_deviceormoduletypeopticalpin;
DROP TRIGGER IF EXISTS netbox_dwdm_cross_connect_owned ON netbox_dwdm_crossconnectservicerelation;
DROP TRIGGER IF EXISTS netbox_dwdm_cross_connect_services ON netbox_dwdm_opticalcrossconnect;
DROP TRIGGER IF EXISTS netbox_dwdm_cross_connect_services ON netbox_dwdm_crossconnectservicerelation;
DROP TRIGGER IF EXISTS netbox_dwdm_transport_signal_carriers ON netbox_dwdm_opticaltransportsignal;
DROP TRIGGER IF EXISTS netbox_dwdm_service_carriers ON netbox_dwdm_opticalspectrumservice;
DROP TRIGGER IF EXISTS netbox_dwdm_claim_orphaned ON netbox_dwdm_spectrumclaim;
DROP TRIGGER IF EXISTS netbox_dwdm_service_changed ON netbox_dwdm_opticalspectrumservice;
DROP TRIGGER IF EXISTS netbox_dwdm_cross_connect_changed ON netbox_dwdm_opticalcrossconnect;
DROP TRIGGER IF EXISTS netbox_dwdm_type_changed ON netbox_dwdm_deviceormoduletypeopticalpin;
DROP TRIGGER IF EXISTS netbox_dwdm_type_changed ON netbox_dwdm_internalopticallink;
DROP TRIGGER IF EXISTS netbox_dwdm_type_changed ON netbox_dwdm_opticalblock;

DROP FUNCTION IF EXISTS netbox_dwdm_switch_outs(bigint[], bigint[], bigint[]);
DROP FUNCTION IF EXISTS netbox_dwdm_light_through(
  bigint[], text[], int[], int[], bigint[], int[], bigint[], bigint[], int[], int[], int);
DROP FUNCTION IF EXISTS netbox_dwdm_rows_for_routing(bigint[]);
DROP FUNCTION IF EXISTS netbox_dwdm_type_changed();
DROP FUNCTION IF EXISTS netbox_dwdm_module_installed();
DROP FUNCTION IF EXISTS netbox_dwdm_cross_connect_changed();
DROP FUNCTION IF EXISTS netbox_dwdm_port_mapping_changed();
DROP FUNCTION IF EXISTS netbox_dwdm_cable_changed();
DROP FUNCTION IF EXISTS netbox_dwdm_cable_rows(bigint);
DROP FUNCTION IF EXISTS netbox_dwdm_service_changed();
DROP FUNCTION IF EXISTS netbox_dwdm_entry_rows(bigint, bigint);
DROP FUNCTION IF EXISTS netbox_dwdm_light_service(bigint);
DROP FUNCTION IF EXISTS netbox_dwdm_repropagate(bigint[]);
DROP FUNCTION IF EXISTS netbox_dwdm_propagate(bigint[]);
DROP FUNCTION IF EXISTS netbox_dwdm_insert_claim(
  netbox_dwdm_spectrumclaim, bigint, text, int4range, bigint, bigint, bigint, bigint, bigint);
DROP FUNCTION IF EXISTS netbox_dwdm_claim_stops(bigint);
DROP FUNCTION IF EXISTS netbox_dwdm_claim_orphaned();
DROP FUNCTION IF EXISTS netbox_dwdm_delete_claims(bigint[]);
DROP FUNCTION IF EXISTS netbox_dwdm_slot_refusal(bigint, bigint, int4range);
DROP FUNCTION IF EXISTS netbox_dwdm_wss_slot(bigint);
DROP FUNCTION IF EXISTS netbox_dwdm_pin_name(bigint);
DROP FUNCTION IF EXISTS netbox_dwdm_thz(int);
DROP FUNCTION IF EXISTS netbox_dwdm_service_carriers();
DROP FUNCTION IF EXISTS netbox_dwdm_transport_signal_carriers();
DROP FUNCTION IF EXISTS netbox_dwdm_cross_connect_services();
DROP FUNCTION IF EXISTS netbox_dwdm_cross_connect_owned();
DROP FUNCTION IF EXISTS netbox_dwdm_cross_connect_name(bigint);
DROP FUNCTION IF EXISTS netbox_dwdm_optical_reach(bigint[], text[], int4range);
DROP FUNCTION IF EXISTS netbox_dwdm_optical_next(bigint, text);
DROP FUNCTION IF EXISTS netbox_dwdm_check_rows();
DROP FUNCTION IF EXISTS netbox_dwdm_check_unit(bigint, bigint);
DROP FUNCTION IF EXISTS netbox_dwdm_unit_pins();
DROP FUNCTION IF EXISTS netbox_dwdm_component_unit();
DROP FUNCTION IF EXISTS netbox_dwdm_port_fibres();

ALTER TABLE netbox_dwdm_spectrumclaim
  DROP CONSTRAINT IF EXISTS netbox_dwdm_claim_pin_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_claim_service_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_claim_parent_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_claim_cable_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_claim_port_mapping_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_claim_link_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_claim_cross_connect_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_claim_module_fk;
ALTER TABLE netbox_dwdm_opticalcrossconnect DROP COLUMN IF EXISTS netbox_dwdm_owned;
ALTER TABLE netbox_dwdm_crossconnectservicerelation
  DROP CONSTRAINT IF EXISTS netbox_dwdm_ccsr_cross_connect_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_ccsr_spectrum_service_fk;
ALTER TABLE netbox_dwdm_deviceormoduleopticalpin
  DROP CONSTRAINT IF EXISTS netbox_dwdm_dmop_device_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_dmop_module_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_dmop_pin_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_dmop_front_port_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_dmop_rear_port_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_dmop_interface_fk,
  DROP CONSTRAINT IF EXISTS netbox_dwdm_dmop_module_bay_fk;
"""

# netbox-branching (CONTRIBUTING.md): run on a branch's schema as on main's, which is its default for
# a migration without model operations: the SQL is about the tables of the schema it runs in.
fake_on_branch = False


class Migration(migrations.Migration):
    dependencies = [
        ("dcim", "0251_fix_ltree_cascade_triggers"),
        ("netbox_dwdm", "0001_initial"),
    ]

    operations = [migrations.RunSQL([(SQL_DIR / name).read_text() for name in FILES], reverse_sql=REVERSE)]

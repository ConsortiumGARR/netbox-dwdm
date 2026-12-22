# Written by hand, like 0002: Django cannot generate SQL functions and triggers. It lets a spectrum
# service's band and its transport signals' carriers change in one transaction (sql/0003_retune.sql).
from pathlib import Path

from django.db import migrations

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"

# Reversed: the two triggers as 0002 made them, the last part of its file.
BEFORE = (SQL_DIR / "0002_cross_connect_services.sql").read_text()
REVERSE = """
DROP TRIGGER IF EXISTS netbox_dwdm_transport_signal_carriers ON netbox_dwdm_opticaltransportsignal;
DROP TRIGGER IF EXISTS netbox_dwdm_service_carriers ON netbox_dwdm_opticalspectrumservice;
""" + BEFORE[BEFORE.index("-- A transport signal's carriers"):]

# netbox-branching: run on a branch's schema as on main's, as 0002 is.
fake_on_branch = False


class Migration(migrations.Migration):
    dependencies = [("netbox_dwdm", "0002_functions_and_triggers")]

    operations = [migrations.RunSQL((SQL_DIR / "0003_retune.sql").read_text(), reverse_sql=REVERSE)]

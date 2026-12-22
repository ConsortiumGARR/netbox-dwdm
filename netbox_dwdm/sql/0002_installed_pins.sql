-- Device or module optical pins, kept by the database (docs/design/spectrum-claims.md §3.1).
--
-- Loaded once by migration 0002, before the other 0002_*.sql files; a later change is a new file
-- and a new migration. Every function takes its search_path from the migration's (SET search_path
-- FROM CURRENT), so a dump restored with an empty search_path still finds the tables (NetBox lost
-- its own triggers that way: dcim migration 0251). No trigger has a WHEN clause.

-- Foreign keys: Django declares them DO_NOTHING; the database removes the rows.
ALTER TABLE netbox_dwdm_deviceormoduleopticalpin
  ADD CONSTRAINT netbox_dwdm_dmop_device_fk FOREIGN KEY (device_id)
    REFERENCES dcim_device (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_dmop_module_fk FOREIGN KEY (module_id)
    REFERENCES dcim_module (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_dmop_pin_fk FOREIGN KEY (pin_id)
    REFERENCES netbox_dwdm_deviceormoduletypeopticalpin (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_dmop_front_port_fk FOREIGN KEY (front_port_id)
    REFERENCES dcim_frontport (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_dmop_rear_port_fk FOREIGN KEY (rear_port_id)
    REFERENCES dcim_rearport (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_dmop_interface_fk FOREIGN KEY (interface_id)
    REFERENCES dcim_interface (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_dmop_module_bay_fk FOREIGN KEY (module_bay_id)
    REFERENCES dcim_modulebay (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED;


-- The fibres of a front or rear port: an `in` and an `out` row per position, on the port's unit.
-- A BiDi pin of the type later turns a position's pair into one `bidi` row (signals.py).
CREATE OR REPLACE FUNCTION netbox_dwdm_port_fibres() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_TABLE_NAME = 'dcim_frontport' THEN
    IF TG_OP = 'UPDATE' THEN
      DELETE FROM netbox_dwdm_deviceormoduleopticalpin WHERE front_port_id = NEW.id AND position > NEW.positions;
    END IF;
    INSERT INTO netbox_dwdm_deviceormoduleopticalpin (device_id, module_id, front_port_id, position, direction)
    SELECT CASE WHEN NEW.module_id IS NULL THEN NEW.device_id END, NEW.module_id, NEW.id, p, d
    FROM generate_series(1, NEW.positions) AS p, (VALUES ('in'), ('out')) AS dirs (d)
    WHERE NOT EXISTS (
      SELECT 1 FROM netbox_dwdm_deviceormoduleopticalpin x WHERE x.front_port_id = NEW.id AND x.position = p
    );
  ELSE
    IF TG_OP = 'UPDATE' THEN
      DELETE FROM netbox_dwdm_deviceormoduleopticalpin WHERE rear_port_id = NEW.id AND position > NEW.positions;
    END IF;
    INSERT INTO netbox_dwdm_deviceormoduleopticalpin (device_id, module_id, rear_port_id, position, direction)
    SELECT CASE WHEN NEW.module_id IS NULL THEN NEW.device_id END, NEW.module_id, NEW.id, p, d
    FROM generate_series(1, NEW.positions) AS p, (VALUES ('in'), ('out')) AS dirs (d)
    WHERE NOT EXISTS (
      SELECT 1 FROM netbox_dwdm_deviceormoduleopticalpin x WHERE x.rear_port_id = NEW.id AND x.position = p
    );
  END IF;
  RETURN NULL;
END $$;

CREATE TRIGGER netbox_dwdm_port_fibres AFTER INSERT OR UPDATE OF positions ON dcim_frontport
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_port_fibres();
CREATE TRIGGER netbox_dwdm_port_fibres AFTER INSERT OR UPDATE OF positions ON dcim_rearport
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_port_fibres();


-- A component that moves to another unit (a module adopting a device's port) takes its rows along.
CREATE OR REPLACE FUNCTION netbox_dwdm_component_unit() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF NEW.module_id IS NOT DISTINCT FROM OLD.module_id AND NEW.device_id IS NOT DISTINCT FROM OLD.device_id THEN
    RETURN NULL;
  END IF;
  UPDATE netbox_dwdm_deviceormoduleopticalpin
  SET device_id = CASE WHEN NEW.module_id IS NULL THEN NEW.device_id END, module_id = NEW.module_id
  WHERE (TG_TABLE_NAME = 'dcim_frontport' AND front_port_id = NEW.id)
     OR (TG_TABLE_NAME = 'dcim_rearport' AND rear_port_id = NEW.id)
     OR (TG_TABLE_NAME = 'dcim_interface' AND interface_id = NEW.id);
  RETURN NULL;
END $$;

CREATE TRIGGER netbox_dwdm_component_unit AFTER UPDATE OF module_id, device_id ON dcim_frontport
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_component_unit();
CREATE TRIGGER netbox_dwdm_component_unit AFTER UPDATE OF module_id, device_id ON dcim_rearport
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_component_unit();
CREATE TRIGGER netbox_dwdm_component_unit AFTER UPDATE OF module_id, device_id ON dcim_interface
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_component_unit();


-- A new device or module: a row for each pin of its type that surfaces on no port or interface
-- (a block's internal pin, a bay connector). The bay a chassis pin faces is set when NetBox creates
-- the bay (signals.py).
CREATE OR REPLACE FUNCTION netbox_dwdm_unit_pins() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_TABLE_NAME = 'dcim_device' THEN
    INSERT INTO netbox_dwdm_deviceormoduleopticalpin (device_id, pin_id, direction)
    SELECT NEW.id, p.id, p.direction FROM netbox_dwdm_deviceormoduletypeopticalpin p
    WHERE p.device_type_id = NEW.device_type_id
      AND p.front_port_template_id IS NULL AND p.rear_port_template_id IS NULL AND p.interface_template_id IS NULL;
  ELSE
    INSERT INTO netbox_dwdm_deviceormoduleopticalpin (module_id, pin_id, direction)
    SELECT NEW.id, p.id, p.direction FROM netbox_dwdm_deviceormoduletypeopticalpin p
    WHERE p.module_type_id = NEW.module_type_id
      AND p.front_port_template_id IS NULL AND p.rear_port_template_id IS NULL AND p.interface_template_id IS NULL;
  END IF;
  RETURN NULL;
END $$;

CREATE TRIGGER netbox_dwdm_unit_pins AFTER INSERT ON dcim_device
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_unit_pins();
CREATE TRIGGER netbox_dwdm_unit_pins AFTER INSERT ON dcim_module
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_unit_pins();


-- The plugin installed on a NetBox in use: the ports it has already get their fibres, as the
-- trigger above gives a new one. (No type has pins yet: nothing else to install.) After the
-- triggers, whose creation locks the port tables until commit, so no port is missed; before the
-- check below, which would go through every unit at commit for rows right by construction.
INSERT INTO netbox_dwdm_deviceormoduleopticalpin (device_id, module_id, front_port_id, position, direction)
SELECT CASE WHEN c.module_id IS NULL THEN c.device_id END, c.module_id, c.id, p, d
FROM dcim_frontport c, generate_series(1, c.positions) AS p, (VALUES ('in'), ('out')) AS dirs (d)
WHERE NOT EXISTS (SELECT 1 FROM netbox_dwdm_deviceormoduleopticalpin x WHERE x.front_port_id = c.id);
INSERT INTO netbox_dwdm_deviceormoduleopticalpin (device_id, module_id, rear_port_id, position, direction)
SELECT CASE WHEN c.module_id IS NULL THEN c.device_id END, c.module_id, c.id, p, d
FROM dcim_rearport c, generate_series(1, c.positions) AS p, (VALUES ('in'), ('out')) AS dirs (d)
WHERE NOT EXISTS (SELECT 1 FROM netbox_dwdm_deviceormoduleopticalpin x WHERE x.rear_port_id = c.id);


-- The check at commit: a unit (device xor module) has exactly the rows its type and its ports
-- say. Raises DW001, which the plugin's middleware shows to people.
CREATE OR REPLACE FUNCTION netbox_dwdm_check_unit(p_device bigint, p_module bigint) RETURNS void
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  v_type bigint;
  v_name text;
  v_missing text;
  v_fibres text;
BEGIN
  IF p_module IS NOT NULL THEN
    SELECT m.module_type_id, d.name || ' / ' || b.name INTO v_type, v_name
    FROM dcim_module m JOIN dcim_device d ON d.id = m.device_id JOIN dcim_modulebay b ON b.id = m.module_bay_id
    WHERE m.id = p_module;
  ELSE
    SELECT device_type_id, name INTO v_type, v_name FROM dcim_device WHERE id = p_device;
  END IF;
  IF v_type IS NULL THEN
    RETURN;  -- the unit is gone, and its rows with it
  END IF;

  -- Each pin of the type is on the unit once, where the type says it surfaces.
  SELECT string_agg(p.name, ', ' ORDER BY p.name) INTO v_missing
  FROM netbox_dwdm_deviceormoduletypeopticalpin p
  WHERE (CASE WHEN p_module IS NOT NULL THEN p.module_type_id ELSE p.device_type_id END) = v_type
    AND NOT EXISTS (
      SELECT 1 FROM netbox_dwdm_deviceormoduleopticalpin r
      LEFT JOIN dcim_frontport fp ON fp.id = r.front_port_id
      LEFT JOIN dcim_rearport rp ON rp.id = r.rear_port_id
      LEFT JOIN dcim_interface i ON i.id = r.interface_id
      LEFT JOIN dcim_modulebay mb ON mb.id = r.module_bay_id
      WHERE r.pin_id = p.id
        AND (CASE WHEN p_module IS NOT NULL THEN r.module_id = p_module ELSE r.device_id = p_device END)
        AND r.direction = p.direction
        AND (p.front_port_template_id IS NULL) = (r.front_port_id IS NULL)
        AND (p.rear_port_template_id IS NULL) = (r.rear_port_id IS NULL)
        AND (p.interface_template_id IS NULL) = (r.interface_id IS NULL)
        AND (p.port_position IS NULL OR r.position = p.port_position)
        AND (p.module_bay_template_id IS NULL) = (r.module_bay_id IS NULL)
        -- what it surfaces on, or the bay it faces, belongs to the unit
        AND (COALESCE(fp.id, rp.id, i.id, mb.id) IS NULL OR (
          COALESCE(fp.module_id, rp.module_id, i.module_id, mb.module_id) IS NOT DISTINCT FROM p_module
          AND (p_module IS NOT NULL OR COALESCE(fp.device_id, rp.device_id, i.device_id, mb.device_id) = p_device)
        ))
    );

  -- Each position of the unit's front and rear ports is an in + out pair or one BiDi fibre.
  SELECT string_agg(port.name || ' #' || pos, ', ' ORDER BY port.name, pos) INTO v_fibres
  FROM (
    SELECT fp.name, pos,
           (SELECT string_agg(r.direction, ',' ORDER BY r.direction) FROM netbox_dwdm_deviceormoduleopticalpin r
            WHERE r.front_port_id = fp.id AND r.position = pos) AS dirs
    FROM dcim_frontport fp, generate_series(1, fp.positions) AS pos
    WHERE (CASE WHEN p_module IS NOT NULL THEN fp.module_id = p_module
                ELSE fp.device_id = p_device AND fp.module_id IS NULL END)
    UNION ALL
    SELECT rp.name, pos,
           (SELECT string_agg(r.direction, ',' ORDER BY r.direction) FROM netbox_dwdm_deviceormoduleopticalpin r
            WHERE r.rear_port_id = rp.id AND r.position = pos) AS dirs
    FROM dcim_rearport rp, generate_series(1, rp.positions) AS pos
    WHERE (CASE WHEN p_module IS NOT NULL THEN rp.module_id = p_module
                ELSE rp.device_id = p_device AND rp.module_id IS NULL END)
  ) AS port
  WHERE COALESCE(port.dirs, '') NOT IN ('in,out', 'bidi');

  IF v_missing IS NOT NULL OR v_fibres IS NOT NULL THEN
    RAISE EXCEPTION '%', concat_ws(' ',
      v_name || ': the optical pins of its type are not all installed with it.',
      CASE WHEN v_missing IS NOT NULL THEN 'Missing: ' || v_missing || '.' END,
      CASE WHEN v_fibres IS NOT NULL THEN 'Port positions without their fibres: ' || v_fibres || '.' END,
      'Its components must be the ones NetBox made from its type''s templates.')
    USING ERRCODE = 'DW001';
  END IF;
END $$;

CREATE OR REPLACE FUNCTION netbox_dwdm_check_rows() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_TABLE_NAME = 'netbox_dwdm_deviceormoduleopticalpin' THEN
    IF TG_OP <> 'INSERT' THEN PERFORM netbox_dwdm_check_unit(OLD.device_id, OLD.module_id); END IF;
    IF TG_OP <> 'DELETE' THEN PERFORM netbox_dwdm_check_unit(NEW.device_id, NEW.module_id); END IF;
  ELSIF TG_TABLE_NAME = 'dcim_device' THEN
    PERFORM netbox_dwdm_check_unit(NEW.id, NULL);
  ELSIF TG_TABLE_NAME = 'dcim_module' THEN
    PERFORM netbox_dwdm_check_unit(NULL, NEW.id);
  ELSE  -- a pin of a type: every unit of the type
    IF TG_OP <> 'INSERT' THEN
      PERFORM netbox_dwdm_check_unit(d.id, NULL) FROM dcim_device d WHERE d.device_type_id = OLD.device_type_id;
      PERFORM netbox_dwdm_check_unit(NULL, m.id) FROM dcim_module m WHERE m.module_type_id = OLD.module_type_id;
    END IF;
    IF TG_OP <> 'DELETE' THEN
      PERFORM netbox_dwdm_check_unit(d.id, NULL) FROM dcim_device d WHERE d.device_type_id = NEW.device_type_id;
      PERFORM netbox_dwdm_check_unit(NULL, m.id) FROM dcim_module m WHERE m.module_type_id = NEW.module_type_id;
    END IF;
  END IF;
  RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER netbox_dwdm_check_rows AFTER INSERT OR UPDATE OR DELETE ON netbox_dwdm_deviceormoduleopticalpin
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_check_rows();
CREATE CONSTRAINT TRIGGER netbox_dwdm_check_rows AFTER INSERT OR UPDATE OF device_type_id ON dcim_device
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_check_rows();
CREATE CONSTRAINT TRIGGER netbox_dwdm_check_rows AFTER INSERT OR UPDATE OF module_type_id ON dcim_module
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_check_rows();
CREATE CONSTRAINT TRIGGER netbox_dwdm_check_rows AFTER INSERT OR UPDATE OR DELETE ON netbox_dwdm_deviceormoduletypeopticalpin
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_check_rows();

-- Spectrum claims: where each spectrum service's light is, on every installed pin it reaches
-- (docs/design/spectrum-claims.md §3.3, §4). Loaded once by migration 0002, after
-- 0002_cross_connect_services.sql.
--
-- The exclusion constraint no_overlap (in the model) refuses two claims overlapping on one pin.
-- Light is put down from a service's ends and followed with netbox_dwdm_optical_next(), one pin at
-- a time, in a loop (never in nested triggers: a path can be long). Removing anything removes the
-- claims that crossed it, and the claims below them, also without nesting: a child's parent is set
-- to NULL by its foreign key, and the row trigger below deletes the subtree flat.
--
-- A WSS slot belongs to its spectrum services, guard band included (docs/design/path-computation.md,
-- decision 10): no light enters a WSS cross-connect that does not belong to its service, on its way
-- or as spill, not even in the part of the slot outside the band; and a new WSS slot never takes in
-- another service's light (checked at commit, 0002_cross_connect_services.sql). An OXC has no slot:
-- it switches the whole fibre and is shared.

ALTER TABLE netbox_dwdm_spectrumclaim
  ADD CONSTRAINT netbox_dwdm_claim_pin_fk FOREIGN KEY (pin_id)
    REFERENCES netbox_dwdm_deviceormoduleopticalpin (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_claim_service_fk FOREIGN KEY (spectrum_service_id)
    REFERENCES netbox_dwdm_opticalspectrumservice (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_claim_parent_fk FOREIGN KEY (parent_id)
    REFERENCES netbox_dwdm_spectrumclaim (id) ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_claim_cable_fk FOREIGN KEY (via_cable_id)
    REFERENCES dcim_cable (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_claim_port_mapping_fk FOREIGN KEY (via_port_mapping_id)
    REFERENCES dcim_portmapping (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_claim_link_fk FOREIGN KEY (via_link_id)
    REFERENCES netbox_dwdm_internalopticallink (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_claim_cross_connect_fk FOREIGN KEY (via_cross_connect_id)
    REFERENCES netbox_dwdm_opticalcrossconnect (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_claim_module_fk FOREIGN KEY (via_module_id)
    REFERENCES dcim_module (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED;


-- Words for people -------------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION netbox_dwdm_thz(p_mhz int) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
  SELECT rtrim(rtrim((p_mhz::numeric / 1000000)::text, '0'), '.')
$$;

-- An installed pin as people read it: its unit, then its port (and position) or its pin.
CREATE OR REPLACE FUNCTION netbox_dwdm_pin_name(p_row bigint) RETURNS text
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
  SELECT concat_ws(' ',
           COALESCE(d.name, md.name || ' / ' || mb.name),
           COALESCE(fp.name || CASE WHEN fp.positions > 1 THEN ' #' || r.position END,
                    rp.name || CASE WHEN rp.positions > 1 THEN ' #' || r.position END,
                    i.name, b.name || '.' || p.name, p.name),
           r.direction)
  FROM netbox_dwdm_deviceormoduleopticalpin r
  LEFT JOIN netbox_dwdm_deviceormoduletypeopticalpin p ON p.id = r.pin_id
  LEFT JOIN netbox_dwdm_opticalblock b ON b.id = p.optical_block_id
  LEFT JOIN dcim_frontport fp ON fp.id = r.front_port_id
  LEFT JOIN dcim_rearport rp ON rp.id = r.rear_port_id
  LEFT JOIN dcim_interface i ON i.id = r.interface_id
  LEFT JOIN dcim_device d ON d.id = r.device_id
  LEFT JOIN dcim_module m ON m.id = r.module_id
  LEFT JOIN dcim_device md ON md.id = m.device_id
  LEFT JOIN dcim_modulebay mb ON mb.id = m.module_bay_id
  WHERE r.id = p_row
$$;


-- WSS slots ---------------------------------------------------------------------------------------

-- The WSS cross-connect a claim crosses, when it is one, with its slot.
CREATE OR REPLACE FUNCTION netbox_dwdm_wss_slot(p_cross_connect bigint) RETURNS int4range
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
  SELECT int4range(xc.frequency_start, xc.frequency_end)
  FROM netbox_dwdm_opticalcrossconnect xc
  JOIN netbox_dwdm_deviceormoduletypeopticalpin s ON s.id = xc.source_pin_id
  JOIN netbox_dwdm_opticalblock b ON b.id = s.optical_block_id
  WHERE xc.id = p_cross_connect AND b.block_type = 'wss'
$$;

-- Why a light cannot cross a WSS cross-connect, as people read it.
CREATE OR REPLACE FUNCTION netbox_dwdm_slot_refusal(p_cross_connect bigint, p_service bigint, p_range int4range)
RETURNS text
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
  SELECT format(
    '%s–%s THz of %s would go through the WSS slot %s (%s–%s THz) of %s: a slot belongs to its '
    'services, guard band included.',
    netbox_dwdm_thz(lower(p_range)), netbox_dwdm_thz(upper(p_range)),
    (SELECT name FROM netbox_dwdm_opticalspectrumservice WHERE id = p_service),
    netbox_dwdm_cross_connect_name(p_cross_connect),
    netbox_dwdm_thz(lower(netbox_dwdm_wss_slot(p_cross_connect))),
    netbox_dwdm_thz(upper(netbox_dwdm_wss_slot(p_cross_connect))),
    COALESCE((SELECT string_agg(s.name, ', ' ORDER BY s.name)
              FROM netbox_dwdm_crossconnectservicerelation r
              JOIN netbox_dwdm_opticalspectrumservice s ON s.id = r.spectrum_service_id
              WHERE r.cross_connect_id = p_cross_connect), 'other services'))
$$;


-- Removing claims ---------------------------------------------------------------------------------

-- Claims and everything below them, in one flat statement.
CREATE OR REPLACE FUNCTION netbox_dwdm_delete_claims(p_ids bigint[]) RETURNS void
LANGUAGE sql SET search_path FROM CURRENT AS $$
  DELETE FROM netbox_dwdm_spectrumclaim WHERE id IN (
    WITH RECURSIVE below (id) AS (
      SELECT unnest(p_ids)
      UNION
      SELECT c.id FROM netbox_dwdm_spectrumclaim c JOIN below ON c.parent_id = below.id
    )
    SELECT id FROM below
  )
$$;

-- A claim whose parent went (what it crossed was removed) goes too, with everything below it.
CREATE OR REPLACE FUNCTION netbox_dwdm_claim_orphaned() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF NEW.parent_id IS NULL AND OLD.parent_id IS NOT NULL AND NOT NEW.root THEN
    PERFORM netbox_dwdm_delete_claims(ARRAY[NEW.id]);
  END IF;
  RETURN NULL;
END $$;

CREATE TRIGGER netbox_dwdm_claim_orphaned AFTER UPDATE OF parent_id ON netbox_dwdm_spectrumclaim
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_claim_orphaned();


-- Putting light down ------------------------------------------------------------------------------

-- Whether a claim is where its light leaves: the far end's out fibre (or single fibre, going out).
CREATE OR REPLACE FUNCTION netbox_dwdm_claim_stops(p_claim bigint) RETURNS boolean
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
  SELECT EXISTS (
    SELECT 1
    FROM netbox_dwdm_spectrumclaim c
    JOIN netbox_dwdm_opticalspectrumservice s ON s.id = c.spectrum_service_id
    JOIN netbox_dwdm_deviceormoduleopticalpin r ON r.id = c.pin_id
    WHERE c.id = p_claim
      AND r.front_port_id = CASE WHEN c.from_a THEN s.z_front_port_id ELSE s.a_front_port_id END
      AND r.position = CASE WHEN c.from_a THEN s.z_position ELSE s.a_position END
      AND (r.direction = 'out' OR (r.direction = 'bidi' AND c.heading = 'out'))
  )
$$;

-- One claim, or the sentence that says why it cannot be there; and a light reaching a WSS
-- cross-connect that already belongs to services must be one of theirs. (A cross-connect not yet
-- given its services is checked at commit, in 0002_cross_connect_services.sql.)
CREATE OR REPLACE FUNCTION netbox_dwdm_insert_claim(
  p_parent netbox_dwdm_spectrumclaim, p_row bigint, p_heading text, p_range int4range,
  p_cable bigint, p_port_mapping bigint, p_link bigint, p_cross_connect bigint, p_module bigint
) RETURNS bigint
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  v_id bigint;
  v_direction text;
  v_others text;
  v_mine text;
BEGIN
  IF p_cross_connect IS NOT NULL
     AND netbox_dwdm_wss_slot(p_cross_connect) IS NOT NULL
     AND (SELECT netbox_dwdm_owned FROM netbox_dwdm_opticalcrossconnect WHERE id = p_cross_connect)
     AND NOT EXISTS (SELECT 1 FROM netbox_dwdm_crossconnectservicerelation
                     WHERE cross_connect_id = p_cross_connect AND spectrum_service_id = p_parent.spectrum_service_id) THEN
    RAISE EXCEPTION '%', netbox_dwdm_slot_refusal(p_cross_connect, p_parent.spectrum_service_id, p_range)
      USING ERRCODE = 'DW001';
  END IF;
  SELECT direction INTO v_direction FROM netbox_dwdm_deviceormoduleopticalpin WHERE id = p_row;
  BEGIN
    INSERT INTO netbox_dwdm_spectrumclaim (
      pin_id, frequency_start, frequency_end, spectrum_service_id, from_a, root, heading, parent_id,
      via_cable_id, via_port_mapping_id, via_link_id, via_cross_connect_id, via_module_id
    ) VALUES (
      p_row, lower(p_range), upper(p_range), p_parent.spectrum_service_id, p_parent.from_a, false,
      CASE WHEN v_direction = 'bidi' THEN p_heading ELSE '' END, p_parent.id,
      p_cable, p_port_mapping, p_link, p_cross_connect, p_module
    ) RETURNING id INTO v_id;
  EXCEPTION WHEN exclusion_violation THEN
    SELECT name INTO v_mine FROM netbox_dwdm_opticalspectrumservice WHERE id = p_parent.spectrum_service_id;
    SELECT string_agg(DISTINCT s.name, ', ') INTO v_others
    FROM netbox_dwdm_spectrumclaim x JOIN netbox_dwdm_opticalspectrumservice s ON s.id = x.spectrum_service_id
    WHERE x.pin_id = p_row AND int4range(x.frequency_start, x.frequency_end) && p_range
      AND x.spectrum_service_id <> p_parent.spectrum_service_id;
    IF v_others IS NULL THEN
      RAISE EXCEPTION '%', format(
        '%s–%s THz of %s reaches %s twice (by two ways, both directions on one fibre, or in a loop).',
        netbox_dwdm_thz(lower(p_range)), netbox_dwdm_thz(upper(p_range)), v_mine, netbox_dwdm_pin_name(p_row))
        USING ERRCODE = 'DW001';
    END IF;
    RAISE EXCEPTION '%', format('%s–%s THz on %s already carries %s; %s cannot use it.',
      netbox_dwdm_thz(lower(p_range)), netbox_dwdm_thz(upper(p_range)), netbox_dwdm_pin_name(p_row), v_others, v_mine)
      USING ERRCODE = 'DW001';
  END;
  RETURN v_id;
END $$;

-- Follow the light of these claims as far as it goes, one pin at a time, locking each pin before
-- reading what leaves it (so a fibre added at the same time by another writer is not missed).
CREATE OR REPLACE FUNCTION netbox_dwdm_propagate(p_claims bigint[]) RETURNS void
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  v_queue bigint[] := COALESCE(p_claims, ARRAY[]::bigint[]);
  v_i int := 1;
  c netbox_dwdm_spectrumclaim%ROWTYPE;
  n record;
  v_range int4range;
BEGIN
  WHILE v_i <= COALESCE(array_length(v_queue, 1), 0) LOOP
    SELECT * INTO c FROM netbox_dwdm_spectrumclaim WHERE id = v_queue[v_i];
    v_i := v_i + 1;
    CONTINUE WHEN NOT FOUND;
    PERFORM 1 FROM netbox_dwdm_deviceormoduleopticalpin WHERE id = c.pin_id FOR UPDATE;
    CONTINUE WHEN netbox_dwdm_claim_stops(c.id);
    FOR n IN SELECT * FROM netbox_dwdm_optical_next(c.pin_id, NULLIF(c.heading, '')) LOOP
      v_range := int4range(c.frequency_start, c.frequency_end) * COALESCE(n.pass, '(,)'::int4range);
      CONTINUE WHEN isempty(v_range);
      v_queue := v_queue || netbox_dwdm_insert_claim(
        c, n.next_row, n.next_heading, v_range,
        n.via_cable, n.via_port_mapping, n.via_link, n.via_cross_connect, n.via_module
      );
    END LOOP;
  END LOOP;
END $$;

-- Light again from these installed pins: what left them is removed, then followed afresh.
CREATE OR REPLACE FUNCTION netbox_dwdm_repropagate(p_rows bigint[]) RETURNS void
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  v_claims bigint[];
BEGIN
  IF p_rows IS NULL OR cardinality(p_rows) = 0 THEN RETURN; END IF;
  PERFORM 1 FROM netbox_dwdm_deviceormoduleopticalpin WHERE id = ANY (p_rows) ORDER BY id FOR UPDATE;
  SELECT array_agg(id) INTO v_claims FROM netbox_dwdm_spectrumclaim WHERE pin_id = ANY (p_rows);
  IF v_claims IS NULL THEN RETURN; END IF;
  PERFORM netbox_dwdm_delete_claims(array_agg(id))
  FROM netbox_dwdm_spectrumclaim WHERE parent_id = ANY (v_claims);
  PERFORM netbox_dwdm_propagate(v_claims);
END $$;

-- A service's light from its two ends: A→Z on its band from A's in fibre, Z→A on its Z→A band from
-- Z's. Its claims are removed first: this is also how a changed service is laid again.
CREATE OR REPLACE FUNCTION netbox_dwdm_light_service(p_service bigint) RETURNS void
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  s netbox_dwdm_opticalspectrumservice%ROWTYPE;
  v_roots bigint[] := ARRAY[]::bigint[];
  v_row bigint;
  v_direction text;
  v_id bigint;
  v_end record;
BEGIN
  SELECT * INTO s FROM netbox_dwdm_opticalspectrumservice WHERE id = p_service;
  DELETE FROM netbox_dwdm_spectrumclaim WHERE spectrum_service_id = p_service;
  IF NOT FOUND AND s.id IS NULL THEN RETURN; END IF;
  FOR v_end IN
    SELECT true AS from_a, s.a_front_port_id AS port, s.a_position AS position,
           int4range(s.frequency_start, s.frequency_end) AS band
    UNION ALL
    SELECT false, s.z_front_port_id, s.z_position,
           int4range(COALESCE(s.z_to_a_frequency_start, s.frequency_start),
                     COALESCE(s.z_to_a_frequency_end, s.frequency_end))
  LOOP
    SELECT id, direction INTO v_row, v_direction FROM netbox_dwdm_deviceormoduleopticalpin
    WHERE front_port_id = v_end.port AND position = v_end.position AND direction IN ('in', 'bidi');
    CONTINUE WHEN v_row IS NULL;
    PERFORM 1 FROM netbox_dwdm_deviceormoduleopticalpin WHERE id = v_row FOR UPDATE;
    BEGIN
      INSERT INTO netbox_dwdm_spectrumclaim (
        pin_id, frequency_start, frequency_end, spectrum_service_id, from_a, root, heading
      ) VALUES (
        v_row, lower(v_end.band), upper(v_end.band), p_service, v_end.from_a, true,
        CASE WHEN v_direction = 'bidi' THEN 'in' ELSE '' END
      ) RETURNING id INTO v_id;
    EXCEPTION WHEN exclusion_violation THEN
      RAISE EXCEPTION '%', format('%s–%s THz on %s already carries %s; %s cannot use it.',
        netbox_dwdm_thz(lower(v_end.band)), netbox_dwdm_thz(upper(v_end.band)), netbox_dwdm_pin_name(v_row),
        (SELECT string_agg(DISTINCT o.name, ', ') FROM netbox_dwdm_spectrumclaim x
         JOIN netbox_dwdm_opticalspectrumservice o ON o.id = x.spectrum_service_id
         WHERE x.pin_id = v_row AND int4range(x.frequency_start, x.frequency_end) && v_end.band),
        s.name) USING ERRCODE = 'DW001';
    END;
    v_roots := v_roots || v_id;
  END LOOP;
  PERFORM netbox_dwdm_propagate(v_roots);
END $$;

-- The installed pins of a unit where light comes in from elsewhere: its claims that start there
-- or whose parent is on another unit (and the parent's pins on a bay facing the unit).
CREATE OR REPLACE FUNCTION netbox_dwdm_entry_rows(p_device bigint, p_module bigint) RETURNS bigint[]
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
  SELECT array_agg(DISTINCT r.id)
  FROM netbox_dwdm_deviceormoduleopticalpin r
  JOIN netbox_dwdm_spectrumclaim c ON c.pin_id = r.id
  LEFT JOIN netbox_dwdm_spectrumclaim pc ON pc.id = c.parent_id
  LEFT JOIN netbox_dwdm_deviceormoduleopticalpin pr ON pr.id = pc.pin_id
  WHERE (CASE WHEN p_module IS NOT NULL THEN r.module_id = p_module ELSE r.device_id = p_device END)
    AND (c.root OR pr.device_id IS DISTINCT FROM r.device_id OR pr.module_id IS DISTINCT FROM r.module_id)
$$;


-- Events ------------------------------------------------------------------------------------------

-- A spectrum service created, or its band or ends changed: its light is laid again.
CREATE OR REPLACE FUNCTION netbox_dwdm_service_changed() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_OP = 'UPDATE'
     AND (NEW.frequency_start, NEW.frequency_end, NEW.z_to_a_frequency_start, NEW.z_to_a_frequency_end,
          NEW.a_front_port_id, NEW.a_position, NEW.z_front_port_id, NEW.z_position)
         IS NOT DISTINCT FROM
         (OLD.frequency_start, OLD.frequency_end, OLD.z_to_a_frequency_start, OLD.z_to_a_frequency_end,
          OLD.a_front_port_id, OLD.a_position, OLD.z_front_port_id, OLD.z_position) THEN
    RETURN NULL;
  END IF;
  PERFORM netbox_dwdm_light_service(NEW.id);
  RETURN NULL;
END $$;

CREATE TRIGGER netbox_dwdm_service_changed AFTER INSERT OR UPDATE ON netbox_dwdm_opticalspectrumservice
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_service_changed();


-- A cable's terminations changed, or its profile: light again from every port of the cable.
CREATE OR REPLACE FUNCTION netbox_dwdm_cable_rows(p_cable bigint) RETURNS bigint[]
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
  SELECT array_agg(r.id)
  FROM dcim_cabletermination t
  JOIN django_content_type ct ON ct.id = t.termination_type_id AND ct.app_label = 'dcim'
  JOIN netbox_dwdm_deviceormoduleopticalpin r
    ON (ct.model = 'frontport' AND r.front_port_id = t.termination_id)
    OR (ct.model = 'rearport' AND r.rear_port_id = t.termination_id)
    OR (ct.model = 'interface' AND r.interface_id = t.termination_id)
  WHERE t.cable_id = p_cable
$$;

CREATE OR REPLACE FUNCTION netbox_dwdm_cable_changed() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  v_rows bigint[];
  v_ct text;
BEGIN
  IF TG_TABLE_NAME = 'dcim_cable' THEN
    IF NEW.profile IS NOT DISTINCT FROM OLD.profile THEN RETURN NULL; END IF;
    PERFORM netbox_dwdm_repropagate(netbox_dwdm_cable_rows(NEW.id));
    RETURN NULL;
  END IF;
  IF TG_OP <> 'INSERT' THEN
    v_rows := netbox_dwdm_cable_rows(OLD.cable_id);
    -- The termination removed: its own ports, no longer on the cable.
    SELECT model INTO v_ct FROM django_content_type WHERE id = OLD.termination_type_id;
    v_rows := v_rows || (
      SELECT array_agg(r.id) FROM netbox_dwdm_deviceormoduleopticalpin r
      WHERE (v_ct = 'frontport' AND r.front_port_id = OLD.termination_id)
         OR (v_ct = 'rearport' AND r.rear_port_id = OLD.termination_id)
         OR (v_ct = 'interface' AND r.interface_id = OLD.termination_id)
    );
  END IF;
  IF TG_OP <> 'DELETE' THEN
    v_rows := v_rows || netbox_dwdm_cable_rows(NEW.cable_id);
  END IF;
  PERFORM netbox_dwdm_repropagate(v_rows);
  RETURN NULL;
END $$;

CREATE TRIGGER netbox_dwdm_cable_changed AFTER INSERT OR UPDATE OR DELETE ON dcim_cabletermination
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_cable_changed();
CREATE TRIGGER netbox_dwdm_cable_changed AFTER UPDATE OF profile ON dcim_cable
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_cable_changed();


-- A port mapping changed: light again from both its ports.
CREATE OR REPLACE FUNCTION netbox_dwdm_port_mapping_changed() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  v_rows bigint[];
BEGIN
  SELECT array_agg(r.id) INTO v_rows FROM netbox_dwdm_deviceormoduleopticalpin r
  WHERE (TG_OP <> 'INSERT' AND ((r.front_port_id = OLD.front_port_id AND r.position = OLD.front_port_position)
                                OR (r.rear_port_id = OLD.rear_port_id AND r.position = OLD.rear_port_position)))
     OR (TG_OP <> 'DELETE' AND ((r.front_port_id = NEW.front_port_id AND r.position = NEW.front_port_position)
                                OR (r.rear_port_id = NEW.rear_port_id AND r.position = NEW.rear_port_position)));
  PERFORM netbox_dwdm_repropagate(v_rows);
  RETURN NULL;
END $$;

CREATE TRIGGER netbox_dwdm_port_mapping_changed AFTER INSERT OR UPDATE OR DELETE ON dcim_portmapping
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_port_mapping_changed();


-- A cross-connect set, changed or removed: light again from its source pin on its unit.
CREATE OR REPLACE FUNCTION netbox_dwdm_cross_connect_changed() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  v_rows bigint[];
BEGIN
  IF TG_OP = 'UPDATE'
     AND (NEW.device_id, NEW.module_id, NEW.source_pin_id, NEW.target_pin_id, NEW.frequency_start, NEW.frequency_end)
         IS NOT DISTINCT FROM
         (OLD.device_id, OLD.module_id, OLD.source_pin_id, OLD.target_pin_id, OLD.frequency_start, OLD.frequency_end) THEN
    RETURN NULL;  -- nothing the light sees (a description, the ownership mark)
  END IF;
  SELECT array_agg(r.id) INTO v_rows FROM netbox_dwdm_deviceormoduleopticalpin r
  WHERE (TG_OP <> 'INSERT' AND r.pin_id = OLD.source_pin_id
         AND r.device_id IS NOT DISTINCT FROM OLD.device_id AND r.module_id IS NOT DISTINCT FROM OLD.module_id)
     OR (TG_OP <> 'DELETE' AND r.pin_id = NEW.source_pin_id
         AND r.device_id IS NOT DISTINCT FROM NEW.device_id AND r.module_id IS NOT DISTINCT FROM NEW.module_id);
  PERFORM netbox_dwdm_repropagate(v_rows);
  RETURN NULL;
END $$;

CREATE TRIGGER netbox_dwdm_cross_connect_changed AFTER INSERT OR UPDATE OR DELETE ON netbox_dwdm_opticalcrossconnect
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_cross_connect_changed();


-- At commit, once a new module has all its pins: light again into it, from its parent's pins on the
-- bay it is in, and from where light already enters it (a port it adopted).
CREATE OR REPLACE FUNCTION netbox_dwdm_module_installed() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM dcim_module WHERE id = NEW.id) THEN RETURN NULL; END IF;
  PERFORM netbox_dwdm_repropagate(
    (SELECT array_agg(id) FROM netbox_dwdm_deviceormoduleopticalpin WHERE module_bay_id = NEW.module_bay_id)
    || netbox_dwdm_entry_rows(NULL, NEW.id)
  );
  RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER netbox_dwdm_module_installed AFTER INSERT ON dcim_module
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_module_installed();


-- At commit, a type's pins, links or blocks changed: light again into every unit of the type, from
-- where light enters it.
CREATE OR REPLACE FUNCTION netbox_dwdm_type_changed() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  v_device_type bigint;
  v_module_type bigint;
  v_rows bigint[];
BEGIN
  IF TG_TABLE_NAME = 'netbox_dwdm_internalopticallink' THEN
    SELECT device_type_id, module_type_id INTO v_device_type, v_module_type
    FROM netbox_dwdm_deviceormoduletypeopticalpin
    WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.source_pin_id ELSE NEW.source_pin_id END;
  ELSIF TG_OP = 'DELETE' THEN
    v_device_type := OLD.device_type_id; v_module_type := OLD.module_type_id;
  ELSE
    v_device_type := NEW.device_type_id; v_module_type := NEW.module_type_id;
  END IF;
  SELECT array_agg(x) INTO v_rows FROM (
    SELECT unnest(netbox_dwdm_entry_rows(d.id, NULL)) FROM dcim_device d WHERE d.device_type_id = v_device_type
    UNION ALL
    SELECT unnest(netbox_dwdm_entry_rows(NULL, m.id)) FROM dcim_module m WHERE m.module_type_id = v_module_type
  ) AS rows (x);
  PERFORM netbox_dwdm_repropagate(v_rows);
  RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER netbox_dwdm_type_changed AFTER INSERT OR UPDATE OR DELETE ON netbox_dwdm_deviceormoduletypeopticalpin
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_type_changed();
CREATE CONSTRAINT TRIGGER netbox_dwdm_type_changed AFTER INSERT OR UPDATE OR DELETE ON netbox_dwdm_internalopticallink
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_type_changed();
CREATE CONSTRAINT TRIGGER netbox_dwdm_type_changed AFTER UPDATE ON netbox_dwdm_opticalblock
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_type_changed();

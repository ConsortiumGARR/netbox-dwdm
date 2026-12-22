-- Cross-connects belong to the spectrum services that use them, and transport signals' carriers
-- stay apart and in their service's band (docs/design/spectrum-claims.md §3.4,
-- docs/design/path-computation.md §6). Loaded once by migration 0002, after 0002_installed_pins.sql
-- and 0002_optical_next.sql.

ALTER TABLE netbox_dwdm_crossconnectservicerelation
  ADD CONSTRAINT netbox_dwdm_ccsr_cross_connect_fk FOREIGN KEY (cross_connect_id)
    REFERENCES netbox_dwdm_opticalcrossconnect (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT netbox_dwdm_ccsr_spectrum_service_fk FOREIGN KEY (spectrum_service_id)
    REFERENCES netbox_dwdm_opticalspectrumservice (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED;


-- How a cross-connect reads in a sentence: its unit, its block and its pins.
CREATE OR REPLACE FUNCTION netbox_dwdm_cross_connect_name(p_id bigint) RETURNS text
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
  SELECT COALESCE(d.name, md.name || ' / ' || mb.name) || ' ' || b.name || ' ' || s.name || ' → ' || t.name
  FROM netbox_dwdm_opticalcrossconnect xc
  JOIN netbox_dwdm_deviceormoduletypeopticalpin s ON s.id = xc.source_pin_id
  JOIN netbox_dwdm_deviceormoduletypeopticalpin t ON t.id = xc.target_pin_id
  JOIN netbox_dwdm_opticalblock b ON b.id = s.optical_block_id
  LEFT JOIN dcim_device d ON d.id = xc.device_id
  LEFT JOIN dcim_module m ON m.id = xc.module_id
  LEFT JOIN dcim_device md ON md.id = m.device_id
  LEFT JOIN dcim_modulebay mb ON mb.id = m.module_bay_id
  WHERE xc.id = p_id
$$;


-- Whether a cross-connect has belonged to a service, so the check at commit tells one left
-- without services (it goes) from one created without (refused). A column of the plugin's own
-- that Django's model does not declare: only these triggers read and write it.
ALTER TABLE netbox_dwdm_opticalcrossconnect ADD COLUMN netbox_dwdm_owned boolean NOT NULL DEFAULT false;

CREATE OR REPLACE FUNCTION netbox_dwdm_cross_connect_owned() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  UPDATE netbox_dwdm_opticalcrossconnect SET netbox_dwdm_owned = true
  WHERE id = NEW.cross_connect_id AND NOT netbox_dwdm_owned;
  RETURN NULL;
END $$;

CREATE TRIGGER netbox_dwdm_cross_connect_owned AFTER INSERT ON netbox_dwdm_crossconnectservicerelation
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_cross_connect_owned();


-- At commit: a new cross-connect must belong to a service; one left without any goes. And the light
-- through a WSS cross-connect is its services' only (a WSS slot: 0002_spectrum_claims.sql).
CREATE OR REPLACE FUNCTION netbox_dwdm_cross_connect_services() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  v_id bigint;
  c record;
BEGIN
  IF TG_TABLE_NAME = 'netbox_dwdm_opticalcrossconnect' THEN
    v_id := NEW.id;
  ELSE
    v_id := OLD.cross_connect_id;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM netbox_dwdm_opticalcrossconnect WHERE id = v_id) THEN
    RETURN NULL;
  END IF;
  IF EXISTS (SELECT 1 FROM netbox_dwdm_crossconnectservicerelation WHERE cross_connect_id = v_id) THEN
    IF netbox_dwdm_wss_slot(v_id) IS NOT NULL THEN
      SELECT x.spectrum_service_id, int4range(x.frequency_start, x.frequency_end) AS rng INTO c
      FROM netbox_dwdm_spectrumclaim x
      WHERE x.via_cross_connect_id = v_id
        AND NOT EXISTS (SELECT 1 FROM netbox_dwdm_crossconnectservicerelation r
                        WHERE r.cross_connect_id = v_id AND r.spectrum_service_id = x.spectrum_service_id)
      ORDER BY x.id LIMIT 1;
      IF FOUND THEN
        RAISE EXCEPTION '%', netbox_dwdm_slot_refusal(v_id, c.spectrum_service_id, c.rng) USING ERRCODE = 'DW001';
      END IF;
    END IF;
    RETURN NULL;
  END IF;
  IF NOT (SELECT netbox_dwdm_owned FROM netbox_dwdm_opticalcrossconnect WHERE id = v_id) THEN
    RAISE EXCEPTION '%', 'The optical cross-connect ' || netbox_dwdm_cross_connect_name(v_id)
      || ' belongs to no spectrum service: it is created with the services that use it.'
      USING ERRCODE = 'DW001';
  END IF;
  DELETE FROM netbox_dwdm_opticalcrossconnect WHERE id = v_id;  -- its last service is gone
  RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER netbox_dwdm_cross_connect_services AFTER INSERT ON netbox_dwdm_opticalcrossconnect
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_cross_connect_services();
CREATE CONSTRAINT TRIGGER netbox_dwdm_cross_connect_services AFTER DELETE ON netbox_dwdm_crossconnectservicerelation
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_cross_connect_services();


-- A transport signal's carriers (central frequency ± half the mode's width, each way) lie in its
-- service's band that way, apart from the carriers of the service's other transport signals.
-- Checked under a lock on the service, so two signals written at once cannot both slip in.
CREATE OR REPLACE FUNCTION netbox_dwdm_transport_signal_carriers() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  s netbox_dwdm_opticalspectrumservice%ROWTYPE;
  v_width int;
  v_az int4range;
  v_za int4range;
  v_other text;
BEGIN
  SELECT * INTO s FROM netbox_dwdm_opticalspectrumservice WHERE id = NEW.spectrum_service_id FOR UPDATE;
  SELECT carrier_width INTO v_width FROM netbox_dwdm_transceivermode WHERE id = NEW.mode_id;
  IF v_width IS NULL OR v_width = 0 THEN
    RETURN NEW;  -- a mode without a width: nothing to place
  END IF;
  v_az := int4range(NEW.central_frequency - v_width / 2, NEW.central_frequency + v_width / 2);
  v_za := int4range(COALESCE(NEW.z_to_a_central_frequency, NEW.central_frequency) - v_width / 2,
                    COALESCE(NEW.z_to_a_central_frequency, NEW.central_frequency) + v_width / 2);
  IF NOT int4range(s.frequency_start, s.frequency_end) @> v_az
     OR NOT int4range(COALESCE(s.z_to_a_frequency_start, s.frequency_start),
                      COALESCE(s.z_to_a_frequency_end, s.frequency_end)) @> v_za THEN
    RAISE EXCEPTION '%', 'The carriers of transport signal ' || NEW.name || ' do not fit in the band of '
      || s.name || '.' USING ERRCODE = 'DW001';
  END IF;
  SELECT string_agg(o.name, ', ') INTO v_other
  FROM netbox_dwdm_opticaltransportsignal o
  JOIN netbox_dwdm_transceivermode m ON m.id = o.mode_id AND m.carrier_width > 0
  WHERE o.spectrum_service_id = NEW.spectrum_service_id AND o.id IS DISTINCT FROM NEW.id
    AND (int4range(o.central_frequency - m.carrier_width / 2, o.central_frequency + m.carrier_width / 2) && v_az
         OR int4range(COALESCE(o.z_to_a_central_frequency, o.central_frequency) - m.carrier_width / 2,
                      COALESCE(o.z_to_a_central_frequency, o.central_frequency) + m.carrier_width / 2) && v_za);
  IF v_other IS NOT NULL THEN
    RAISE EXCEPTION '%', 'The carriers of transport signal ' || NEW.name || ' overlap those of ' || v_other
      || ', in spectrum service ' || s.name || '.' USING ERRCODE = 'DW001';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER netbox_dwdm_transport_signal_carriers BEFORE INSERT OR UPDATE ON netbox_dwdm_opticaltransportsignal
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_transport_signal_carriers();


-- A spectrum service's band changed: its transport signals' carriers must still fit, each way.
CREATE OR REPLACE FUNCTION netbox_dwdm_service_carriers() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  v_az int4range := int4range(NEW.frequency_start, NEW.frequency_end);
  v_za int4range := int4range(COALESCE(NEW.z_to_a_frequency_start, NEW.frequency_start),
                              COALESCE(NEW.z_to_a_frequency_end, NEW.frequency_end));
  v_names text;
BEGIN
  IF (NEW.frequency_start, NEW.frequency_end, NEW.z_to_a_frequency_start, NEW.z_to_a_frequency_end)
     IS NOT DISTINCT FROM
     (OLD.frequency_start, OLD.frequency_end, OLD.z_to_a_frequency_start, OLD.z_to_a_frequency_end) THEN
    RETURN NEW;
  END IF;
  SELECT string_agg(t.name, ', ' ORDER BY t.name) INTO v_names
  FROM netbox_dwdm_opticaltransportsignal t
  JOIN netbox_dwdm_transceivermode m ON m.id = t.mode_id AND m.carrier_width > 0
  WHERE t.spectrum_service_id = NEW.id
    AND (NOT v_az @> int4range(t.central_frequency - m.carrier_width / 2, t.central_frequency + m.carrier_width / 2)
         OR NOT v_za @> int4range(COALESCE(t.z_to_a_central_frequency, t.central_frequency) - m.carrier_width / 2,
                                  COALESCE(t.z_to_a_central_frequency, t.central_frequency) + m.carrier_width / 2));
  IF v_names IS NOT NULL THEN
    RAISE EXCEPTION '%', 'The carriers of transport signal(s) ' || v_names || ' do not fit in the new band of '
      || NEW.name || '.' USING ERRCODE = 'DW001';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER netbox_dwdm_service_carriers BEFORE UPDATE ON netbox_dwdm_opticalspectrumservice
  FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_service_carriers();

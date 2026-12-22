-- A spectrum service's band and its transport signals' carriers can change together. Loaded once by
-- migration 0003, in place of the two triggers of 0002_cross_connect_services.sql that check them.
--
-- The rules are the same: every carrier in its service's band, each way, apart from the others.
-- As plain triggers they checked each row as it was written, so neither side could move first. They
-- are constraint triggers now, still at every statement; a transaction that moves both sides defers
-- them (OpticalSpectrumService.save()). Deferred, they check the rows as they are by then.

DROP TRIGGER netbox_dwdm_transport_signal_carriers ON netbox_dwdm_opticaltransportsignal;
DROP TRIGGER netbox_dwdm_service_carriers ON netbox_dwdm_opticalspectrumservice;


CREATE OR REPLACE FUNCTION netbox_dwdm_transport_signal_carriers() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  t netbox_dwdm_opticaltransportsignal%ROWTYPE;
  s netbox_dwdm_opticalspectrumservice%ROWTYPE;
  v_width int;
  v_az int4range;
  v_za int4range;
  v_other text;
BEGIN
  -- Under a lock on the service, so two signals written at once cannot both slip in.
  SELECT * INTO s FROM netbox_dwdm_opticalspectrumservice WHERE id = NEW.spectrum_service_id FOR UPDATE;
  SELECT * INTO t FROM netbox_dwdm_opticaltransportsignal WHERE id = NEW.id;
  IF NOT FOUND OR t.spectrum_service_id <> NEW.spectrum_service_id THEN
    RETURN NULL;  -- deleted since, or moved to another service: checked for that write
  END IF;
  SELECT carrier_width INTO v_width FROM netbox_dwdm_transceivermode WHERE id = t.mode_id;
  IF v_width IS NULL OR v_width = 0 THEN
    RETURN NULL;  -- a mode without a width: nothing to place
  END IF;
  v_az := int4range(t.central_frequency - v_width / 2, t.central_frequency + v_width / 2);
  v_za := int4range(COALESCE(t.z_to_a_central_frequency, t.central_frequency) - v_width / 2,
                    COALESCE(t.z_to_a_central_frequency, t.central_frequency) + v_width / 2);
  IF NOT int4range(s.frequency_start, s.frequency_end) @> v_az
     OR NOT int4range(COALESCE(s.z_to_a_frequency_start, s.frequency_start),
                      COALESCE(s.z_to_a_frequency_end, s.frequency_end)) @> v_za THEN
    RAISE EXCEPTION '%', 'The carriers of transport signal ' || t.name || ' do not fit in the band of '
      || s.name || '.' USING ERRCODE = 'DW001';
  END IF;
  SELECT string_agg(o.name, ', ') INTO v_other
  FROM netbox_dwdm_opticaltransportsignal o
  JOIN netbox_dwdm_transceivermode m ON m.id = o.mode_id AND m.carrier_width > 0
  WHERE o.spectrum_service_id = t.spectrum_service_id AND o.id <> t.id
    AND (int4range(o.central_frequency - m.carrier_width / 2, o.central_frequency + m.carrier_width / 2) && v_az
         OR int4range(COALESCE(o.z_to_a_central_frequency, o.central_frequency) - m.carrier_width / 2,
                      COALESCE(o.z_to_a_central_frequency, o.central_frequency) + m.carrier_width / 2) && v_za);
  IF v_other IS NOT NULL THEN
    RAISE EXCEPTION '%', 'The carriers of transport signal ' || t.name || ' overlap those of ' || v_other
      || ', in spectrum service ' || s.name || '.' USING ERRCODE = 'DW001';
  END IF;
  RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER netbox_dwdm_transport_signal_carriers
  AFTER INSERT OR UPDATE ON netbox_dwdm_opticaltransportsignal
  DEFERRABLE INITIALLY IMMEDIATE FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_transport_signal_carriers();


-- A spectrum service's band changed: its transport signals' carriers must still fit, each way.
CREATE OR REPLACE FUNCTION netbox_dwdm_service_carriers() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
  s netbox_dwdm_opticalspectrumservice%ROWTYPE;
  v_az int4range;
  v_za int4range;
  v_names text;
BEGIN
  IF (NEW.frequency_start, NEW.frequency_end, NEW.z_to_a_frequency_start, NEW.z_to_a_frequency_end)
     IS NOT DISTINCT FROM
     (OLD.frequency_start, OLD.frequency_end, OLD.z_to_a_frequency_start, OLD.z_to_a_frequency_end) THEN
    RETURN NULL;
  END IF;
  SELECT * INTO s FROM netbox_dwdm_opticalspectrumservice WHERE id = NEW.id;
  IF NOT FOUND THEN
    RETURN NULL;
  END IF;
  v_az := int4range(s.frequency_start, s.frequency_end);
  v_za := int4range(COALESCE(s.z_to_a_frequency_start, s.frequency_start),
                    COALESCE(s.z_to_a_frequency_end, s.frequency_end));
  SELECT string_agg(t.name, ', ' ORDER BY t.name) INTO v_names
  FROM netbox_dwdm_opticaltransportsignal t
  JOIN netbox_dwdm_transceivermode m ON m.id = t.mode_id AND m.carrier_width > 0
  WHERE t.spectrum_service_id = s.id
    AND (NOT v_az @> int4range(t.central_frequency - m.carrier_width / 2, t.central_frequency + m.carrier_width / 2)
         OR NOT v_za @> int4range(COALESCE(t.z_to_a_central_frequency, t.central_frequency) - m.carrier_width / 2,
                                  COALESCE(t.z_to_a_central_frequency, t.central_frequency) + m.carrier_width / 2));
  IF v_names IS NOT NULL THEN
    RAISE EXCEPTION '%', 'The carriers of transport signal(s) ' || v_names || ' do not fit in the new band of '
      || s.name || '.' USING ERRCODE = 'DW001';
  END IF;
  RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER netbox_dwdm_service_carriers AFTER UPDATE ON netbox_dwdm_opticalspectrumservice
  DEFERRABLE INITIALLY IMMEDIATE FOR EACH ROW EXECUTE FUNCTION netbox_dwdm_service_carriers();

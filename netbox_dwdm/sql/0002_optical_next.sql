-- Where light goes next from an installed pin (docs/design/spectrum-claims.md §4.1): the edges of
-- trace.py, downstream only, in the database. Loaded once by migration 0002.
--
-- `p_heading` says where the light at the row is going: 'in' (deeper into the unit or block it is
-- entering) or 'out' (towards where it leaves). Only a BiDi row needs it; any other row's heading
-- is its direction. Each next row comes with its heading, the range that passes (NULL: all) and
-- what was crossed.
--
-- It is followed for every pin light reaches, by the claims and by path computation, so it is
-- written for speed (docs/design/path-computation.md §10):
--
-- * A cable without a profile: the facing termination in one query, not four (two counts and two
--   numberings).
-- * The far end's fibre: one query per kind of component (front port, rear port, interface), each on
--   its own index; a CASE choosing among them in one condition keeps the planner off the indexes
--   once the function's plan is generic.
--
-- The parity tests (trace.py, the claims, path computation) hold it to the same edges.

CREATE OR REPLACE FUNCTION netbox_dwdm_optical_next(p_row bigint, p_heading text)
RETURNS TABLE (
  next_row bigint, next_heading text, pass int4range,
  via_cable bigint, via_port_mapping bigint, via_link bigint, via_cross_connect bigint, via_module bigint
)
LANGUAGE plpgsql STABLE SET search_path FROM CURRENT AS $$
DECLARE
  r netbox_dwdm_deviceormoduleopticalpin%ROWTYPE;
  p netbox_dwdm_deviceormoduletypeopticalpin%ROWTYPE;
  b netbox_dwdm_opticalblock%ROWTYPE;
  v_heading text;
  v_common bigint;
  v_found boolean;
  -- the cable edge
  v_model text;
  v_component bigint;
  t dcim_cabletermination%ROWTYPE;
  v_profile varchar;
  v_index bigint;
  v_far_id bigint;
  v_far dcim_cabletermination%ROWTYPE;
  v_far_position int;
  v_far_connector int;
  v_cable_position int;
  v_far_model text;
BEGIN
  SELECT * INTO r FROM netbox_dwdm_deviceormoduleopticalpin WHERE id = p_row;
  IF NOT FOUND THEN RETURN; END IF;
  IF r.pin_id IS NOT NULL THEN
    SELECT * INTO p FROM netbox_dwdm_deviceormoduletypeopticalpin WHERE id = r.pin_id;
  END IF;
  v_heading := CASE WHEN r.direction = 'bidi' THEN p_heading ELSE r.direction END;

  IF v_heading = 'in' THEN
    IF r.pin_id IS NULL THEN
      -- A port fibre no pin is on: through the patch panel's port mapping.
      IF r.front_port_id IS NOT NULL THEN
        RETURN QUERY
          SELECT x.id, 'out'::text, NULL::int4range, NULL::bigint, m.id, NULL::bigint, NULL::bigint, NULL::bigint
          FROM dcim_portmapping m
          JOIN netbox_dwdm_deviceormoduleopticalpin x
            ON x.rear_port_id = m.rear_port_id AND x.position = m.rear_port_position AND x.direction IN ('out', 'bidi')
          WHERE m.front_port_id = r.front_port_id AND m.front_port_position = r.position;
      ELSIF r.rear_port_id IS NOT NULL THEN
        RETURN QUERY
          SELECT x.id, 'out'::text, NULL::int4range, NULL::bigint, m.id, NULL::bigint, NULL::bigint, NULL::bigint
          FROM dcim_portmapping m
          JOIN netbox_dwdm_deviceormoduleopticalpin x
            ON x.front_port_id = m.front_port_id AND x.position = m.front_port_position AND x.direction IN ('out', 'bidi')
          WHERE m.rear_port_id = r.rear_port_id AND m.rear_port_position = r.position;
      END IF;
      RETURN;
    END IF;

    IF p.optical_block_id IS NULL THEN
      -- A pin of the type itself, light from outside: along its link.
      RETURN QUERY
        SELECT x.id, CASE WHEN q.optical_block_id IS NOT NULL THEN 'in' ELSE 'out' END,
               NULL::int4range, NULL::bigint, NULL::bigint, l.id, NULL::bigint, NULL::bigint
        FROM netbox_dwdm_internalopticallink l
        JOIN netbox_dwdm_deviceormoduletypeopticalpin q
          ON q.id = CASE WHEN l.source_pin_id = p.id THEN l.target_pin_id ELSE l.source_pin_id END
        JOIN netbox_dwdm_deviceormoduleopticalpin x
          ON x.pin_id = q.id AND x.device_id IS NOT DISTINCT FROM r.device_id AND x.module_id IS NOT DISTINCT FROM r.module_id
        WHERE l.source_pin_id = p.id OR (p.direction = 'bidi' AND l.target_pin_id = p.id);
      RETURN;
    END IF;

    SELECT * INTO b FROM netbox_dwdm_opticalblock WHERE id = p.optical_block_id;
    IF b.block_type IN ('mux', 'demux', 'splitter', 'combiner', 'filter', 'amplifier', 'voa', 'circulator') THEN
      SELECT q.id INTO v_common FROM netbox_dwdm_deviceormoduletypeopticalpin q
      WHERE q.optical_block_id = b.id AND q.direction = 'bidi' AND q.id <> p.id
      LIMIT 1;
      -- Every out pin; or, on a block with a common port, the common port (in pins go into it).
      RETURN QUERY
        SELECT x.id, 'out'::text,
               int4range(p.passband_start, p.passband_end) * int4range(q.passband_start, q.passband_end),
               NULL::bigint, NULL::bigint, NULL::bigint, NULL::bigint, NULL::bigint
        FROM netbox_dwdm_deviceormoduletypeopticalpin q
        JOIN netbox_dwdm_deviceormoduleopticalpin x
          ON x.pin_id = q.id AND x.device_id IS NOT DISTINCT FROM r.device_id AND x.module_id IS NOT DISTINCT FROM r.module_id
        WHERE q.optical_block_id = b.id
          AND CASE WHEN p.direction = 'bidi' OR v_common IS NULL THEN q.direction = 'out' ELSE q.id = v_common END;
    ELSIF b.block_type IN ('wss', 'oxc') THEN
      -- Along the cross-connects set on this unit, on their slot (an OXC's: the whole fibre).
      RETURN QUERY
        SELECT x.id, 'out'::text,
               int4range(p.passband_start, p.passband_end) * int4range(xc.frequency_start, xc.frequency_end)
                 * int4range(q.passband_start, q.passband_end),
               NULL::bigint, NULL::bigint, NULL::bigint, xc.id, NULL::bigint
        FROM netbox_dwdm_opticalcrossconnect xc
        JOIN netbox_dwdm_deviceormoduletypeopticalpin q ON q.id = xc.target_pin_id
        JOIN netbox_dwdm_deviceormoduleopticalpin x
          ON x.pin_id = q.id AND x.device_id IS NOT DISTINCT FROM r.device_id AND x.module_id IS NOT DISTINCT FROM r.module_id
        WHERE xc.source_pin_id = p.id
          AND xc.device_id IS NOT DISTINCT FROM r.device_id AND xc.module_id IS NOT DISTINCT FROM r.module_id;
    END IF;
    -- Any other block (none is left): the light ends.
    RETURN;
  END IF;

  -- Heading out. A block's pin leaves along its link when it has one.
  IF r.pin_id IS NOT NULL AND p.optical_block_id IS NOT NULL THEN
    v_found := false;
    FOR next_row, next_heading, via_link IN
      SELECT x.id, CASE WHEN q.optical_block_id IS NOT NULL THEN 'in' ELSE 'out' END, l.id
      FROM netbox_dwdm_internalopticallink l
      JOIN netbox_dwdm_deviceormoduletypeopticalpin q
        ON q.id = CASE WHEN l.source_pin_id = p.id THEN l.target_pin_id ELSE l.source_pin_id END
      JOIN netbox_dwdm_deviceormoduleopticalpin x
        ON x.pin_id = q.id AND x.device_id IS NOT DISTINCT FROM r.device_id AND x.module_id IS NOT DISTINCT FROM r.module_id
      WHERE l.source_pin_id = p.id OR (p.direction = 'bidi' AND l.target_pin_id = p.id)
    LOOP
      pass := NULL; via_cable := NULL; via_port_mapping := NULL; via_cross_connect := NULL; via_module := NULL;
      v_found := true;
      RETURN NEXT;
    END LOOP;
    IF v_found THEN RETURN; END IF;
  END IF;

  IF r.front_port_id IS NOT NULL OR r.rear_port_id IS NOT NULL OR r.interface_id IS NOT NULL THEN
    -- Out of a port or interface: along its cable.
    v_model := CASE WHEN r.front_port_id IS NOT NULL THEN 'frontport'
                    WHEN r.rear_port_id IS NOT NULL THEN 'rearport' ELSE 'interface' END;
    v_component := COALESCE(r.front_port_id, r.rear_port_id, r.interface_id);
    SELECT ct.* INTO t FROM dcim_cabletermination ct
    JOIN django_content_type c ON c.id = ct.termination_type_id AND c.app_label = 'dcim' AND c.model = v_model
    WHERE ct.termination_id = v_component;
    IF NOT FOUND THEN RETURN; END IF;
    SELECT profile INTO v_profile FROM dcim_cable WHERE id = t.cable_id;

    IF COALESCE(v_profile, '') <> '' AND t.connector IS NOT NULL AND t.positions IS NOT NULL THEN
      -- A profiled cable: this position is a cable position, mapped to the far connector's.
      IF r.position > COALESCE(array_length(t.positions, 1), 0) THEN RETURN; END IF;
      v_cable_position := t.positions[r.position];
      SELECT l.far_connector, l.far_position INTO v_far_connector, v_far_position
      FROM netbox_dwdm_cableprofilelanecopy l
      WHERE l.profile = v_profile AND l.side = t.cable_end AND l.connector = t.connector AND l.position = v_cable_position;
      IF NOT FOUND THEN RETURN; END IF;
      SELECT ct.* INTO v_far FROM dcim_cabletermination ct
      WHERE ct.cable_id = t.cable_id AND ct.cable_end <> t.cable_end
        AND ct.connector = v_far_connector AND v_far_position = ANY (ct.positions)
      ORDER BY ct.id LIMIT 1;
      IF NOT FOUND THEN RETURN; END IF;
      v_far_position := array_position(v_far.positions, v_far_position);
    ELSE
      -- No profile: the n-th termination of one end meets the n-th of the other, lane to lane,
      -- when both ends have as many. One query: each termination's place and its end's count.
      SELECT far.id INTO v_far_id FROM (
        SELECT ct.id, ct.cable_end,
               row_number() OVER (PARTITION BY ct.cable_end ORDER BY ct.connector, ct.id) AS n,
               count(*) OVER (PARTITION BY ct.cable_end) AS k
        FROM dcim_cabletermination ct WHERE ct.cable_id = t.cable_id
      ) AS far
      JOIN (
        SELECT ct.id, row_number() OVER (ORDER BY ct.connector, ct.id) AS n, count(*) OVER () AS k
        FROM dcim_cabletermination ct WHERE ct.cable_id = t.cable_id AND ct.cable_end = t.cable_end
      ) AS near ON near.id = t.id AND far.n = near.n AND far.k = near.k
      WHERE far.cable_end <> t.cable_end;
      IF NOT FOUND THEN
        RETURN;  -- the ends have not as many terminations, or none faces this one
      END IF;
      SELECT * INTO v_far FROM dcim_cabletermination WHERE id = v_far_id;
      v_far_position := r.position;
    END IF;

    SELECT c.model INTO v_far_model FROM django_content_type c WHERE c.id = v_far.termination_type_id AND c.app_label = 'dcim';
    -- One query per kind of far end, each on its own index (a CASE in the condition hides them).
    IF v_far_model = 'frontport' THEN
      RETURN QUERY
        SELECT x.id, 'in'::text, NULL::int4range, t.cable_id, NULL::bigint, NULL::bigint, NULL::bigint, NULL::bigint
        FROM netbox_dwdm_deviceormoduleopticalpin x
        WHERE x.front_port_id = v_far.termination_id AND x.position = v_far_position AND x.direction IN ('in', 'bidi');
    ELSIF v_far_model = 'rearport' THEN
      RETURN QUERY
        SELECT x.id, 'in'::text, NULL::int4range, t.cable_id, NULL::bigint, NULL::bigint, NULL::bigint, NULL::bigint
        FROM netbox_dwdm_deviceormoduleopticalpin x
        WHERE x.rear_port_id = v_far.termination_id AND x.position = v_far_position AND x.direction IN ('in', 'bidi');
    ELSIF v_far_model = 'interface' THEN
      RETURN QUERY
        SELECT x.id, 'in'::text, NULL::int4range, t.cable_id, NULL::bigint, NULL::bigint, NULL::bigint, NULL::bigint
        FROM netbox_dwdm_deviceormoduleopticalpin x
        WHERE x.interface_id = v_far.termination_id AND x.position = v_far_position AND x.direction IN ('in', 'bidi');
    END IF;
    RETURN;
  END IF;

  IF r.pin_id IS NOT NULL AND p.connector <> '' THEN
    IF r.module_bay_id IS NOT NULL THEN
      -- A chassis pin facing a bay: into the card installed there, on the same connector.
      RETURN QUERY
        SELECT x.id, 'in'::text, NULL::int4range, NULL::bigint, NULL::bigint, NULL::bigint, NULL::bigint, m.id
        FROM dcim_module m
        JOIN netbox_dwdm_deviceormoduleopticalpin x ON x.module_id = m.id
        JOIN netbox_dwdm_deviceormoduletypeopticalpin q
          ON q.id = x.pin_id AND q.module_bay_template_id IS NULL AND q.connector = p.connector AND q.direction IN ('in', 'bidi')
        WHERE m.module_bay_id = r.module_bay_id;
    ELSIF r.module_id IS NOT NULL AND p.module_bay_template_id IS NULL THEN
      -- A card's connector: into the pin its parent has on the bay it is in, same connector.
      RETURN QUERY
        SELECT x.id, 'in'::text, NULL::int4range, NULL::bigint, NULL::bigint, NULL::bigint, NULL::bigint, m.id
        FROM dcim_module m
        JOIN netbox_dwdm_deviceormoduleopticalpin x ON x.module_bay_id = m.module_bay_id
        JOIN netbox_dwdm_deviceormoduletypeopticalpin q
          ON q.id = x.pin_id AND q.connector = p.connector AND q.direction IN ('in', 'bidi')
        WHERE m.id = r.module_id;
    END IF;
  END IF;
END $$;


-- Everything light reaches from a set of rows, downstream, with the range that gets there: for
-- tests (parity with trace.py) and for saying how far a service's light goes.
CREATE OR REPLACE FUNCTION netbox_dwdm_optical_reach(p_rows bigint[], p_headings text[], p_range int4range)
RETURNS TABLE (row_id bigint, heading text, rng int4range)
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
  WITH RECURSIVE reach (row_id, heading, rng) AS (
    SELECT s.row_id, s.heading, p_range FROM unnest(p_rows, p_headings) AS s (row_id, heading)
    UNION
    SELECT n.next_row, n.next_heading, reach.rng * COALESCE(n.pass, '(,)'::int4range)
    FROM reach, LATERAL netbox_dwdm_optical_next(reach.row_id, reach.heading) AS n
    WHERE NOT isempty(reach.rng * COALESCE(n.pass, '(,)'::int4range))
  )
  SELECT row_id, heading, rng FROM reach
$$;

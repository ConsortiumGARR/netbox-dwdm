-- Path computation (docs/design/path-computation.md §3.3): where light would go, read only. The same
-- edges as the claims (netbox_dwdm_optical_next()), plus cross-connects that do not exist yet, in one
-- query. Nothing is written: routing.py checks what comes back against the claims. Loaded once by
-- migration 0002, last of the 0002_*.sql files.
--
-- From each start (an installed row, its heading, a range, and where that light leaves: the far
-- end's front port and position, or none), every row the light reaches, as a tree: each row comes
-- with the path of rows from its start, so its parent is the row before. A row already on the path
-- is returned (marked `looped`: the light would reach it twice) and not followed; a row where its
-- light leaves is returned and not followed. `p_limit` bounds the answer.
--
-- Hypothetical cross-connects: from an `in` row to an `out` row, passing [lo, hi) (NULL: all), the
-- passbands already applied by the caller; `via_new` is the 1-based index of the one crossed.

-- What routing.py needs to know of installed rows: where they are, what block they are on.
CREATE OR REPLACE FUNCTION netbox_dwdm_rows_for_routing(p_rows bigint[])
RETURNS TABLE (
  id bigint, device_id bigint, module_id bigint, pin_id bigint, front_port_id bigint, port_position int,
  direction text, block_id bigint, block_type text, grid text, passband_start int, passband_end int,
  host_device_id bigint, site_id bigint
)
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
  SELECT r.id, r.device_id, r.module_id, r.pin_id, r.front_port_id, r.position, r.direction,
         p.optical_block_id, b.block_type, b.grid, p.passband_start, p.passband_end,
         COALESCE(r.device_id, m.device_id), COALESCE(d.site_id, md.site_id)
  FROM netbox_dwdm_deviceormoduleopticalpin r
  LEFT JOIN netbox_dwdm_deviceormoduletypeopticalpin p ON p.id = r.pin_id
  LEFT JOIN netbox_dwdm_opticalblock b ON b.id = p.optical_block_id
  LEFT JOIN dcim_device d ON d.id = r.device_id
  LEFT JOIN dcim_module m ON m.id = r.module_id
  LEFT JOIN dcim_device md ON md.id = m.device_id
  WHERE r.id = ANY (p_rows)
$$;


CREATE OR REPLACE FUNCTION netbox_dwdm_light_through(
  p_rows bigint[], p_headings text[], p_lo int[], p_hi int[], p_stop_ports bigint[], p_stop_positions int[],
  p_xc_in bigint[], p_xc_out bigint[], p_xc_lo int[], p_xc_hi int[], p_limit int DEFAULT 200000
)
RETURNS TABLE (
  start int, path bigint[], row_id bigint, heading text, lo int, hi int,
  via_cable bigint, via_port_mapping bigint, via_link bigint, via_cross_connect bigint, via_module bigint,
  via_new int, looped boolean, stopped boolean,
  -- what routing needs of the row (netbox_dwdm_rows_for_routing), and the claims on it, in the same answer
  r_device_id bigint, r_module_id bigint, r_pin_id bigint, r_front_port_id bigint, r_position int,
  r_direction text, r_block_id bigint, r_block_type text, r_grid text, r_passband_start int, r_passband_end int,
  r_host_device_id bigint, r_site_id bigint,
  c_lo int[], c_hi int[], c_service bigint[], c_from_a boolean[], c_heading text[]
)
LANGUAGE plpgsql STABLE SET search_path FROM CURRENT SET plan_cache_mode = force_generic_plan SET jit = off AS $$
-- PL/pgSQL, not SQL, with a generic plan: planned once for the session (an SQL function is planned on
-- every call, and a custom plan of this query costs more than following the light); no JIT (the
-- estimates are far above what one segment costs, and compiling would take most of the time).
#variable_conflict use_column
BEGIN
  RETURN QUERY
  WITH RECURSIVE
  starts AS (
    SELECT s.n::int AS start, s.row_id, s.heading, int4range(s.lo, s.hi) AS rng, s.stop_port, s.stop_position
    FROM unnest(p_rows, p_headings, p_lo, p_hi, p_stop_ports, p_stop_positions)
      WITH ORDINALITY AS s (row_id, heading, lo, hi, stop_port, stop_position, n)
  ),
  hypothetical AS (
    SELECT h.n::int AS n, h.in_row, h.out_row, COALESCE(int4range(h.lo, h.hi), '(,)'::int4range) AS pass
    FROM unnest(p_xc_in, p_xc_out, p_xc_lo, p_xc_hi) WITH ORDINALITY AS h (in_row, out_row, lo, hi, n)
  ),
  light AS (
    SELECT st.start, ARRAY[st.row_id] AS path, st.row_id,
           CASE WHEN r.direction = 'bidi' THEN st.heading END AS heading, st.rng,
           NULL::bigint AS via_cable, NULL::bigint AS via_port_mapping, NULL::bigint AS via_link,
           NULL::bigint AS via_cross_connect, NULL::bigint AS via_module, NULL::int AS via_new,
           false AS looped,
           (r.front_port_id = st.stop_port AND r.position = st.stop_position
            AND (r.direction = 'out' OR (r.direction = 'bidi' AND st.heading = 'out'))) IS TRUE AS stopped,
           st.stop_port, st.stop_position
    FROM starts st JOIN netbox_dwdm_deviceormoduleopticalpin r ON r.id = st.row_id
    UNION ALL
    SELECT l.start, l.path || n.next_row, n.next_row,
           CASE WHEN r.direction = 'bidi' THEN n.next_heading END, l.rng * n.pass,
           n.via_cable, n.via_port_mapping, n.via_link, n.via_cross_connect, n.via_module, n.via_new,
           n.next_row = ANY (l.path),
           (r.front_port_id = l.stop_port AND r.position = l.stop_position
            AND (r.direction = 'out' OR (r.direction = 'bidi' AND n.next_heading = 'out'))) IS TRUE,
           l.stop_port, l.stop_position
    FROM light l
    CROSS JOIN LATERAL (
      SELECT o.next_row, o.next_heading, COALESCE(o.pass, '(,)'::int4range) AS pass,
             o.via_cable, o.via_port_mapping, o.via_link, o.via_cross_connect, o.via_module, NULL::int AS via_new
      FROM netbox_dwdm_optical_next(l.row_id, l.heading) o
      UNION ALL
      SELECT h.out_row, 'out', h.pass, NULL, NULL, NULL, NULL, NULL, h.n
      FROM hypothetical h
      WHERE h.in_row = l.row_id AND l.heading IS DISTINCT FROM 'out'
    ) n
    -- one row by its key: OFFSET 0 keeps the planner from hashing the whole table on every call
    CROSS JOIN LATERAL (
      SELECT r0.front_port_id, r0.position, r0.direction FROM netbox_dwdm_deviceormoduleopticalpin r0
      WHERE r0.id = n.next_row OFFSET 0
    ) r
    WHERE NOT l.looped AND NOT l.stopped AND NOT isempty(l.rng * n.pass)
  )
  SELECT l.start, l.path, l.row_id, l.heading::text, lower(l.rng)::int, upper(l.rng)::int,
         l.via_cable, l.via_port_mapping, l.via_link, l.via_cross_connect, l.via_module, l.via_new, l.looped, l.stopped,
         i.device_id, i.module_id, i.pin_id, i.front_port_id, i.port_position::int, i.direction::text, i.block_id,
         i.block_type::text, i.grid::text, i.passband_start::int, i.passband_end::int, i.host_device_id,
         i.site_id, c.lo::int[], c.hi::int[], c.service::bigint[], c.from_a, c.heading::text[]
  FROM (SELECT * FROM light LIMIT p_limit) l
  CROSS JOIN LATERAL (
    -- as netbox_dwdm_rows_for_routing(), written out: a function with SET is not inlined
    SELECT r.device_id, r.module_id, r.pin_id, r.front_port_id, r.position AS port_position, r.direction,
           p.optical_block_id AS block_id, b.block_type, b.grid, p.passband_start, p.passband_end,
           COALESCE(r.device_id, m.device_id) AS host_device_id, COALESCE(d.site_id, md.site_id) AS site_id
    FROM netbox_dwdm_deviceormoduleopticalpin r
    LEFT JOIN netbox_dwdm_deviceormoduletypeopticalpin p ON p.id = r.pin_id
    LEFT JOIN netbox_dwdm_opticalblock b ON b.id = p.optical_block_id
    LEFT JOIN dcim_device d ON d.id = r.device_id
    LEFT JOIN dcim_module m ON m.id = r.module_id
    LEFT JOIN dcim_device md ON md.id = m.device_id
    WHERE r.id = l.row_id
    OFFSET 0
  ) i
  CROSS JOIN LATERAL (
    SELECT array_agg(x.frequency_start) AS lo, array_agg(x.frequency_end) AS hi,
           array_agg(x.spectrum_service_id) AS service, array_agg(x.from_a) AS from_a, array_agg(x.heading) AS heading
    FROM netbox_dwdm_spectrumclaim x WHERE x.pin_id = l.row_id
  ) c;
END $$;


-- The `out` rows of the switching blocks of some units, with what routing needs of them and their
-- claims: the options at a switch (routing.py, Network.prefetch). PL/pgSQL for a plan kept for the
-- session; the units' rows by their own indexes.
CREATE OR REPLACE FUNCTION netbox_dwdm_switch_outs(p_devices bigint[], p_modules bigint[], p_blocks bigint[])
RETURNS TABLE (
  id bigint, block_id bigint, device_id bigint, module_id bigint, pin_id bigint, front_port_id bigint,
  port_position int, direction text, block_type text, grid text, passband_start int, passband_end int,
  host_device_id bigint, site_id bigint,
  c_lo int[], c_hi int[], c_service bigint[], c_from_a boolean[], c_heading text[]
)
LANGUAGE plpgsql STABLE SET search_path FROM CURRENT SET plan_cache_mode = force_generic_plan SET jit = off AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
  SELECT r.id, p.optical_block_id, r.device_id, r.module_id, r.pin_id, r.front_port_id, r.position::int,
         r.direction::text, b.block_type::text, b.grid::text, p.passband_start::int, p.passband_end::int,
         COALESCE(r.device_id, m.device_id), COALESCE(d.site_id, md.site_id),
         c.lo::int[], c.hi::int[], c.service::bigint[], c.from_a, c.heading::text[]
  FROM (
    SELECT x.* FROM netbox_dwdm_deviceormoduleopticalpin x WHERE x.device_id = ANY (p_devices)
    UNION ALL
    SELECT x.* FROM netbox_dwdm_deviceormoduleopticalpin x WHERE x.module_id = ANY (p_modules)
  ) r
  JOIN netbox_dwdm_deviceormoduletypeopticalpin p ON p.id = r.pin_id
  JOIN netbox_dwdm_opticalblock b ON b.id = p.optical_block_id
  LEFT JOIN dcim_device d ON d.id = r.device_id
  LEFT JOIN dcim_module m ON m.id = r.module_id
  LEFT JOIN dcim_device md ON md.id = m.device_id
  CROSS JOIN LATERAL (
    SELECT array_agg(x.frequency_start) AS lo, array_agg(x.frequency_end) AS hi,
           array_agg(x.spectrum_service_id) AS service, array_agg(x.from_a) AS from_a, array_agg(x.heading) AS heading
    FROM netbox_dwdm_spectrumclaim x WHERE x.pin_id = r.id
  ) c
  WHERE p.optical_block_id = ANY (p_blocks) AND p.direction = 'out'
  ORDER BY r.id;
END $$;

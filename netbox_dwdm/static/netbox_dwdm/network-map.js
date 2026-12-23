/*
 * The network map (docs/map.md): sites where NetBox says they are, one line per pair of sites
 * joined by fibres, and the way of a service. Drawn with Leaflet from the page's JSON
 * (network_map.py). Names come from people: they are written as text, never as HTML.
 */
(function () {
  "use strict";

  const SITE = 18; // px, a site's dot
  const PANEL = 392; // px, the panel and its margin (site-diagram.css)
  const MAX_FIT_ZOOM = 12;

  function el(tag, cls, ...children) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    node.append(...children.filter((c) => c !== null && c !== undefined && c !== ""));
    return node;
  }

  function link(href, content, cls) {
    const a = el("a", cls, content);
    a.href = href;
    return a;
  }

  const count = (n, one, many) => `${n} ${n === 1 ? one : many || `${one}s`}`;

  function draw(container) {
    const data = JSON.parse(document.getElementById(container.dataset.dwdmNetworkMap).textContent);
    const { service, tiles } = data;
    const panel = document.getElementById("dwdm-map-panel");
    const sites = new Map(data.sites.map((s) => [s.id, s]));
    const unplaced = data.sites.filter((s) => !s.position);
    const lines = data.lines.map((l) => ({ ...l, ends: l.sites.map((id) => sites.get(id)) }));
    const drawn = lines.filter((l) => l.ends.every((s) => s.position));
    const wayCables = new Set(service ? service.cables : []);
    const waySites = new Set(service ? service.sites : []);
    const onWay = (l) => l.cables.some((c) => wayCables.has(c.id));

    const map = L.map(container, { minZoom: 2, maxZoom: 19, zoomControl: false }).setView([20, 0], 2);
    L.control.zoom({ position: "bottomleft" }).addTo(map);
    map.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
    if (tiles) {
      L.tileLayer(tiles.url, {
        attribution: tiles.attribution,
        maxZoom: 19,
        // NetBox's pages send no Referer to other sites, and OpenStreetMap wants one: the origin only.
        referrerPolicy: "strict-origin-when-cross-origin",
      }).addTo(map);
    }
    container.classList.toggle("dwdm-map-lit", !!service);

    // -- The panel ---------------------------------------------------------------------------------

    function show(title, subtitle, ...content) {
      panel.replaceChildren(el("div", "card-body", el("h3", "card-title mb-1", title), el("div", "text-secondary mb-3", subtitle), ...content));
      panel.parentElement.scrollTop = 0;
    }

    function list(items) {
      return el("ul", "list-unstyled mb-0", ...items);
    }

    function sitePanel(site) {
      show(
        link(site.url, site.name), "Site",
        el("p", "", link(site.diagram_url, "Site diagram", "btn btn-sm btn-primary")),
        site.devices.length ? list(site.devices.map((d) => {
          const badge = el("span", "badge me-2", " ");
          badge.style.backgroundColor = `#${d.color}`;
          return el("li", "mb-1", badge, link(d.url, d.name), el("span", "text-secondary", ` ${d.role}`));
        })) : "No optical hardware here.",
      );
    }

    function linePanel(line) {
      show(
        `${line.ends[0].name} ⇄ ${line.ends[1].name}`, count(line.cables.length, "cable"),
        ...line.cables.map((c) => el(
          "div", "mb-3",
          el("div", "", link(c.url, c.name), el("span", "text-secondary", ["", c.type, c.length, c.status].filter((t, i) => !i || t).join(" · "))),
          el("div", "small", `${c.a} ⇄ ${c.b}`),
          c.services.length
            ? el("div", "", el("div", "text-secondary", "Spectrum services:"), list(c.services.map((s) => {
              const a = link(s.url, s.name);
              a.title = "Light it up";
              return el("li", "", a);
            })))
            : el("div", "text-secondary", "No spectrum service on it."),
        )),
      );
    }

    function servicePanel() {
      const way = lines.filter(onWay);
      const missing = [...waySites].map((id) => sites.get(id)).filter((s) => s && !s.position);
      show(
        link(service.url, service.name), service.kind,
        el("p", "", el("span", `badge text-bg-${service.state === "complete" ? "green" : "red"}`, service.state)),
        service.issues.length ? el("ul", "ps-3", ...service.issues.map((i) => el("li", "", i))) : "",
        way.length ? list(way.map((l) => el("li", "", `${l.ends[0].name} ⇄ ${l.ends[1].name}`))) : el("p", "", "It crosses no line between sites."),
        missing.length ? el("p", "text-warning mt-2 mb-0", `Not all on the map: ${missing.map((s) => s.name).join(", ")} without coordinates.`) : "",
        el("p", "mt-3 mb-0", link(service.viewer_url, "Service viewer", "btn btn-sm btn-primary")),
      );
    }

    function unplacedPanel() {
      show(
        "Not on the map", `${count(unplaced.length, "site")} without latitude and longitude`,
        list(unplaced.map((s) => el("li", "", link(s.place_url, s.name)))),
      );
    }

    // -- Selecting ---------------------------------------------------------------------------------

    let selected = null;
    function select(node, fill) {
      if (selected) selected.classList.remove("dwdm-selected");
      selected = node;
      if (node) node.classList.add("dwdm-selected");
      if (fill) fill();
      else panel.replaceChildren(); // the panel goes with nothing in it
    }
    const letGo = () => select(null, service ? servicePanel : null);

    // -- The lines, then the sites over them -------------------------------------------------------

    for (const line of drawn) {
      const ends = line.ends.map((s) => s.position);
      const shown = L.polyline(ends, { className: `dwdm-map-line${onWay(line) ? " dwdm-on-path" : ""}`, interactive: false }).addTo(map);
      // A wide invisible line makes the thin one easy to hit.
      const hit = L.polyline(ends, { className: "dwdm-map-hit", bubblingMouseEvents: false }).addTo(map);
      hit.on("click", () => select(shown.getElement(), () => linePanel(line)));
      if (line.cables.length > 1) {
        shown.bindTooltip(`×${line.cables.length}`, { permanent: true, direction: "center", className: "dwdm-map-label" });
      }
    }

    const degree = (s) => drawn.filter((l) => l.sites.includes(s.id)).length;
    const markers = data.sites.filter((s) => s.position).map((site) => {
      const marker = L.marker(site.position, {
        title: site.name,
        icon: L.divIcon({ className: `dwdm-map-site${waySites.has(site.id) ? " dwdm-on-path" : ""}`, iconSize: [SITE, SITE] }),
      }).addTo(map);
      marker.bindTooltip(el("span", "", site.name), {
        permanent: true, direction: "right", offset: [SITE / 2, 0], className: "dwdm-map-label",
      });
      const open = () => select(marker.getElement(), () => sitePanel(site));
      marker.on("click", open);
      // Leaflet's Enter only opens its own popups.
      marker.getElement().addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          open();
        }
      });
      return { marker, rank: (waySites.has(site.id) ? 1000 : 0) + degree(site) };
    }).sort((a, b) => b.rank - a.rank);

    // Names that would cover one another give way: the service's sites first, then those with more lines.
    function declutter() {
      const taken = [];
      for (const { marker } of markers) {
        const label = marker.getTooltip().getElement();
        if (!label) continue;
        const box = label.getBoundingClientRect();
        const free = taken.every((t) => box.right < t.left || box.left > t.right || box.bottom < t.top || box.top > t.bottom);
        label.style.visibility = free ? "" : "hidden";
        if (free) taken.push(box);
      }
    }
    map.on("zoomend resize", declutter);

    // -- The page ----------------------------------------------------------------------------------

    document.getElementById("dwdm-map-status").textContent =
      data.sites.length ? `${count(data.sites.length, "site")}, ${count(lines.length, "line")}` : "No site has optical hardware yet.";
    if (unplaced.length) {
      const button = document.getElementById("dwdm-map-unplaced");
      button.textContent = `${unplaced.length} without coordinates`;
      button.classList.remove("d-none");
      button.addEventListener("click", () => select(null, unplacedPanel));
    }
    const toggle = document.querySelector("[data-dwdm-map-service]");
    toggle.addEventListener("click", () => {
      const hidden = document.getElementById("dwdm-map-form").classList.toggle("d-none");
      toggle.setAttribute("aria-expanded", String(!hidden));
    });
    document.querySelector("[data-dwdm-close]").addEventListener("click", () => select(null));
    map.on("click", letGo);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") select(null);
    });

    if (service) servicePanel();
    else if (unplaced.length) unplacedPanel();

    const placed = data.sites.filter((s) => s.position);
    const inView = placed.filter((s) => waySites.has(s.id));
    const focus = (inView.length > 1 ? inView : placed).map((s) => s.position);
    if (focus.length) {
      // Clear of the panel, open or not, where there is room beside it.
      const beside = container.clientWidth > 800 ? PANEL : 0;
      map.fitBounds(focus, { paddingTopLeft: [60, 60], paddingBottomRight: [60 + beside, 60], maxZoom: MAX_FIT_ZOOM, animate: false });
    }
    declutter();
  }

  document.querySelectorAll("[data-dwdm-network-map]").forEach(draw);
})();

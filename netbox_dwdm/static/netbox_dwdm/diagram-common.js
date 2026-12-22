/*
 * Drawing helpers shared by the plugin's diagrams (the Optical Internals tab and the site
 * diagram): SVG elements, connector paths with rounded corners and jumps over crossings, the
 * grid things snap to, the camera, and sending changes to the REST API. Exposed as `window.DwdmDiagram`; also a CommonJS module, so
 * the layout code can run outside a browser.
 */
(function (root) {
  "use strict";

  const SVG = "http://www.w3.org/2000/svg";
  const RADIUS = 8; // of a corner
  const JUMP = 5; // of the arc over a crossing
  const GRID = 20; // the dots behind a diagram; what people move snaps to them

  /* A coordinate on the grid. */
  const onGrid = (v) => Math.round(v / GRID) * GRID;

  /*
   * The grid's dots behind a diagram (the `dwdm-grid` class, optical-diagram.css), one screen
   * pixel whatever the zoom: every GRID, and a bolder one every fifth; zoomed out, only as many
   * as stay apart on the screen. `scale` is screen pixels per diagram unit and (`x`, `y`) the
   * diagram point at the background's top left.
   */
  function gridDots(node, scale, x, y) {
    let step = GRID;
    while (step * scale < 12) step *= 5;
    const at = `${-x * scale - 1}px ${-y * scale - 1}px`;
    node.style.backgroundSize = `${5 * step * scale}px ${5 * step * scale}px, ${step * scale}px ${step * scale}px`;
    node.style.backgroundPosition = `${at}, ${at}`;
  }

  function el(name, attrs, parent) {
    const node = document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, value);
    if (parent) parent.appendChild(node);
    return node;
  }

  function text(parent, x, y, content, cls, anchor) {
    const node = el("text", { x, y, class: cls || "", "text-anchor": anchor || "start", "dominant-baseline": "middle" }, parent);
    node.textContent = content;
    return node;
  }

  function link(parent, href, title) {
    const a = el("a", { href }, parent);
    if (title) el("title", {}, a).textContent = title;
    return a;
  }

  /* Drop repeated points, and middle points of straight runs. */
  function simplify(points) {
    const out = [];
    for (const p of points) {
      const last = out[out.length - 1];
      if (last && Math.abs(last.x - p.x) < 0.5 && Math.abs(last.y - p.y) < 0.5) continue;
      out.push({ x: p.x, y: p.y });
      const n = out.length;
      if (n >= 3) {
        const [a, b, c] = out.slice(n - 3);
        if ((Math.abs(a.x - b.x) < 0.5 && Math.abs(b.x - c.x) < 0.5) || (Math.abs(a.y - b.y) < 0.5 && Math.abs(b.y - c.y) < 0.5)) {
          out.splice(n - 2, 1);
        }
      }
    }
    return out;
  }

  /* Where a horizontal segment of one connector crosses a vertical segment of another. */
  function crossings(connectors) {
    const horizontal = [], vertical = [];
    for (const c of connectors) {
      c.jumps = c.points.slice(1).map(() => []);
      for (let i = 0; i + 1 < c.points.length; i++) {
        const a = c.points[i], b = c.points[i + 1];
        if (Math.abs(a.y - b.y) < 0.5) horizontal.push({ c, i, y: a.y, x0: Math.min(a.x, b.x), x1: Math.max(a.x, b.x) });
        else vertical.push({ c, x: a.x, y0: Math.min(a.y, b.y), y1: Math.max(a.y, b.y) });
      }
    }
    const room = RADIUS + JUMP;
    for (const h of horizontal) {
      for (const v of vertical) {
        if (v.c === h.c) continue;
        if (v.x > h.x0 + room && v.x < h.x1 - room && h.y > v.y0 + 1 && h.y < v.y1 - 1) h.c.jumps[h.i].push(v.x);
      }
    }
  }

  /* The SVG path of a connector: rounded corners, and an arc over each crossing. */
  function pathOf(points, jumps) {
    const n = points.length;
    if (n < 2) return "";
    const toward = (a, b, d) => {
      const len = Math.hypot(b.x - a.x, b.y - a.y) || 1;
      return { x: a.x + ((b.x - a.x) * d) / len, y: a.y + ((b.y - a.y) * d) / len };
    };
    const radius = [0];
    for (let i = 1; i < n - 1; i++) {
      const before = Math.hypot(points[i].x - points[i - 1].x, points[i].y - points[i - 1].y);
      const after = Math.hypot(points[i + 1].x - points[i].x, points[i + 1].y - points[i].y);
      radius.push(Math.min(RADIUS, before / 2, after / 2));
    }
    radius.push(0);

    let d = `M${points[0].x},${points[0].y}`;
    for (let i = 0; i + 1 < n; i++) {
      const a = points[i], b = points[i + 1];
      const end = i + 1 === n - 1 ? b : toward(b, a, radius[i + 1]);
      if (Math.abs(a.y - b.y) < 0.5 && jumps && jumps[i].length) {
        const dir = b.x > a.x ? 1 : -1;
        const xs = [...jumps[i]].sort((p, q) => (p - q) * dir);
        for (const x of xs) {
          d += ` L${x - dir * JUMP},${a.y} A${JUMP},${JUMP} 0 0 ${dir > 0 ? 1 : 0} ${x + dir * JUMP},${a.y}`;
        }
      }
      d += ` L${end.x},${end.y}`;
      if (i + 1 < n - 1 && radius[i + 1] > 0) {
        const c = points[i + 2];
        const after = toward(b, c, radius[i + 1]);
        const turn = (b.x - a.x) * (c.y - b.y) - (b.y - a.y) * (c.x - b.x);
        d += ` A${radius[i + 1]},${radius[i + 1]} 0 0 ${turn > 0 ? 1 : 0} ${after.x},${after.y}`;
      }
    }
    return d;
  }

  /*
   * The page's CSRF token: NetBox puts it in every page as `window.CSRF_TOKEN`. Its cookie is
   * HttpOnly, so a `csrftoken` cookie the page can read belongs to another app on the same host.
   */
  function csrfToken() {
    if (root.CSRF_TOKEN) return root.CSRF_TOKEN;
    const input = document.querySelector("input[name=csrfmiddlewaretoken]");
    return input ? input.value : "";
  }

  function errorText(body) {
    if (!body || typeof body !== "object") return String(body);
    if (body.detail) return body.detail;
    return Object.entries(body)
      // `__all__`: about the object, not one of its fields.
      .map(([field, messages]) => `${field === "__all__" ? "" : `${field.replaceAll("_", " ")}: `}${[].concat(messages).join(" ")}`)
      .join("\n");
  }

  /*
   * Send a change to the REST API. Resolves with the response body; rejects with a message
   * written from the API's reasons.
   */
  async function send(url, method, body) {
    const response = await fetch(url, {
      method,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRFToken": csrfToken() },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (response.ok) return response.status === 204 ? null : response.json();
    const reason = await response.json().catch(() => response.statusText);
    throw new Error(errorText(reason));
  }

  /*
   * A diagram's camera, as on a whiteboard: the drawing is moved and zoomed in place (the SVG's
   * viewBox), the canvas keeps its size. Dragging the background (`pan`, which the diagram calls
   * where a press is not on something it moves), or with the middle button, or with Space held,
   * moves the view; the wheel scrolls it; Ctrl + wheel or a pinch zooms about the pointer. The
   * zoom buttons, the keys, the help and the map of the whole are the same on every diagram.
   *
   * `container` is what the SVG fills; the map of the whole goes in its parent. Options: `svg()`
   * the drawing; `extent()` its box ({x, y, w, h}); `focus()` the box of what is selected;
   * `onView(cam)` what else follows the view; `keys(event)` whether a key is for this diagram;
   * `controls` holds the zoom buttons (`data-dwdm-zoom`) and the help's button (`data-dwdm-help`,
   * the help being what its `aria-controls` names).
   */
  function camera(container, options) {
    const { svg, extent, focus = () => null, onView = () => {}, keys = () => true, controls = document } = options;
    const clamp = (s) => Math.min(4, Math.max(0.03, s));
    const zoomLevel = controls.querySelector("[data-dwdm-zoom=reset]");
    const helpButton = controls.querySelector("[data-dwdm-help]");
    const help = helpButton && document.getElementById(helpButton.getAttribute("aria-controls"));
    const mini = el("svg", { class: "dwdm-minimap dwdm-hidden" }, container.parentElement);
    let miniView = null;
    let pan = null; // a drag of the view
    let panned = false; // the click that ends it selects nothing
    const view = { cam: null, space: false }; // cam: the drawing's point at the canvas's top left corner, and the scale

    function apply() {
      const cam = view.cam, drawing = svg();
      if (!cam || !drawing) return;
      const cw = container.clientWidth || 1, ch = container.clientHeight || 1;
      drawing.setAttribute("viewBox", `${cam.x} ${cam.y} ${cw / cam.s} ${ch / cam.s}`);
      gridDots(container, cam.s, cam.x, cam.y);
      if (zoomLevel) zoomLevel.textContent = `${Math.round(cam.s * 100)}%`;
      const box = extent();
      if (miniView && box) {
        Object.entries({ x: cam.x, y: cam.y, width: cw / cam.s, height: ch / cam.s }).forEach(([k, v]) => miniView.setAttribute(k, v));
        // The map of the whole only while the whole is not in view.
        const whole = cam.x <= box.x && cam.y <= box.y && cam.x + cw / cam.s >= box.x + box.w && cam.y + ch / cam.s >= box.y + box.h;
        mini.classList.toggle("dwdm-hidden", whole);
      }
      onView(cam);
    }

    // The box shown whole in the canvas, centred, at most at `max`.
    function show(box, max, margin = 0.92) {
      const cw = container.clientWidth || 1, ch = container.clientHeight || 1;
      const s = clamp(Math.min(max, Math.min(cw / Math.max(box.w, 1), ch / Math.max(box.h, 1)) * margin));
      view.cam = { s, x: box.x + box.w / 2 - cw / s / 2, y: box.y + box.h / 2 - ch / s / 2 };
      apply();
    }
    const fit = () => extent() && show(extent(), 1, 0.96);
    const zoomTo = () => {
      const box = focus();
      if (box) show(box, 1.5, 0.8);
    };

    function zoomAt(px, py, factor) {
      const cam = view.cam;
      if (!cam) return;
      const s = clamp(cam.s * factor);
      const x = cam.x + px / cam.s, y = cam.y + py / cam.s;
      view.cam = { s, x: x - px / s, y: y - py / s };
      apply();
    }
    const zoomCentre = (factor) => zoomAt(container.clientWidth / 2, container.clientHeight / 2, factor);

    // The drawing's point under the pointer.
    const point = (event) => {
      const box = container.getBoundingClientRect();
      return { x: view.cam.x + (event.clientX - box.left) / view.cam.s, y: view.cam.y + (event.clientY - box.top) / view.cam.s };
    };
    // A press that moves the view: the middle button, or Space held.
    const pans = (event) => event.button === 1 || (event.button === 0 && view.space);

    function startPan(event) {
      if (!view.cam) return;
      pan = { x: event.clientX, y: event.clientY, cam: { ...view.cam }, moved: false };
      event.preventDefault();
    }
    window.addEventListener("pointermove", (event) => {
      if (!pan) return;
      const dx = event.clientX - pan.x, dy = event.clientY - pan.y;
      if (!pan.moved && Math.hypot(dx, dy) < 4) return;
      pan.moved = true;
      container.classList.add("dwdm-panning");
      view.cam = { ...pan.cam, x: pan.cam.x - dx / pan.cam.s, y: pan.cam.y - dy / pan.cam.s };
      apply();
    });
    window.addEventListener("pointerup", () => {
      if (!pan) return;
      if (pan.moved) {
        panned = true;
        setTimeout(() => (panned = false));
      }
      pan = null;
      container.classList.remove("dwdm-panning");
    });
    container.addEventListener("click", (event) => {
      if (!panned) return;
      event.stopPropagation();
      event.preventDefault();
    }, true);

    container.addEventListener("wheel", (event) => {
      if (!view.cam) return;
      event.preventDefault();
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? container.clientHeight : 1;
      if (event.ctrlKey || event.metaKey) {
        // A pinch comes as small steps, a mouse wheel's notch as a large one.
        const dy = event.deltaY * unit;
        const box = container.getBoundingClientRect();
        zoomAt(event.clientX - box.left, event.clientY - box.top, Math.exp(-dy * (Math.abs(dy) >= 50 ? 0.002 : 0.01)));
        return;
      }
      const sideways = event.shiftKey && !event.deltaX;
      const dx = (sideways ? event.deltaY : event.deltaX) * unit, dy = (sideways ? 0 : event.deltaY) * unit;
      view.cam = { ...view.cam, x: view.cam.x + dx / view.cam.s, y: view.cam.y + dy / view.cam.s };
      apply();
    }, { passive: false });

    new ResizeObserver(() => apply()).observe(container);

    controls.querySelectorAll("[data-dwdm-zoom]").forEach((button) =>
      button.addEventListener("click", () => {
        if (!view.cam) return;
        const how = button.dataset.dwdmZoom;
        if (how === "fit") fit();
        else zoomCentre(how === "in" ? 1.25 : how === "out" ? 1 / 1.25 : 1 / view.cam.s);
      })
    );
    if (helpButton && help) helpButton.addEventListener("click", () => help.classList.toggle("d-none"));

    const typing = (target) => Boolean(target.closest && target.closest("input, textarea, select, [contenteditable]"));
    document.addEventListener("keydown", (event) => {
      if (typing(event.target) || !keys(event)) return;
      const mod = event.ctrlKey || event.metaKey;
      if (event.key === "Escape") {
        if (help) help.classList.add("d-none");
        return;
      }
      if (!view.cam) return;
      if (mod && (event.key === "=" || event.key === "+")) zoomCentre(1.25);
      else if (mod && event.key === "-") zoomCentre(1 / 1.25);
      else if (mod && event.key === "0") zoomCentre(1 / view.cam.s);
      else if (mod || event.altKey) return;
      else if (event.shiftKey && event.code === "Digit1") fit();
      else if ((event.shiftKey && event.code === "Digit2") || (!event.shiftKey && event.key.toLowerCase() === "f")) zoomTo();
      else if (event.key === "?" && help) help.classList.toggle("d-none");
      else if (event.key === " " && !event.target.closest("button, a")) {
        if (!event.repeat) {
          view.space = true;
          container.classList.add("dwdm-pan-ready");
        }
      } else return;
      event.preventDefault();
    });
    document.addEventListener("keyup", (event) => {
      if (event.key !== " ") return;
      view.space = false;
      container.classList.remove("dwdm-pan-ready");
    });

    /* The map of the whole, bottom right: what `shapes(map)` draws in it, and the view; a click or a drag moves the view there. */
    function minimap(shapes) {
      mini.replaceChildren();
      miniView = null;
      const box = extent();
      if (!box) return;
      const width = 200, height = Math.round(Math.min(160, Math.max(60, (width * box.h) / Math.max(box.w, 1))));
      Object.entries({ width, height, viewBox: `${box.x} ${box.y} ${box.w} ${box.h}` }).forEach(([k, v]) => mini.setAttribute(k, v));
      shapes(mini);
      miniView = el("rect", { class: "dwdm-mini-view" }, mini);
      apply();
    }
    let miniDrag = false;
    const miniGo = (event) => {
      const p = new DOMPoint(event.clientX, event.clientY).matrixTransform(mini.getScreenCTM().inverse());
      const cw = container.clientWidth, ch = container.clientHeight;
      view.cam = { ...view.cam, x: p.x - cw / view.cam.s / 2, y: p.y - ch / view.cam.s / 2 };
      apply();
    };
    mini.addEventListener("pointerdown", (event) => {
      if (!view.cam) return;
      miniDrag = true;
      mini.setPointerCapture(event.pointerId);
      miniGo(event);
    });
    mini.addEventListener("pointermove", (event) => miniDrag && miniGo(event));
    mini.addEventListener("pointerup", () => (miniDrag = false));

    return Object.assign(view, { apply, show, fit, zoomTo, point, pans, pan: startPan, minimap });
  }

  const api = { el, text, link, simplify, crossings, pathOf, csrfToken, errorText, send, camera, gridDots, onGrid, RADIUS, JUMP, GRID };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.DwdmDiagram = api;
})(typeof window !== "undefined" ? window : globalThis);

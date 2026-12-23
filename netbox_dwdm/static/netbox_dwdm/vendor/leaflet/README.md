# Leaflet (vendored)

`leaflet.js`, `leaflet.css` and `images/` are from `dist/` of [Leaflet](https://github.com/Leaflet/Leaflet) 1.9.4 (npm `leaflet@1.9.4`), unmodified. It draws the network map (`../../network-map.js`).

It is licensed under the BSD 2-Clause License, see `LICENSE`. It is vendored rather than loaded from a CDN so that NetBox installations without internet access work.

To update it: `npm pack leaflet@<version>`, copy those files and `package/LICENSE` here, and change the version above.

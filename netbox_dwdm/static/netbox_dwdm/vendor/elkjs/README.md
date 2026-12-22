# elkjs (vendored)

`elk.bundled.js` is `lib/elk.bundled.js` from [elkjs](https://github.com/kieler/elkjs) 0.12.2 (npm `elkjs@0.12.2`), unmodified. It lays out the Optical Internals diagram (`../../optical-diagram.js`).

It is licensed under the Eclipse Public License 2.0 (or GPL-3.0-or-later), see `LICENSE.md`; the rest of netbox-dwdm is Apache-2.0. It is vendored rather than loaded from a CDN so that NetBox installations without internet access work.

To update it: `npm pack elkjs@<version>`, copy `package/lib/elk.bundled.js` and `package/LICENSE.md` here, and change the version above.

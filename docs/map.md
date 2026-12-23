# Network map

**DWDM → Network → Network map** draws the optical network on a map: a dot for each site, a line
between two sites joined by fibre. It is worked out from NetBox's rows each time the page loads;
nothing is stored.

## What is drawn

- **Sites**: those with a device, or a module in it, whose type has optical pins or transceivers, and
  those a line ends at (a patch panel on the way). They are where their **latitude** and
  **longitude** say, on the site's own page. Sites without them are not on the map: the button in
  the bar above it lists them, each linked to where they are filled in. Two sites with the same
  coordinates are drawn one over the other.
- **Lines**: the cables from one site to another with a front or rear port at an end, of fibre or of
  no type given. Cables between the same two sites are one line, with their count (`×2`). A line is
  straight: it does not follow the fibre's real route. NetBox circuits are not drawn.

Where names would cover one another, some are left out: zoom in, or point at the site.

## Selecting

- **A site**: its optical devices, and the **Site diagram** button, which opens its
  [site diagram](diagram.md).
- **A line**: its cables, with their ends, type, length, and status when they are not connected, and
  the spectrum services whose light is on each (its [spectrum claims](models/spectrumclaim.md)).
  Click a service to light it up.
- **Esc**, the ×, or a click on the background lets go.

## Lighting up a service

Pick a spectrum service, a transport signal or a digital service under **Light up a service**: the
lines and sites on its way stand out, and the panel says its state, what is wrong with it, and links
to the [service viewer](diagram.md#service-viewer). The URL names the service
(`?opticalspectrumservice=12`), so a link shows it to someone else.

Only what you may view is drawn.

## The background

The map's images come from OpenStreetMap by default, fetched by each user's browser: OpenStreetMap
sees the user's address, NetBox's address (it asks for it) and the area looked at. Its
[tile usage policy](https://operations.osmfoundation.org/policies/tiles/) is for light use. To use
another tile server, or none, see `map_tile_url` in [Configuration](configuration.md). Without
internet access the sites and lines are drawn all the same, on a plain background.

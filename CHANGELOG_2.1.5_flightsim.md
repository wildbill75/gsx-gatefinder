## Version 2.1.5

### 🛣️ Taxi Route Builder
- **Your picks stay yours:** click taxiways on the map in the order you want. Click a green badge again to remove it, or click a pill to remove that exact step.
- **No more silent changes:** a taxiway that cannot be used on the route stays visible and is flagged in amber (`!`). Your picks are kept when you change runway, and BeyondATC / SayIntentions no longer overwrite them until you press **Auto**.
- **Fast clicks:** several clicks in a row (mouse, tablet or VR) are now applied in order.
- **More badges:** named taxilanes and short connectors now get a clickable badge. When a badge and a runway threshold overlap, the closest one wins.
- **Fixed invisible click zones** left behind after a zoom or a pan, which could select a random taxiway.

### 🗺️ Routing
- The route is no longer cut off when it runs along another runway before reaching yours.
- Departure routes are much less likely to stop early at a mid-field crossing or a far exit.
- Routes prefer named taxiways over unnamed apron shortcuts, and follow your picks even when they first head away from the runway or the stand.

### 🅿️ Stands & Gates
- **Many more stands found:** MSFS parking positions are now read from all scenery layers (base sim, World Updates, streamed packages and Community add-ons), including GA, cargo and new apron areas.
- **MSFS stand number first:** when your GSX profile or scenery uses another name, both are shown, for example `STAND 218 (Gate C25)`.
- The manual stand picker lists these stands and can be searched by either name.
- Better airport names (for example `EVRA - Riga Intl`).
- Added airline data for **London Stansted (EGSS)**.

### 📱 Panel, EFB & Web EFB
- The map re-frames itself when you resize the window or rotate your tablet, and keeps your zoom.
- Phone layout: departure and arrival no longer overlap.
- With larger text (125 % and more), buttons now wrap instead of leaving the screen.
- Fenix EFB: **Clear** and **Auto** buttons are twice as tall.
- **Open Web EFB** now opens the local address on your PC. Tablets and phones still use the network address (Copy URL or QR code).

### 🐛 Stability
- Fixed a memory leak that grew for as long as GateFinder was running.
- Airline logos no longer disappear from the app header.
- Fixed a crash when repositioning to a gate without coordinates.
- From this version on, the built-in updater keeps your downloaded taxi charts and no longer leaves a half-installed update if GateFinder is still running.

### 🔒 Security
- The built-in web server now refuses requests coming from other websites open in your browser.
- Names coming from online maps, GSX profiles and SimBrief are always displayed as plain text.
- Airline logos are now downloaded with server certificate verification.

### 📦 Installation
- **New:** a classic installer (English / French), no administrator rights needed. Updating an installed version keeps your settings.
- **After updating,** reinstall the in-sim panel from GateFinder (**Install MSFS EFB** and, if you use it, **Install Fenix EFB**), then restart your flight.

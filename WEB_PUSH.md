# Background bird alerts

Use **Settings → Notifications → Background bird alerts** to receive notifications with the journal closed. This is optional and off by default. The existing page-open discovery setting still works without signing in on a trusted network.

1. Install the project dependencies on the Pi. The regular installer includes [pywebpush](https://pypi.org/project/pywebpush/).
2. Set up family access and sign in as **owner**. This prevents other devices on an open LAN enrolling for private alerts. Open the journal over HTTPS, for example its private Tailscale Serve address. Localhost also works for testing. On iPhone or iPad, open the installed Home Screen app.
3. Enter a valid contact email for the browser push provider. Choose new species, watchlist sightings or seasonal outliers. Seasonal alerts require a configured location and the local regional model. Quiet hours use the browser’s timezone at save time, including daylight-saving changes.
4. Select **Enable background alerts** and approve the browser's permission prompt. Choose **Send test alert** to verify delivery, even during quiet hours. Repeat on each device. The page-open discovery setting switches off on that browser to avoid duplicate alerts.

## How it works

The Pi checks the real journal every 30 seconds when subscriptions exist. It skips demo mode and clips recorded before enrollment or more than a day ago. It reuses accepted seen and heard results and only performs seasonal checks if requested. A species first heard and later seen counts once for new species alerts. Notification titles distinguish new visitors, unusual sightings and watchlist birds. A single alert can summarize several observations. Tap it to open the latest matching recording.

Repeated alerts for one species are limited to once per hour per device. Quiet hours suppress alerts instead of delivering a backlog later. Delivery is best effort. A push provider may delay delivery, and alerts that cannot be sent are skipped. The browser and the Pi need internet access. Viewing a recording requires access to the private journal and a current session.

Only supported HTTPS push services for Chrome, Firefox, Safari and Edge are accepted. The browser provider receives the VAPID contact email, provider-issued device endpoint and encrypted alert payload. No recordings, garden coordinates or images are uploaded. The alert may show a bird name on your lock screen.

Use **Turn off** on a subscribed device to remove its subscription. Signing out alone does not unsubscribe the device. To revoke every subscription if a device is lost, stop the app on the Pi, remove `data/webpush/devices.json` and restart. Keep `data/webpush/vapid.pem` private. Both files stay outside journal ZIP backups.

For browser requirements, see [MDN’s PushManager documentation](https://developer.mozilla.org/en-US/docs/Web/API/PushManager/subscribe).

# Family access

Accounts are optional. A new or upgraded journal stays open to every device that can reach it until you create its owner. Keep it on a trusted private network. Do not expose port 8088 publicly.

## Turn on sign-in

1. Before enabling accounts, open the journal through private HTTPS on your phone. The [Tailscale setup](README.md#private-access-with-tailscale) explains how to configure Serve. A direct HTTP link over a LAN or Tailscale IP stops working when sign-in is enabled. HTTP on localhost continues working on the Pi itself.
2. In a terminal on the Pi, sign in as the operating-system user that runs blinkybird. From the project folder, run `.venv/bin/python -m bird.family`. On Windows, use `.venv\Scripts\python.exe -m bird.family`. If the journal uses a different home directory, pass `--home` followed by that directory. The command uses `BIRD_HOME` if set.
3. Enter and confirm a unique passphrase of 15–256 characters. The change takes effect immediately. The running journal requires authentication on the next request.
4. Sign in as `owner`. Go to **Settings → System → Family access** and choose **Add viewer**. Give each person their own username and passphrase. Share their credentials privately along with the HTTPS link. They must also have access to your private network.
5. To change a viewer's passphrase or remove access, return to the same panel. Both actions invalidate that person's current sessions. To recover or reset the owner passphrase, repeat the local command. It signs out the owner on all devices and keeps existing viewer accounts.

## What viewers can do

Viewers can browse all cameras and journal recordings, download media and watch a live session already started by the owner. They cannot start or stop feeds, edit entries, manage accounts, access backups, install updates or change settings. This applies to the current journal, including demo mode. A viewer who downloaded a file still has that copy after access is revoked.

Use **Sign out** on shared devices. Sessions expire after seven days. After ten sign-in attempts within a minute across all accounts, another attempt must wait for a slot to open. The app stores salted password verifiers and session token digests in `data/family.sqlite3`, outside journal backups. Protect this database like other private journal files. Recreate access on a replacement Pi before sharing it.

The app trusts its host's HTTPS termination. Use a trusted local reverse proxy that sets forwarded headers correctly, such as Tailscale Serve. Run only trusted software on the journal host and do not enable public Funnel access.

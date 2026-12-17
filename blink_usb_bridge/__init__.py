"""blink-usb-bridge: relay Blink Sync Module 2 motion clips off the device.

The Pi presents itself as USB mass storage to a Blink Sync Module 2.
The SM2 records motion clips to that storage. We loop-mount the same
backing image read-only, find new clips, validate them, and push them
to one or more destinations (SMB share, rclone remote, ...).

BlinkPi Bird embeds this capture engine in its application process. The
blinkpi-bird command serves capture, viewing, and local classification together.
The legacy upstream web server and CLI entry points are not installed.

Library entry point:
  from blink_usb_bridge import config
  c = config.load()
"""

__version__ = "0.1.0"

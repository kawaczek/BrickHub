# BrickTerm

Diagnostic terminal for the TrimUI Brick (Knulli), in the
BrickHub house style: tiles, large fonts, on-screen keyboard,
command history, quick commands, B back, SELECT+START exit.

- **Local terminal** - safe allowlist commands on the Brick
  (uptime, df, ip, iw, lsusb, ping, nmap, tcpdump ... own LAN).
- **SSH leszy** - same safe list on the home server over LAN,
  key auth only, no password asked or stored.
- **Packages** - installed BrickHub apps and catalog size;
  install/uninstall via BrickHub Store or `tools/brickpkg.py`.
  External tools come from Entware (`/userdata/entware`,
  `opkg install nmap tcpdump iperf3`).

No shell characters, 15 s timeout, capped output. Excluded by
design: bettercap, deauth, password cracking, handshake capture
of other people's networks. See `docs/narzedzia-cegly.md` and
`docs/instalator-pakietow.md` in the monorepo.

Selftest: `BRICKTERM_SELFTEST=1 python3 brickterm.py`

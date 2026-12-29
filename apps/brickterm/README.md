# BrickTerm

Diagnostic terminal for the TrimUI Brick (Knulli), in the
BrickHub house style: tiles, large fonts, on-screen keyboard,
command history, quick commands, B back, SELECT+START exit.

- **Local terminal** - safe allowlist commands on the Brick
  (uptime, df, ip, iw, lsusb, ping, nmap, tcpdump ... own LAN).
- **SSH leszy** - same safe list on the home server over LAN,
  key auth only, no password asked or stored.
- **Packages** (0.2.0) - package GUI with two tabs (L1/R1):
  BrickHub catalog (installed / update / available, versions,
  sizes; A install/update, X uninstall with confirm, Y refresh
  GitHub -> LAN mirror -> cache, progress bar, sha256 check,
  keep-data preserved) and Entware (`/userdata/entware`, opkg)
  with a hard allowlist of defensive tools (nmap, tcpdump,
  tshark, iperf3, mtr, dig, arp-scan, kismet ... own networks
  only; attack tools excluded by construction).

No shell characters, 15 s timeout, capped output. Excluded by
design: bettercap, deauth, password cracking, handshake capture
of other people's networks. See `docs/narzedzia-cegly.md` and
`docs/instalator-pakietow.md` in the monorepo.

Selftest: `BRICKTERM_SELFTEST=1 python3 brickterm.py`

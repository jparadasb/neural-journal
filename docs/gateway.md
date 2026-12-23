# BLE to HTTPS gateway

Target ESP32-S3 with native USB Serial/JTAG. Tested build environment uses ESP-IDF v5.3 in ~/esp/esp-idf, esptool 5 and Python with pyserial. The flash header uses detection at flash time. The build enables optional octal PSRAM and allows startup without it. Confirm other modules' memory mode before use. The application uses a bounded queue even with PSRAM.

## Build and install

From the project root in Bash, verify the port and target first. Have a private full flash backup before replacing existing firmware. The original image may contain credentials. Keep it out of Git and protect it like a secret.

```sh
# First start the default stack per README. Run once per host IP or to renew.
.venv/bin/python tools/prepare_tls.py <LAN IP of this computer>
cp .private/tls/ca.pem firmware/esp32-s3/main/ca.pem
tools/compose-gateway up -d --build ingest
esptool -p /dev/ttyACM0 flash-id
source ~/esp/esp-idf/export.sh
cd firmware/esp32-s3
idf.py set-target esp32s3
idf.py build
idf.py -p /dev/ttyACM0 flash
cd ../..
python tools/gateway.py status
```

Restore a full backup with `esptool -p /dev/ttyACM0 write-flash 0 <backup file>`. This replaces all flash contents including settings.

## Provision and record

Use a stable LAN IP accessible to the 2.4 GHz network. The wrapper publishes only the hardware service on this IP, TCP 8443. Keep it off the internet. Use a separate 192.168.4.0/24 subnet for the temporary AP. The server certificate includes the host IP and ingest.journal.home.arpa. The ESP32 checks the latter name and private CA even when connecting by IP. Each reissue creates a new one-year server key and certificate. Recreate the ingest container after renewal. Keep .private/tls and .env private and back them up encrypted. Never copy the signing key to the board.

For the first setup, run the following from the project root with pyserial and qrencode available. USB supplies the UTC anchor from the PC, gateway bearer token, address and batching interval. Check the PC clock first. The board saves the address, token and interval in flash, without encryption, so anyone holding the board can read them. The token can only upload data. A different configuration restarts the board and is refused while recording. After a power cut the board restores its last saved time, which keeps the certificate dates checkable, and then takes the exact time from the X-Time header of the server. The server certificate lasts one year and the board stops connecting unless it is renewed first. Wi-Fi details and the portal key survive reboots, so the panel command is only needed for the first setup or to open the portal on demand.

```sh
python tools/gateway.py configure --interval 400
python tools/gateway.py panel --qr
```

1. Scan .private/panel.png locally with one phone. The WPA2 portal network is named NeuralJournal-XXXXXXXX. The helper keeps its key in .private/portal.key and the board keeps a copy in NVS, so the same QR stays valid. Use `panel --new-key --qr` to replace both. The firmware checks the active AP configuration before acknowledging the name. Without --qr the helper prints the password to the terminal. On GNOME you can run `/usr/bin/python tools/show_panel.py` with GTK 4, PyGObject and zbarimg installed to see both the QR and manual password. Never share the QR or log it.
2. Stay on the network without internet and accept the captive portal sign-in prompt. If the phone does not prompt, visit http://192.168.4.1 directly. The form uses HTTP over the WPA2 portal link. It is restricted to the AP address and has no separate login. Choose a 2.4 GHz WPA2-compatible network and enter its password. The portal scans at startup, groups duplicate names by strongest signal and shows up to 32 networks. Use Actualizar lista to refresh or Otra red u oculta to enter an SSID manually. The board saves the station network only after it obtains an address. Details that fail four attempts are discarded and the previously saved network is used again. If the channel changes, reconnect the phone to the SSID shown above the QR.
3. Wait for Wi-Fi and HTTPS readiness. Turn on the Muse, disconnect other apps and select its advertised name. The last subscribed address is stored in NVS. Use Olvidar y buscar if the address changes. Only Muse-prefixed names appear.
4. Choose Iniciar, check that confirmed batches increase and choose Detener. Wait until both queue and pending counts are zero. Recording and uploads continue in station mode after the portal closes. Run the panel command to open it again while Wi-Fi works.
5. Verify locally with the following commands. The verifier reads the latest hardware session, reports aggregate counts only and does not write derivatives.

```sh
(set -a; . ./.env; set +a; .venv/bin/python -m tools.verify_recording)
(set -a; . ./.env; . ./.private/tls/compose.env; set +a; .venv/bin/pytest -q)
```

At boot the board joins the saved network without opening the portal. The portal opens when no network is saved or after 45 seconds without an address, including an outage during recording. It stays open while Wi-Fi is down and closes about one minute after Wi-Fi works with no phone attached. A portal requested over USB stays open for at least ten minutes. Automatic Wi-Fi attempts pause while a phone is attached, because they move the shared radio off the portal channel.

The Wi-Fi password and portal key are stored unencrypted in the NVS partition. Anyone with physical access to the board can read them. NVS encryption needs a permanent eFuse change on this chip and is not enabled. `python tools/gateway.py forget-wifi` removes the saved network, but erased entries can remain in flash until the page is reused. Erase the whole flash before giving the board away.

While the portal is open the access point advertises its own IP as DNS through DHCP. A UDP responder on 192.168.4.1 answers IPv4 name queries from the AP subnet locally. Unknown HTTP GETs redirect to the panel. No TLS interception or DNS forwarding is performed. The status counters dns, redirects and visits show requests without storing names. OS portal popups are optional and may be suppressed by a VPN, strict private DNS or a remembered network. Closing the portal stops DNS and HTTP and leaves the station active.

USB fallback uses `python tools/gateway.py ACTION` with status, scan (forget and rescan), a number 1–8, start, stop, forget-wifi or listen. Close other monitors first. A BLE timeout (13) can indicate the headband is off. If Wi-Fi connects but HTTPS fails, check VLAN isolation, firewall, certificate expiry, USB time and server address. HTTP 403 indicates an identity problem. HTTP 409 indicates a batch conflict. Stop acquisition before investigating. Never disable certificate verification.

## What the test measures

The host discovers characteristics and CCCDs dynamically and requests notifications for EEG, motion, optical and telemetry when offered. It sends d/h without selecting a preset. A requested state does not confirm device acceptance. Compare actual counts and lengths against the [reference notes](architecture.md). For 20-byte EEG and motion packets, index_jumps counts deviations from a candidate big-endian 16-bit increment. This does not prove packet loss. Test wrap and stream independence with `cc tests/continuity.c -o /tmp/nj-test && /tmp/nj-test`.

The upload task groups up to 64 notifications or 100–2000 ms. A queue holds 4096 entries with PSRAM or 128 without, reserving a stop marker. Notifications above 64 bytes are rejected with a drop count. The task closes the health-check connection before recording. It reuses the upload connection between successful batches. A failed request or an incorrect acknowledgment discards the HTTP client. The task retries an identical body and batch ID with a fresh client after 1, 2, 4, 8 and then 16 seconds until it receives HTTP 200 with the matching batch ID. Outages longer than RAM capacity lose new packets. A reboot loses all unacknowledged data. Recording starts only after a TLS health check. The single-device prototype uses the pseudonym muse-local. Do not use this deployment to compare multiple headbands.

The [Muse LSL reader](https://github.com/alexandrebarachant/muse-lsl/blob/master/muselsl/muse.py) informs the separate Python decoder. It interprets 20-byte packets as packed 12-bit EEG, 24-bit optical counts or signed three-axis motion counts. Battery percentage is provisional. This does not verify calibration or physical signal quality.

## Bench observations

ESP32-S3 revision 0.2 reported 16 MiB physical flash and 8 MiB PSRAM at runtime. A single Muse 2 advertised a Muse name. Two short USB-controlled tests produced the following notification counts before and after a gateway firmware update.

| Start sequence | Each EEG | Each PPG | Accelerometer | Gyro | Telemetry |
| --- | ---: | ---: | ---: | ---: | ---: |
| p21 then d | 198 | 0 | 154 | 154 | 1 |
| d only, after reconnect | 200 | 100 | 155 | 155 | 1 |

The installed version follows [Muse LSL resume](https://github.com/alexandrebarachant/muse-lsl/blob/master/muselsl/muse.py) and leaves the preset untouched. The observation does not isolate the effect of reconnecting or establish support across firmware versions. NVS selection survived the gateway reboot. Both tests ended with h, zero queue drops and zero observed EEG and motion index jumps. Last reported lengths for active streams were 20 bytes. The tests establish receipt only. Signal quality, battery conversion and sustained Wi-Fi coexistence still need independent verification.

After Wi-Fi persistence was added, the board rejoined the saved network 4.3 seconds after a reset without opening the portal, and HTTPS verified again after USB configuration. A 12-second recording over Wi-Fi was then read back from PostgreSQL: 29 batches, session closed, 1,820 notifications, zero drops, retries, gap events and counter jumps. Each EEG channel decoded to 3,096 samples, consistent with the nominal 256 Hz. Automatic portal opening was observed at boot without a saved network. The 45-second outage path and the fallback after a wrong password have not been tested on hardware.

With the configuration stored in flash, two resets without any USB input restored Wi-Fi, the clock, HTTPS and the Muse link in about seven seconds. The board also came back after losing power completely.

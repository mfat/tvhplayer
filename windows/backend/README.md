# Windows built-in server

Native Windows TVHplayer runs its built-in TVHeadend in an app-owned WSL container.
Remote servers remain usable without WSL. The Windows packages name the image and
where to download it; the image itself is fetched only when the user asks for it
(see [The image is a download](#the-image-is-a-download)). Built-in Server is listed
from then on, also before WSL is installed. Installing or
repairing WSL requires an explicit button click and a Windows elevation prompt;
the app never changes global WSL settings. Docker is a build-host tool only.

## Build and enable

On a Linux build host with Docker (or a compatible engine), run from the repository:

```sh
sh windows/backend/build-image.sh
```

This uses the existing TVHeadend source pins and checksum verification, builds
Linux FFmpeg into the image, and exports `dist/tvheadend.tar` and `manifest.json`.
The release bundle contains an immutable image ID, archive SHA256, exact TVHeadend
commit, Debian package/FFmpeg versions, SPDX package inventory, license archive,
and corresponding source. The Debian image digest and apt snapshots are pinned.
This pins inputs; it does not claim bit-for-bit reproducibility of timestamps and
build output. The source export includes exact Debian source versions plus the
TVHeadend, HDHomeRun and scan-table inputs and their build instructions.

Build and runtime stages fetch only binary package indexes. Source indexes are
added in the corresponding-source export stage, including the later snapshot
needed for packages inherited from the pinned base. APT retries transient archive
failures and rejects incomplete index updates, so missing security metadata cannot
silently change dependency resolution.

Windows build hosts can use the installed WSLc instead of Docker:

```powershell
.\.venv\Scripts\python.exe windows/backend/build-bundle.py --engine wslc.exe
```

If the build session's inherited DNS is broken, `--dns 1.1.1.1` explicitly sets
that temporary WSLc session's resolver before each build. It does not change
Windows adapter DNS or any application runtime setting.

For a Windows release build, set `TVHPLAYER_BACKEND_BUNDLE` to that output directory
before running `windows/build-windows.sh`. Both installer and ZIP receive the same
files next to the EXE in `backend/`: the manifest, licenses, package inventory and
`download.json`, without `tvheadend.tar`. Corresponding source is a
separate release asset. The installer copies the backend directory recursively
and preserves AppData and recordings on upgrades and uninstall. Windows CI resolves
a content-addressed backend artifact (see below), verifies it, and packages the same
bundle into both Windows release formats. No WSL setup is performed as an installer
side effect.

## The image is a download

`download.json` in the package has the address of `tvheadend.tar.xz` in the
`backend-<fingerprint>` release, its size and SHA256, and the unpacked size. It is
written by `ci_artifact.py offer`. For a tagged release, `ci_artifact.py
check-published` fails the build unless that release has exactly this file, so a
forced rebuild that was not published cannot be shipped.

The app (`core/backend_download.py`) downloads after a click, into
`%LOCALAPPDATA%\TVHplayer\Backend\<first 16 digits of the image archive's SHA256>`.
A partial file is resumed with a range request. The compressed file must match
`download.json`, and the unpacked archive must match the manifest that came with the
app, before it takes its place; images of other versions are then removed. The first
start verifies the archive again before WSLc imports it.

`windows_backend_enabled()` is true once the image was downloaded, or when
`.tvhplayer-runtime.json` or an unfinished `wslc-setup.json` shows that the server
was in use before the image became a download. In that case an image still in WSLc is used without a download; when the
app needs another one, startup stops with the action `download` and the UI asks. A
development bundle in `windows/backend/dist` needs no download.

The uninstaller removes the downloaded image. Settings and recordings stay.

## Investigating startup time

The connection-readiness stage waits for Tvheadend to finish loading its
configuration and EPG, then checks both HTTP and HTSP. It has no fixed ten-second
delay. A startup whose recorded image id matches the manifest does not inspect
that image again. If WSLc then reports that this image is missing, that attempt
imports the offline bundle once and launches again. Other launch failures do
not import the bundle. The packaged fork includes native stage timers. To enable them for a
source launch from PowerShell:

```powershell
$env:TVHPLAYER_TRACE_STARTUP = '1'
.\.venv\Scripts\python.exe tvhplayer/tvhplayer.py
Remove-Item Env:TVHPLAYER_TRACE_STARTUP
```

The built-in server log includes `startup mpegts_init`, `startup channel_init`,
`startup bouquet_service_resolve`, `startup epggrab_init`, and `startup epg_init`
timings. After the server answers, those stage lines are also copied into
`app.log` as `Built-in startup:` entries. EPG reading/inflation overlaps
configuration loading; do not add that background time to the foreground stage
totals. Tracing adds measurement/logging overhead and should be disabled for
final performance comparisons. It changes no settings, EPG restoration,
authentication, port publication, or readiness rules.

## Backend fingerprint and reusable CI artifacts

Backend identity is a SHA-256 fingerprint of the inputs that affect the image and
release bundle, plus a deliberate `BUILDER_POLICY` string
(`ubuntu-24.04-docker-v1` in `windows/backend/fingerprint.py`). Hashed inputs
include the Containerfile, apt snapshot config and sources, entrypoint,
`build-bundle.py`, `fingerprint.py`, `artifact_store.py`, and
`packaging/tvheadend` pins/scripts. Application UI or Windows packaging-only
changes do not change the fingerprint. Outputs are not hashed: SBOM UUIDs and
image export timestamps differ between builds.

Print the current fingerprint:

```sh
python windows/backend/ci_artifact.py fingerprint
```

Published backends are immutable GitHub prereleases tagged
`backend-<fingerprint>`. Each release holds the verified bundle
(`tvheadend.tar`, `manifest.json`, SBOM, licenses, corresponding source, and
`inputs.json`). Tags are never retagged or have assets replaced. They are not
marked as the repository's latest release. Retain them until an operator deletes
a tag that is no longer referenced by supported application releases; there is
no automatic garbage collection.

CI behavior (`backend-bundle.yml`, also called from `build-windows.yml`):

1. Compute the fingerprint.
2. If a matching `backend-<fingerprint>` release exists and rebuild was not
   forced, download it and run `verify-bundle.py`. Verification failure fails
   the job; CI does not fall back to another fingerprint.
3. On a miss, build with Docker on Ubuntu 24.04, verify, and publish the new
   tag when the workflow has write access (push/tag/same-repo PR or dispatch).
4. Fork PRs may build for testing but do not publish.
5. Concurrent publish races keep the first successful release; the loser adopts
   that immutable bundle unless `--force-rebuild` kept a local build for the run.

Explicit rebuild (does not overwrite an existing tag):

- Actions → **Backend bundle** → Run workflow → enable force rebuild, or
- Actions → **Windows build** → enable force backend rebuild.

Application releases reuse whatever backend fingerprint the tree currently
computes. Promote a backend change by merging input changes so CI publishes a
new `backend-<fingerprint>` tag, then cut a normal `v*` app release. If a
backend release is deleted or corrupted, restore it by running Backend bundle
with force rebuild on a commit that still produces that fingerprint, or bump
an input / `BUILDER_POLICY` to publish a new fingerprint and ship a new app
build that references it.

For a local portable-only build without Inno Setup, set
`TVHPLAYER_PORTABLE_ONLY=1`. `TVHPLAYER_BUILD_LABEL=wslc` uses separate
`windows/build-wslc` and `windows/dist-wslc` output directories, preserving other
development builds. Output paths are resolved and checked before generated files
are replaced. Release CI uses the normal installer-plus-ZIP build.

For development, put the bundle in `windows/backend/dist`. Complete schema-2 bundles
enable the backend automatically. Legacy development bundles can be enabled on
Windows with working WSL 2.9.3 or later:

```powershell
$env:TVHPLAYER_EXPERIMENTAL_WSLC = '1'
python -m tvhplayer.tvhplayer
```

On the prepared development checkout, `windows\run-dev.cmd` enables the backend
and uses `.venv` and the playback DLL in `windows/build`. The launcher requires
those dependencies to have been installed; it does not download them.

Select Built-in Server. First use verifies the archive, loads it offline if absent,
and starts a randomly named container with `--pull never`. The backend uses host
ports on `127.0.0.1`, generated credentials in the dedicated ACL-protected config
directory, and Linux paths `/config` and `/recordings`. Only absolute local-drive
folders without commas are supported. Stop the backend before changing recordings
folders. A third loopback port leads to the relay for Stalker portals (see
[the portal notes](../../docs/stalker-portals.md)). IPTV playlists use `/usr/bin/ffmpeg`. Tuner setup reads the backend's
hardware tree. If container broadcasts find no tuners, Windows performs a local
HDHomeRun discovery and configures directed discovery when exactly one device
responds. This can take about 20 seconds.

### HDHomeRun MPEG-TS return path

Tvheadend inside WSLc sits on a private container address. An HDHomeRun on the
LAN cannot send MPEG-TS UDP there, so a scan that only locks RF reports
`scan no data`. On startup the built-in server:

1. Reads the selected HDHomeRun from the live Linux settings, determines the
   Windows route to that device, and probes it with unicast discovery (at most
   250 ms if offline). There is no unconditional two-second broadcast wait.
2. Chooses a free consecutive UDP port range (`local_port` … `local_port + tuners - 1`).
3. Publishes each port with WSLc as `LAN_IP:port:port/udp` (not `0.0.0.0`, not loopback).
4. Updates Tvheadend's settings before launch so an existing initial scan cannot
   advertise stale ports; reads the settings back through the API before ready.
   `local_ip` / `local_port` make tuner *n* advertise
   `udp://LAN_IP:(local_port + n)` while listening on that guest UDP port.

These are configuration/API properties in the pinned Tvheadend, not command-line
flags. The preserved Windows migration tree is never used as the live settings
source. Unknown configuration fields are retained when preparing the new route.
Only the configured device is selected; multiple discovered devices are never
resolved by choosing the first reply. With no selected device, startup reserves
eight UDP ports for later setup. If a broadcast interface differs from the
default route, Windows listens for discovery replies for up to 350 ms. When
the responding tuners share a route, startup publishes on that interface.
Otherwise it keeps the default route. This does not save a device. Setup checks
the route even when the server already lists a tuner. If the device is on another
interface, its address is saved and setup requests a server restart so the next
launch can publish on that interface. Reconnect/restart after DHCP or route changes.

HTTP and HTSP stay on `127.0.0.1` only. No host-network mode, Docker, or Windows
UDP relay is used. WSLc 3.0.3 accepts the host-IP UDP publish form; host networking
is not relied on. USB passthrough is not configured.

`python windows/backend/hdhomerun-test.py` runs an isolated server and scans with
Tvheadend's generic `--Generic--: auto-Default` table by default.
Windows built-in setup uses canonical scan-table names such as `dvb-t` and the
exact keys returned by the server. It retries the short asynchronous table-loading
window instead of treating its HTTP 400 as a permanent backend failure.
For a bounded dual-tuner test with known local frequencies, use:

```powershell
python windows/backend/hdhomerun-test.py --bundle 'C:\Program Files\TVHplayer\backend' --device DEVICE_IP --frequency 602000000 --frequency 674000000 --timeout 90
```

Replace the address and frequencies with those for the installation. The test
keeps two streams from different RF muxes open together and checks MPEG-TS data,
simultaneous RF locks, and the advertised targets. Run it only while the tuner
is free, and run real WSLc acceptance scripts sequentially. Do not run a second
scanner against the same physical frontends.

Before WSL 3.1.0, Docker can spend 20 seconds resolving `localhost` through DNS
when a new WSLc session starts. TVHplayer can run a command in the session only
after Docker starts. It adds `127.0.0.1 localhost` then to prevent repeat delays
for the rest of the session. The first delay can still occur.

In [WSLc 3.0.5](https://github.com/microsoft/WSL/blob/3.0.5/src/windows/common/wslc/settings/WSLCUserSettings.h),
networking mode and DNS tunneling are shared user settings. The default
[Consomme mode](https://github.com/microsoft/WSL/blob/3.0.5/src/windows/wslcsession/WSLCVirtualMachine.cpp)
uses a host DNS proxy. The CLI has no per-app setting for DNS servers or hosts
entries before Docker starts. Container DNS settings apply later.

[WSL 3.1.0](https://github.com/microsoft/WSL/pull/42140) sets up localhost before
Docker starts. TVHplayer skips the session command on that version and newer.
It leaves Windows' hosts file and WSL settings unchanged on all versions.

On Windows 10, WSLc cannot look up names when the DNS server is also the network's
gateway, such as a home router or a VPN. WSL answers for that address itself, with
the Windows function `DnsQueryRaw`, which Windows 10 does not have, so the container
gets SERVFAIL at once. `core/container_dns.py` therefore runs a small Perl relay in
the container on `127.0.0.1:53`, and the app looks the names up in Windows. The
questions and answers use the pipes of `wslc exec -i`; no port is published. The
container's list is a Custom DNS server if one is set, then this relay, then the
servers Windows has, three at most.

A failed lookup is a line in `app.log` that starts with `DNS error:` and names the
host, on every platform (`core/dns_errors.py`). A host is written again after 10
minutes, with how often it failed meanwhile, because a scan of a playlist repeats the
same failure thousands of times. This covers the app's downloads and server connections,
the lookups Windows does for the container, and those the server's own log reports.

Runtime operations run in a background thread. A per-config QLockFile rejects
duplicate windows. A persisted random name and owner label identify an orphan
after a crash; both must match before stopping or removing it. No global cleanup,
`wsl --shutdown`, or unrelated container removal is used. Stop waits for in-flight
operations to finish, then removes the owned container; shutdown waits at most
35 seconds. CLI operations are cancellable; cleanup ignores cancellation and uses
bounded stop/remove commands. Port collisions retry with new ports and identities.
If Windows kills the app before cleanup completes, verified orphan recovery occurs
on the next backend start. Missing orphan containers are handled safely. Before an
image change, config is backed up in the protected `backend-backups` directory;
recordings are outside that archive and are never removed. Existing playlist FFmpeg
wrappers are migrated idempotently to `/usr/bin/ffmpeg`.

If prerequisites are missing, the nonmodal setup dialog explains installation,
virtualization and restart requirements. Install uses `wsl --install
--no-distribution`; update uses `wsl --update`; feature repair enables
VirtualMachinePlatform with DISM and `/norestart`. Only a user click invokes elevation.
Setup progress is persisted in `wslc-setup.json`; after a reboot, reopening the app
resumes unfinished setup unless the built-in server was disabled. No reboot is forced. A
missing/corrupt image fails with a bundle diagnostic and leaves remote servers
available. Closing setup before installation cancels backend work.

Startup reports individual provisioning stages. Failures show a concise checklist
with inline recovery actions and expandable, copyable technical details. See
[the first-run contract](../../docs/builtin-first-run.md) for image verification
states, onboarding completion, and the shared Linux/Windows readiness policy.

## Validation and release gate

Run `python -m pytest tests/test_windows_wslc.py -q` for mocked adapter, ownership,
path, checksum, cancellation, network binding, and FFmpeg tests. These do not prove
actual WSLc networking or filesystem semantics.

The real-host test scripts exercise authenticated HTTP/HTSP media, DVR recording,
Unicode mounts, container restart, port collisions, duplicate windows and killed-UI
orphan recovery. See [VALIDATION.md](VALIDATION.md) for the checks that passed and
the fresh-machine/hardware release qualification still required. The image ID,
package versions and hashes for each build are recorded in its `manifest.json`.

CLI syntax was checked against the installed `wslc --help`, `run --help`,
`load --help`, `inspect --help`, and `stop --help`. Microsoft's API overview:
https://learn.microsoft.com/en-us/windows/wsl/wsl-container

# The built-in server. These pins match packaging/tvheadend/pins.env;
# tests/test_packaging_pins.py fails when they disagree.
%global tvh_repo https://github.com/mfat/tvheadend
%global tvh_commit f89c949bc40e750773bc6d90f87c8b51c171339a
%global tvh_version 4.3^2921.gf89c949bc
%global scan_commit 31d6fb8f8b86e204518ada99bfb8cf6807c717e5
%global dvbcsa_version 1.1.0
%global hdhomerun_version 20250815
# Fedora does not package python-mpv; it ships only libmpv (mpv-libs).
%global mpv_wheel mpv-1.0.8-py3-none-any.whl
%global mpv_wheel_sha256 dcf77f612e3f5ce49bd89393f37d286de7ac290db6b0800f1fdcfe0aeb5ba9b8

Name:           tvhplayer
Version:        4.9.1
Release:        1%{?dist}
Summary:        Tvheadend desktop client with a built-in server

# tvhplayer and Tvheadend: GPL-3.0-or-later. Scan tables: GPL-2.0-only and LGPL-2.1-or-later.
# libdvbcsa: GPL-2.0-or-later. libhdhomerun: LGPL-2.1-or-later.
# python-mpv: GPL-2.0-or-later OR LGPL-2.1-or-later.
License:        GPL-3.0-or-later AND GPL-2.0-only AND GPL-2.0-or-later AND LGPL-2.1-or-later
URL:            https://github.com/mfat/tvhplayer
Source0:        %{name}-%{version}.tar.gz
Source1:        %{tvh_repo}/archive/%{tvh_commit}/tvheadend-%{tvh_commit}.tar.gz
Source2:        https://github.com/tvheadend/dtv-scan-tables/archive/%{scan_commit}/dtv-scan-tables-%{scan_commit}.tar.gz
Source3:        https://download.videolan.org/pub/videolan/libdvbcsa/%{dvbcsa_version}/libdvbcsa-%{dvbcsa_version}.tar.gz
Source4:        https://download.silicondust.com/hdhomerun/libhdhomerun_%{hdhomerun_version}.tgz
Source5:        https://files.pythonhosted.org/packages/f4/cf/0d5f52753366ecf2c3d763e331dcda54b0f20a1a8e52b175feb9c625399d/%{mpv_wheel}

BuildRequires:  gcc
BuildRequires:  make
BuildRequires:  pkgconf-pkg-config
BuildRequires:  python3
BuildRequires:  python3-devel
BuildRequires:  gettext
BuildRequires:  bzip2
BuildRequires:  pkgconfig(openssl)
BuildRequires:  pkgconfig(zlib)
BuildRequires:  pkgconfig(libpcre2-8)
BuildRequires:  pkgconfig(dbus-1)
BuildRequires:  desktop-file-utils
# Tvheadend's configure finds its tools with which.
BuildRequires:  which
# Current config.guess and config.sub for libdvbcsa, whose own predate aarch64.
BuildRequires:  redhat-rpm-config

Requires:       python3
Requires:       python3-pyqt6
Requires:       python3-requests
Requires:       python3-psutil
Requires:       python3-chromecast
Requires:       qt6-qtsvg
Requires:       /usr/bin/ffmpeg
Requires:       mpv-libs

Provides:       bundled(tvheadend) = %{tvh_version}
Provides:       bundled(libdvbcsa) = %{dvbcsa_version}
Provides:       bundled(libhdhomerun) = %{hdhomerun_version}
Provides:       bundled(python3dist(mpv)) = 1.0.8

%description
A desktop client for Tvheadend for live TV playback and recording, with
an EPG, recording on the server or locally, and support for several
Tvheadend servers.

It includes a built-in Tvheadend that starts and stops with the app. It
lives in /usr/libexec/tvhplayer and never touches a Tvheadend installed on
the system.

%prep
%autosetup
echo "%{mpv_wheel_sha256}  %{SOURCE5}" | sha256sum -c -
# build-tvheadend.sh reads its archives from one folder.
mkdir tvheadend-sources
cp -p %{SOURCE1} %{SOURCE2} %{SOURCE3} %{SOURCE4} tvheadend-sources/

%build
packaging/tvheadend/build-tvheadend.sh build tvheadend-sources tvheadend-build --bundle-dvbcsa
# The C decoder for HTSP messages, next to the code copied below.
%{python3} packaging/build-native.py

%install
packaging/tvheadend/build-tvheadend.sh install tvheadend-build %{buildroot}

# Same layout as the Flatpak: the app reads icons/ next to its own code.
mkdir -p %{buildroot}%{_datadir}/%{name}
cp -a tvhplayer/. %{buildroot}%{_datadir}/%{name}/
cp -a icons %{buildroot}%{_datadir}/%{name}/icons
chmod 644 %{buildroot}%{_datadir}/%{name}/icons/*
find %{buildroot}%{_datadir}/%{name} -type d -name __pycache__ -prune -exec rm -rf {} +
# python-mpv is one module; tvhplayer.py imports it from its own folder.
%{python3} -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extract("mpv.py", sys.argv[2])' \
    %{SOURCE5} %{buildroot}%{_datadir}/%{name}
sed -i '1{/^#!/d}' %{buildroot}%{_datadir}/%{name}/mpv.py

mkdir -p %{buildroot}%{_bindir}
# -s: a PyQt6 the user installed with pip must not stand in for the packaged one (#105).
cat > %{buildroot}%{_bindir}/%{name} << 'EOF'
#!/bin/sh
exec %{python3} -s %{_datadir}/%{name}/tvhplayer.py "$@"
EOF
chmod 755 %{buildroot}%{_bindir}/%{name}

# Desktop entry basename matches QGuiApplication.setDesktopFileName.
install -p -D -m 644 io.github.mfat.tvhplayer.desktop %{buildroot}%{_datadir}/applications/io.github.mfat.tvhplayer.desktop
install -p -D -m 644 icons/tvhplayer.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/io.github.mfat.tvhplayer.svg
install -p -D -m 644 io.github.mfat.tvhplayer.metainfo.xml %{buildroot}%{_metainfodir}/io.github.mfat.tvhplayer.metainfo.xml

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/io.github.mfat.tvhplayer.desktop

%files
%license LICENSE
%doc README.md
%{_bindir}/%{name}
%{_libexecdir}/%{name}/
%{_datadir}/%{name}/
%{_datadir}/applications/io.github.mfat.tvhplayer.desktop
%{_datadir}/icons/hicolor/scalable/apps/io.github.mfat.tvhplayer.svg
%{_metainfodir}/io.github.mfat.tvhplayer.metainfo.xml

%changelog
* Wed Dec 23 2026 mFat <newmfat@gmail.com> - 4.9.1-1
- Stalker portals can be added on the built-in server on Windows too
- Channels with a host name in their address play on the built-in server on Windows 10
- The built-in server on Windows starts quickly with a VPN on
- HDHomeRun tuners work on Windows when a VPN is on
- DNS errors are named as such, in the window and in the log
- The Flatpak carries FFmpeg 9.1

* Wed Dec 23 2026 mFat <newmfat@gmail.com> - 4.9.0-1
- Manage TV Sources: your antennas, cables, satellites and playlists in one place, each with its own page
- Stalker portals can be added on the built-in server on Linux
- TV guides are found automatically, and one window shows which channels have none
- Search the TV guide for programmes by name, description or people
- Edit channels and settings of IPTV sources made on the server
- Give your sources names of your own
- Add Source lists every tuner it finds, by device
- Simpler Servers window
- Fixed a crash when closing a window while the server was answering
- Bug fixes and improvements

* Tue Dec 22 2026 mFat <newmfat@gmail.com> - 4.8.1-1
- Casting works on more TVs, starts faster and keeps the original picture size
- Casting no longer stops what someone else is watching on the TV
- New cast menu that shows TVs as they are found and when one is connecting
- See how far a channel check has got, and when a playlist's subscription expires
- Choose how often all playlists are updated in Settings
- Editing a playlist saves right away
- Clearer Playlists window and icons in Settings
- Fixed cut-off fields in Server Management
- Bug fixes and improvements

* Tue Dec 22 2026 mFat <newmfat@gmail.com> - 4.8.0-1
- Playlists can have custom names and update automatically
- Choose your preferred audio and subtitle language, for all servers or each one
- Move, resize and shift subtitles
- Channels and recordings keep all their audio languages
- Fixed missing sound on some internet channels
- Fixed long MP4 recordings being damaged when stopped
- Fixed converting recordings for editing in the Flatpak
- The Tasks panel and pane sizes are remembered
- Bug fixes and improvements

* Thu Nov 19 2026 mFat <newmfat@gmail.com> - 4.7.6-1
- Added more limpv decoder options
- Added custom DNS settings
- Fixed XMLTV guide imports into the Windows WSLc container
- Bug fixes and improvements

* Wed Nov 18 2026 mFat <newmfat@gmail.com> - 4.7.5-1
- Performance improvements

* Tue Nov 17 2026 mFat <newmfat@gmail.com> - 4.7.4-1
- Adds system tray and a run in background option
- Bug fixes

* Mon Nov 16 2026 mFat <newmfat@gmail.com> - 4.7.3-1
- Faster IPTV stream initialization

* Mon Nov 16 2026 mFat <newmfat@gmail.com> - 4.7.2-1
- Stability and performance improvements

* Mon Nov 16 2026 mFat <newmfat@gmail.com> - 4.7.1-1
- Bug fixes and performance improvements

* Mon Nov 16 2026 mFat <newmfat@gmail.com> - 4.7.0-1
- Bug fixes

* Sun Nov 15 2026 mFat <newmfat@gmail.com> - 4.6.9-1
- Fix EPG grabber locking builtin server

* Sun Nov 15 2026 mFat <newmfat@gmail.com> - 4.6.8-1
- Fix EPG grabber locking builtin server

* Sun Nov 15 2026 mFat <newmfat@gmail.com> - 4.6.7-1
- Performance improvements.
- Better handling of large playlists.

* Sun Nov 15 2026 mFat <newmfat@gmail.com> - 4.6.6-1
- Performance improvements.
- Better handling of large playlists.

* Sat Nov 07 2026 mFat <newmfat@gmail.com> - 4.6.5-1
- Make the Organic theme the default for new installs.
- Fix gaps at the rounded corners of menus and other popups in the Organic theme.
- Keep the window title readable when switching between light and dark while the app is open.
- Show pressed, switched-on, disabled and focused controls more clearly in the Organic theme.
- Show the Flatpak recordings folder by its real location, with clearer guidance when it is unavailable.

* Sat Nov 07 2026 mFat <newmfat@gmail.com> - 4.6.4-1
- Improve built-in server first-run setup and channel onboarding, including retry and dismissal behavior.
- Show clearer Windows setup diagnostics, prerequisite actions, and credential-safe error details.
- Strengthen built-in server startup readiness checks and Windows package validation.
- Enlarge the Windows app icon and refine Linux and macOS icon sizing.
- Restore macOS Apple Silicon builds on supported runners.

* Fri Nov 06 2026 mFat <newmfat@gmail.com> - 4.6.3-1
- Improve Windows built-in server setup with clear prerequisite checklists and actions under failed checks.
- Detect unavailable hardware virtualization and keep the built-in server disabled until the user explicitly retries.
- Resume WSL setup after restarting Windows and keep playlist imports to remote servers available during local setup.
- Fix verification of Windows backend settings-folder permissions for canonical account identities.

* Fri Nov 06 2026 mFat <newmfat@gmail.com> - 4.6.2-1
- Fix HDHomeRun channel scans returning no services in the Windows built-in server.
- Support simultaneous HDHomeRun tuner streams through explicit Windows UDP forwarding while keeping HTTP and HTSP on loopback.
- Use the configured tuner and validate its network route, including already discovered frontends.
- Remove the unconditional startup broadcast wait and fix Windows built-in scan-table loading.
- Improve backend health checks and settings-folder permissions.

* Fri Nov 06 2026 mFat <newmfat@gmail.com> - 4.6.1-1
- Speed up repeat startup of the built-in server on Windows.
- Migrate Windows server settings safely to persistent Linux storage and keep automatic backups.
- Avoid redundant offline-image verification and playlist migration during startup.
- Improve Windows build reliability and offline backend publication.

* Thu Nov 05 2026 mFat <newmfat@gmail.com> - 4.6.0-1
- Probe recording folder writes and track applied server storage
- Validate recording folders and retry built-in server updates
- Add Windows built-in TVHeadend backend using WSL Containers
- Fix recording indicator remaining active after jobs finish
- Added Space to pause/resume when the player has focus.

* Fri Oct 30 2026 mFat <newmfat@gmail.com> - 4.5.0-1
- Let Set Up Channels choose which server receives the channels.
- Replace the channel setup form with choice cards.
- Fix the channel setup dialog layout.
- Fix the volume slider.
- Rename Go to Playing Channel to Jump to Now Playing.

* Thu Oct 29 2026 mFat <newmfat@gmail.com> - 4.4.1-1
- Record local footage from the timeshift position
- Fix pause and resume without a seekable buffer
- Keep batched live read-ahead from moving the timeshift bar

* Thu Oct 29 2026 mFat <newmfat@gmail.com> - 4.4.0-1
- Add pause, skip, a seek bar and an opt-in disk timeshift buffer
- Add previous and next channel controls with Ctrl+PgUp/PgDown
- Add a Start channels faster setting that shortens mpv's stream probe
- Replace the blinking REC label with a Recording pill that opens Tasks
- Show the player bar's recording state for the active channel only
- Mark the playing channel with a play icon instead of an accent bar, and hide Status by default
- Put Play first in the player bar and add channel buttons to the tab order
- Switch to Material Symbols Outlined icons with an outlined play button
- Make the status bar taller and pad its contents

* Thu Oct 29 2026 mFat <newmfat@gmail.com> - 4.3.0-1
- Add an Organic look in Settings > Appearance, beside TVHplayer and the Qt styles
- Add Accent color and Window color settings, with GNOME blue as the default accent
- Add channel list row sizes and row styles; row dividers are off by default
- Let channel list columns be resized and remember their widths
- Hide the channel number column by default
- Switch the stream profile from the playback menus; playback restarts on the new profile
- Check for updates and offer a Download button for new releases
- Show the Cast button in blue while casting
- Show the volume level on the mute button and use sharper fullscreen and SVG icons
- Put play, volume and recording shortcuts in the Playback menu
- Let Tab leave the channel list and other tables
- Keep player bar controls from taking focus on click
- Fix the ambiguous Ctrl+- shortcut for shorter channel rows
- Use macOS keys for quit, fullscreen and help, and in key names in text

* Thu Oct 29 2026 mFat <newmfat@gmail.com> - 4.2.2-1
- Add File → Manage Servers to add, edit and test servers in one place
- Check saved remote servers in the background and update their status dots automatically
- Add an Apply button to the connection dialog
- Verify the HTTP playback endpoint when testing HTSP servers
- Normalize server addresses to http:// and keep the right default port for port-less addresses
- Don't discard the config when a saved server address can't be parsed
- Add a Live resize setting; panes resize only on release by default before Qt 6.11
- Update the built-in log viewer live and keep log viewers in front of Server Management
- Rename File → Playlists to Manage Playlists

* Thu Oct 29 2026 mFat <newmfat@gmail.com> - 4.2.1-1
- Add provider-aware IPTV imports
- Let IPTV source settings update credentials without duplicating playlists
- Fix MPV render shutdown race
- Fetch fresh Now/Next via lightweight mode=now grid instead of full channel sync
- Match live EPG grid results by channel UUID, not stale HTSP event IDs
- Only show No EPG after a successful programme query
- Do not label locally expired EPG programmes as missing
- Stop publishing SHA sidecars and the Fedora source RPM

* Wed Oct 28 2026 mFat <newmfat@gmail.com> - 4.2.0-1
- Play with libmpv only on every platform; VLC is gone
- Cast live channels to Chromecast from the player bar
- Ship Chromecast with every packaged build
- Show channel logos when the TVHeadend server has none
- Show which Chromecast is playing under the player logo
- Flatpak title-bar button order follows Plasma without reading the host's kwinrc
- Use the TVHplayer app bundle name on macOS

* Thu Oct 29 2026 mFat <newmfat@gmail.com> - 4.1-1
- Plays with mpv only; VLC is no longer a playback engine or package dependency
- New AppImage for Linux: one file that runs on Ubuntu 24.04, Debian 13, Fedora 40 and newer
- New Windows installer, and Windows plays with mpv without VLC or anything else to install
- macOS builds for Apple Silicon and Intel play with mpv, without VLC or Homebrew
- Recording to this computer works on Windows and macOS, with no console window on Windows and MP4 files that play after stopping
- The app starts with mpv on Ubuntu 24.04, where Auto deinterlacing stopped it
- Without VLC, the app plays with mpv on Linux X11 desktops too
- The window shows the TVHplayer icon on Windows and macOS, and the app icons are sharp at every size
- The Flatpak builds on ARM and no longer asks for access to the notification service

* Tue Oct 27 2026 mFat <newmfat@gmail.com> - 4.0.1-1
- Release 4.0.1

* Tue Oct 27 2026 mFat <newmfat@gmail.com> - 4.0-1
- Release 4.0

* Fri Oct 23 2026 mFat <newmfat@gmail.com> - 3.5.5-1
- Package the built-in Tvheadend server

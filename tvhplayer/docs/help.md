# TVHplayer User Guide

TVHplayer is a desktop app for watching and recording live TV. It plays channels from Tvheadend, the open-source TV streaming server: either the built-in server that comes with TVHplayer on Linux, or any Tvheadend server you already run.

## Getting Started

### Installation

Install TVHplayer from [Flathub](https://flathub.org/apps/io.github.mfat.tvhplayer), or download the deb, rpm, macOS or Windows build from the [Releases](https://github.com/mfat/tvhplayer/releases) page. The Flatpak, deb and rpm include the built-in server.

### The built-in server

On Linux, TVHplayer runs its own Tvheadend. It starts when TVHplayer starts and stops when TVHplayer quits, and it is kept apart from any Tvheadend already installed on the computer. Its channels, recordings and settings stay between sessions. It is listed as **Built-in server** in the **Source** menu above the channel list.

Choose **Menu → TV Sources…** and click it to see its status, and to start or stop it. **⋯** has its web interface (**Open Web Interface**) and its log (**Server Log**).

### TV sources

A TV source is anything that has channels: a playlist, an Xtream Codes account, a Stalker portal or a Tvheadend server. **Menu → TV Sources…**, or the button beside the **Source** menu, lists them all with their type. Click one to see its page. On the page of a server, **Networks** lists where its channels come from, and **Edit…** changes its address and login. Click the name at the top of a page to change it. The other settings of a page are taken at once.

### Connecting to your own Tvheadend server

1. Choose **Menu → TV Sources…**, or **Manage TV Sources…** in the **Source** menu above the channel list.
2. Click **Add TV Source…**, choose **TVHeadend server** and click **Next**.
3. Enter a name and the server address, for example `192.168.1.10`. Omitted schemes default to `http://`, and HTTP defaults to port 9981. Include `https://` for HTTPS or an explicit port for a reverse proxy, for example `http://myserver:80`.
4. Choose the **Connection method**. **HTSP (recommended)** (port 9982) is the default and provides live channel and recording updates. Use **HTTP / HTTPS** when HTSP is unavailable.
5. Enter your Tvheadend username and password, if the server asks for one.
6. Click **Save and Connect**. A server that is off can be saved too.

Servers are checked when this window opens. Where a server's channels come from is under **Networks**. **Connected** means the connection checks passed; it does not guarantee playback. **Partly connected** means live TV works but the server address does not answer. When a server **cannot be reached**, **Edit…** on its page says why, and lets you correct it. **⋯** duplicates a server, and **Remove Source** removes it from TVHplayer. Pick a server in the **Source** menu above the channel list to load its channels; TVHplayer starts on the server you used last.

### Setting up channels

A Tvheadend server gets its channels from networks: an antenna, cable or satellite dish, or IPTV. Choose **Menu → Add TV Source…** (Ctrl+I), or **Add Network…** on the server's page in **TV Sources**. It also opens by itself the first time the built-in server starts without channels. With **Add TV Source…**, choose **Antenna, cable or satellite** and the server with the tuner. **Add Network…** adds to the server you are looking at. It works for any server whose login may change its settings.

- **Antenna, cable or satellite** uses the TV tuners of that server: USB and PCIe tuners as well as SAT>IP and HDHomeRun tuners on your network. Every tuner found is listed. The refresh button beside them searches again; an HDHomeRun that was just turned on can take 15 seconds to show up. Choose the signal, the tuners to use, and your country and transmitter, then **Scan**. For a dish, say how it is connected: to one satellite, or through a switch for two or four, and choose the satellite at each position. The server tries each frequency used there and adds the channels it finds; the TV guide fills in from the broadcast within minutes. Encrypted channels are left out unless you ask for them. If you cancel, nothing is added.
- **IPTV** is described under [Adding IPTV channels](#adding-iptv-channels).

**Networks**, on the page of a server in **Menu → TV Sources…**, lists them. Click one to open its page; **All networks** goes back to the list. What you change there is saved at once, unless it has a **Save** button. On the page of an antenna, cable or dish you can:

- **Scan…** it: **Rescan** looks for new channels, or switch to another transmitter, region or satellite, for example after a move. The old channels stay until the scan has found new ones.
- tick the **Tuners** that receive it. A tuner you connected later is pointed out here. With more tuners you can watch and record more channels at once.
- see what was received on each frequency (**Show**, beside **Last scan**). A scan counts services: TV, radio and data. Not all of them become channels, so there can be more services than channels.
- click its name to give it one of your own, which the server and your other devices show too. Emptied, it is called by its place again. Playlists are renamed the same way.
- **Remove Network** with its channels.

Adding an antenna, cable or satellite that the server already has scans it again for new channels, rather than adding it twice.

IPTV networks that were not added with TVHplayer are listed too. For a playlist, **Add Channels…** makes channels of its streams that work. Streams entered by hand are listed on the page: **Edit…** changes a channel's name, number and stream address or removes it, and **Add Channel…** adds one. Below are how many streams may run at the same time, how long to wait for a stream to start, and whether the network is used at all. **Edit…** under those changes the network's name, the playlist's web address and how often it is read again, and **More Options** has the server's other settings for it. **Remove Network** removes the network with its channels.

## Using TVHPlayer

### The window

The buttons down the left edge open the channels, the program guide and the recordings. Beside them are the groups, with your **Favorites** and the channels you watched last under **Recents**, and then the channels. The **Channel sidebar** button over the player hides all of this, and brings it back.

The row over the player says what is on and until when. Messages show there too, and so do warnings about disk space or a subscription that ends. At its end is **Menu** (F10), with the app's settings, playback commands and help. On macOS the menus are at the top of the screen: **TV Sources…** and **Settings…** are under **File**, and the rest of what this guide finds in **Menu** is under **View**, **Playback** and **Help**.

The bars in that row say how well the channel comes in. For a tuner they show the strength of the signal, when your login on the server may see it. For a stream they show its speed, and turn orange when the picture had to wait for data. Click them for details.

### Watching live TV

Double-click a channel, press Enter on it, or press the round play button under the picture. While a channel plays, the button pauses it and goes on from the same place; Space does too. P, or **Menu → Playback → Stop Playback**, stops it. Under the buttons is the program that is on, from its start to its end: the grey part can be gone back to. Click **LIVE** (or the time behind live) to catch up. The bar also has sound, the previous and next channel, Record, subtitles and sound tracks, Chromecast and fullscreen.

While a channel starts, a spinner shows what the server is doing. For tuner channels it also shows the reception, for example **Signal weak (SNR 11 dB)**. If a channel will not start or stops, the reason the server gives, such as **No free adapter**, shows on the picture and in the row over it.

Press F or F11 for fullscreen and Escape to leave it. Right-click the picture for playback, recording and channel options. **Menu → Jump to Now Playing** (Ctrl+J) selects the playing channel in the list.

The **Detach the player** button under the picture gives the player a window of its own, and the channels spread over the main window. **Put Player Back**, or closing the player's window, brings it back. What you watch goes on all the while. **Keep on top** keeps it over other windows; on Wayland, use the menu of the window for that, where the desktop has it.

### Watching several channels at once

The **Split player** button over the player adds another pane. Double-click a channel to play it in the selected pane, or drag a channel to any pane. The selected pane has a blue edge: it is the one you hear, and the one the buttons, recording and the menu are for. Click another to select it, and close one with the ✕ in its corner. Up to nine channels can play. Each needs a tuner or a stream of its own, so a provider or the tuners may allow fewer.

### When nothing is playing

The player offers the channel you watched last, and shows that are on now or start within 30 minutes on your favorite and recent channels. Click one that is on to watch it. For a playlist or an account with movies and series, **Continue watching** has those you have not finished. In **Settings → Content** choose groups to suggest from too, or turn off the last channel, Continue watching or the suggestions. When a channel stopped by itself, the reason shows there with **Try Again**.

Shows that are on stand side by side with how far they are, and those to come are listed under **Coming up** in the order they begin, your teams' matches among them. Beside each is why it is offered: Favorite, Recent, the group or the team. A channel without a logo shows its initials.

**Settings → Content → Background** chooses what is behind them: black, one of twelve pictures, or **Random** for a different one each time TVHplayer starts. Three of them are light, and the words over them are dark. Most move slowly while the screen is seen; turn off **Animate the background** to keep them still. They are still as well where your system has animations turned off.

**Remind Me**, beside a show that has not started, tells you a minute before it does: with a button over the player that plays it, and with a notification while you use another app. TVHplayer has to be running for that.

Add your teams and leagues in **Settings → Content → Favorite teams and leagues**, and their matches of today are suggested from all your channels. They come from the TV guide, so a match shows only when the guide names both sides, in the title or the line under it.

With **Settings → Content → Use online recommendations**, TVHplayer asks two free services for what the TV guide lacks. It is off until you turn it on, and each service has a switch of its own.

- [TVmaze](https://www.tvmaze.com) gives the last channel's show a picture and a description. Only the name of the show is sent.
- [SportScore](https://sportscore.com/) says who plays when the guide only has the name of the league, such as "Premier League Football". It is asked for the league's matches of the day. Your teams are not sent. When several matches fit the time of the program, none is shown.

In the recordings view the player shows the selected recording. **Back to Live TV**, under the picture of a recording, plays the channel you watched last. One you did not watch to its end can be resumed where you left it, or started over.

### When TVHplayer starts

**Settings → Playback → Startup** has what happens when you open the app:

- **Play when TVHplayer starts**: nothing, the last channel, what you watched last, or one of your favorite channels. What you watched last can be a movie or an episode, which goes on where you left it. After an episode you finished, the next one plays.
- **Open on**: the view to show first. **Automatic** is Channels, or for a source with movies and series the one of them you used last.
- **TV source**: always the same source, or the one used last. A favorite channel opens the source it is from.
- **Start in full screen** and **Start with the sound off** are for what plays by itself at the start.

Nothing plays by itself when TVHplayer starts in the background at login, or when you choose something else before the channels are there.

### The TV guide

The **Program Guide** button at the left (Ctrl+G), or **Show in TV Guide** on a channel's right-click menu opens the guide: every channel against time, at the selected channel and the time now. What you are watching goes on in the corner; the button there, the **Channels** button at the left or Escape brings it back to its full size. Double-click a programme or press Enter to watch its channel. Use its Record button or Ctrl+R to record a programme, or to cancel its recording. Home goes back to what is on now.

**Search** (Ctrl+F) finds channels, and programmes by name, description or the people in them, for as many days as the guide has. Beside it, choose when the programme is on, such as **Tonight** or **This weekend**, and its type, such as **Sport**. Both also work without typing anything. Choose a group to see and search only its channels. The programmes found are listed beside the guide: select one to go to it, or right-click it to watch or record. Not every guide says what type its programmes are.

**Show EPG** on a channel's right-click menu lists that one channel's programmes.

### Sound, subtitles, and picture

The **Playback** menu, also at the bottom of the right-click menu on the picture, lists the playing channel's sound tracks (for example another language or audio description) and its subtitles, DVB and teletext subtitles included.

To always start with your language, choose it under **Settings → Playback → Languages**. Each source can have its own: choose **Languages for** it in the **Playback** menu, or **Languages** on its page in **Menu → TV Sources…**. It applies from the next channel you start. A track you pick from the menu holds until you change the channel.

Under **Playback → Subtitles**, **Position** moves subtitles up, **Timing** shows them earlier or later for this channel, and **Text Size** changes text subtitles; DVB subtitles are pictures and keep their size.

**Deinterlace** smooths broadcasts sent as interlaced video, such as 1080i HD channels. **Automatic** does it for streams marked as interlaced, **Always** for every stream, and **Off** shows the picture as sent.

### Watching on a TV with Chromecast

The cast button in the player bar plays channels on a Chromecast or a TV with Google Cast built in. The TV must be on and on the same network as this computer.

1. Click the button. The menu searches each time it opens and lists the TVs it finds.
2. Choose one. The channel you are watching moves there, and channels you choose next play there too. The volume and mute controls then work the TV.
3. Choose **This computer** to bring the channel back, or **Stop Casting** to end it.

If your TV is not listed, choose **Search Again**, or **More Options → Connect by IP Address…**. If a channel does not play on the TV, try another **Cast Stream Profile** there; **Automatic** has this computer prepare the channel for the TV, in its original size, then tries the server's profiles and remembers which one worked. TVHplayer has to stay open while you cast: the channel reaches the TV through it.

If the TV shows a black screen and TVHplayer says the TV could not reach this computer, a firewall on this computer is blocking it. Allow incoming connections for TCP ports 47210 to 47219. With Ubuntu's firewall: `sudo ufw allow 47210:47219/tcp`. On Windows, allow TVHplayer when Windows asks, for private networks.

### Customizing the channel list

Each channel shows its logo, what is on now with its times and how far it has got, and what is next. A red dot marks a channel that is being recorded.

The search button above the list (Ctrl+F) finds channels by name or number, and by the programs they show now or next. Escape closes the search.

**Settings → Channels** has the choices for the list:

- **Show channels as** a **Table with columns** puts each detail in a column of its own, with the channel type (Radio, SD, HD, UHD, Encrypted) and a status column among them. Choose the columns under **Table**, or right-click the column headings. Drag a heading to move its column, and click it to sort.
- **Row size** makes the rows taller or shorter, like Ctrl++ and Ctrl+-.
- Channel numbers, logos, the progress bar, recording marks, the groups (the channel tags set on your server), and channels that are turned off on the server can be shown or hidden.
- **Reset the channel list** brings back the defaults.

**Menu → Reload Channel List** or F5 reads the channels from the server again, for example after you change them in the Tvheadend web interface.

Your choices are saved and used the next time TVHplayer starts. The program and type columns only fill in when your server has guide data and service information for the channels. Some servers only share the channel type with admin users.

### Channel logos

Channels show the logo the server has for them. For channels without one, download the picons project's logos under **Settings → Channels → Channel logos** (about 25 MB, light or dark to suit your theme). TVHplayer then picks each missing logo by the channel's name. **Update Picons** fetches the newest pack and **Remove Picons** deletes it. **Show channel logos** turns logos on or off.

### Editing channels

Right-click a channel to change it on the server, so every app connected to that server sees the change:

- **Add to Favourites** puts the channel under **Favorites** in the groups beside the channel list. **Remove from Favourites** takes it out.
- **Rename…** gives the channel a name of your own, kept when the server scans again.
- **Change Number…** sets its number, such as 12 or 12.1. The list is sorted by number.
- **Hide Channel** turns the channel off on the server. To bring it back, turn off **Hide channels turned off on the server** under **Settings → Channels**, then right-click it and choose **Show Channel**.

These need a login that may change the server's settings. The built-in server always has one.


### Playlists, accounts and portals

**Menu → Add TV Source…** can add a playlist, an Xtream Codes account or a Stalker portal. No server is needed. Choose it in the **Source** menu above the channel list. Its channels are never mixed with those of another playlist or server.

- **Favorites:** right-click a channel and choose **Add to Favorites**. Choose **Favorites** in the groups beside the channel list to see them.
- **Names and numbers:** right-click a channel and choose **Rename…** or **Change Number…**. They stay when the playlist is read again. **Use the Provider's Name and Number** undoes both.
- **TV guide:** it comes with the playlist when the provider has one. For channels without one, TVHplayer looks for free guides online by country; the first time takes a minute or two, and not every channel is found. A guide that ends within a few days is carried on with another in the same way. The playlist's page in **Menu → TV Sources…** says how many channels have no guide. **Find Guides…** there lists them, looks for guides again, and lets you choose one for a channel, use a guide of your own, or turn the search off. If a channel shows no programmes, or the wrong ones, right-click it and choose **Choose Guide…**. **Show programs later by** there moves them when the times are off; use a minus sign for earlier. Recordings already planned keep their times. The guide lists the first 500 channels with programmes in the group you chose; choose another group to see others.
- **Recording:** use **Record**, or press Record on a programme in the guide. The **Recordings** button at the left lists the playlist's recordings, and **+** there records the selected channel at a time you set. **Remove From List** keeps the recorded file. TVHplayer has to be open and the computer awake. If a stream stops, the recording goes on in a second file. A programme from the guide is recorded with extra minutes before and after, as set under **Settings → Recordings**. When your provider has no stream left for the next programme, the extra minutes end when it begins.
- **Several streams:** if your provider allows only some streams at a time, a planned recording comes before the channel you are watching.
- **Channels that change:** when a favorite, or a channel you renamed or plan to record, is gone from the playlist or has become another channel, TVHplayer says so and does not guess. Nothing is recorded from it. Add the right channel to your favorites, or plan the recording again.
- **Fewer channels:** **Select Channels…** on the playlist's page in **Menu → TV Sources…** lets you pick the groups and channels you want. The others are left out of the channel list, the search and the TV guide, and can be selected again at any time. New channels and groups from your provider are shown, except in a group you left out entirely. A favorite you leave out stays under **Favorites**.
- **Managing them:** **Menu → TV Sources…** lists your playlists, with the number of channels. Click one to see when it was updated, and to refresh or remove it. **Edit…** changes its address and login, and **Update automatically** when it is read again; your favorites and recordings stay.

### Adding IPTV channels

You can add internet TV channels from a playlist, an Xtream Codes provider or a Stalker portal.

1. Choose **Menu → Add TV Source…** (Ctrl+I), then **IPTV** and **Next**. The channels are added to TVHplayer itself. To put them on a Tvheadend server, which can record them and share them with your other devices, choose it under **Add channels to**.
2. Choose **Playlist** and paste its web address or pick a file, or choose **Xtream Codes** and enter the server address, user name and password.
3. For a Stalker portal, choose **Stalker portal** and enter the portal address and MAC address your provider gave you. Under **More Options**, fill in the serial number and device IDs only if this account already uses them in another app. A portal can be added to TVHplayer itself or to the built-in server, not to a server elsewhere. Its channels play while TVHplayer is open.
4. If the provider requires them, choose its user agent and add other headers under **More Options**. **?** there adds the common ones. These are used both to fetch the channel list and to open its streams; headers attached to an individual playlist entry take precedence. If a provider accepts only well-known players, pick VLC or Chrome from the **User agent** list.
5. Click **Next**, choose the groups and channels you want, and click **Add Channels**. Some playlists have channels that only a Tvheadend server may be able to play, such as multicast streams. TVHplayer says how many it left out, and **Details…** names them.

The rest of this section is about channels on a server; see [Playlists, accounts and portals](#playlists-accounts-and-portals) for the others. The channels appear in the channel list when they are added. Their streams are not tested. To find channels that do not work, choose **Settings → Channels → Check channels now**.

The server keeps the channels, so TVHplayer does not read the playlist again by itself unless you ask it to. When your provider adds or removes channels, or changes their addresses, refresh it. To manage your playlists, choose **Menu → TV Sources…**, the server, and click one under **Networks**:

- **Refresh** reads the playlist again now: new channels are added, channels that left the playlist are removed, and existing channel addresses are updated. Previous queued stream checks for this playlist are stopped; existing channels are not automatically retested. Use **Settings → Channels → Check channels now** when you want to test them.
- **Select Channels…** changes which of its channels are on the server.
- **Edit…** changes the playlist's address, Xtream Codes server, username, password, user agent, or other headers. Changes are saved at once, also while the playlist is being updated or the server is off. A new password or new headers are written into the playlist's channels on the server without reading the playlist again, as soon as it can be reached; use **Settings → Channels → Check channels now** to test the channels with them. A new address or username, for example when your provider moves to a new domain, is read from there and the existing channels are updated without retesting every stream, keeping their recordings and guide. If the new address does not work, nothing is changed.
- **Settings → Channels → Update playlists** reads your playlists again by themselves, from every 6 hours to every week or when TVHplayer starts, while TVHplayer is open. **Update automatically**, on the page of a playlist, gives that one its own choice. The built-in server is not started just for this.
- While channels are checked or a playlist is updated, the row over the player and the list say how far it has got. Click it over the player to open that playlist.
- If your provider uses Xtream Codes accounts, as many M3U links do, the list says when a subscription has expired or is about to, and so does the row over the player. Other playlists do not tell when they end.
- **Channel check** says how many channels worked in the last check. Click the number that are **not working** to see which.
- **Remove Network** removes the playlist and its channels.

### TV guide for internet channels

After you import channels, TVHplayer looks for free TV guides for them by itself and keeps them up to date while it runs. The first time takes a few minutes, because a country's guide is a large download. This works for the built-in server and any other server running on this computer. For a server on another computer, turn on **Find missing program guides online** on its page in **Menu → TV Sources…**. The page says how many channels have no programmes on the server. TVHplayer then shows programmes for its channels that have none, on this computer only. It says how many it found: broadcasters of some countries are in no free guide. You can record them, but not as a series, and if the times change the recording does not follow.

A channel gets a guide by itself when a guide has the same channel for its country. TVHplayer reads the country from the channel's group or name, such as "UK SPORT" or "UK: BBC One". When no country is given it does not guess, because channels in different countries often share a name.

To give a channel a guide yourself, right-click it and choose **Choose Guide…**. Pick one from the list, or search for another name. Some channels are listed by region, such as "ITV1 London". **Show programs later by** moves the times, for example 60 minutes for a "+1" channel.

The page of a server in **Menu → TV Sources…** says how many of its channels have no guide. To see them, choose **Find Guides…** there, or **Program Guide Settings…** when all have one:

- **Manually Select Guide…** picks a guide for the selected channel.
- **Update Now** downloads the guides again and looks for new ones.
- **Find guides for my channels automatically** turns the search on or off.
- **My Guides…** lists the guides in use. You can add your own by its web address or from a file, remove one, or change how often it is updated. A guide you remove is not added again.

For a playlist, **Online Guides…** in its **Program Guide** window, or **Settings → Channels → Online TV guides**, shows where these guides come from: the free services iptv-epg.org and epgshare01. They are asked for the guides of countries. Your channels and playlists are not sent to them. There you can:

- turn a service off, or leave out a country
- see which guides are used and by how many channels, update one, or remove one so that it is not added again
- follow an update and stop it. The first one for a long playlist can take ten minutes, and has to finish before the programs show.
- choose **Show Log** to see what the last updates found, and **Copy Log** to send it with a bug report

Playlists and portals that come with their own guide need nothing else. If a guide cannot be downloaded, or has far fewer programmes than before, the last good copy stays in use.

A server on another computer cannot take a guide from TVHplayer. Its own guide grabbers are set up in its web interface.

### Recording

The **Record** button under the picture records the playing channel:

- **Record on server…** (Ctrl+R) records on the Tvheadend server, for as long as you choose. The file stays on the server.
- **Record on this computer** (Ctrl+Shift+R) records with ffmpeg into your recordings folder, for as long as you choose. Several channels can record at once.

If you have rewound or paused the playing channel, **Record on this computer** offers **Record from the position I was watching**, selected by default. It saves the buffered footage from the position where you opened Record, then continues with incoming live footage. The selected duration is additional recording time after you confirm. Uncheck the option to record live using your normal settings.

Recordings from the buffer use MPEG-TS (`.ts`) and do not apply the format or extra ffmpeg options in Settings. They may begin at a nearby earlier keyframe. Playback resumes when recording starts; keep it running, because a long pause can fill the buffer and stop incoming footage. Stopping playback or changing channels ends the buffered recording. If the chosen start has expired while the dialog was open, seek back and try again. **Stop recording** and the recording timer work as usual.

While recording, the button turns into Stop: Ctrl+E stops the server recording and Ctrl+Shift+E the one on this computer.

To schedule a programme, open the TV guide or **Show EPG** and record it from there. Recordings on the built-in server go into the same recordings folder as recordings on this computer.

### Recording settings

**Settings → Recordings**:

- **Save recordings in** sets the recordings folder, your Videos folder by default.
- **Warn when free space is below** warns when the folder is nearly full (5 GB by default; 0 turns it off).
- **Format** chooses MPEG-TS (the default), MP4 or Matroska for recordings on this computer. **Extra ffmpeg options** are added after the format's own.
- **Built-in server**: the built-in server starts each recording 2 minutes early and ends it 5 minutes late, in case the broadcast runs early or late. Change the margins here.

**Settings → Conversion** makes an MP4 copy that video editors seek through smoothly: a constant frame rate, a keyframe every second and AAC sound. **Convert recordings when they finish** does this for every new recording, and can delete the original once the copy is made. Any recording can also be converted from its right-click menu in the list of recordings.

### Recordings under way

The button with a dot in the row over the player says how many recordings run, on the server and on this computer. Click it to see them with the time that is left, the conversions under way, and what is recorded next, and to stop or cancel them. A sign beside the number means that a recording failed: the reason is there, and **Dismiss** puts it away. **Show All Recordings** lists the rest.

The **Recordings** button at the left lists the recordings of the source chosen above the list, beside the player: those that run, those planned, and those recorded or failed, with the reason. Choose a state to see only those, or search by title or channel. Double-click a finished one, or press **Play**, to watch it here: you can go to any place in it, skip 10 seconds back or 30 forward, and choose how fast it plays. The other buttons under the list stop, cancel or show the selected one. Under the states is the space left where recordings are saved; a server tells it only over HTSP. **⋯ → Server Status…**, on the page of a server in **Menu → TV Sources…**, shows its connections, tuners and signal.

### Overlapping recordings

When scheduled recordings overlap on more channels than the server has tuners, TVHplayer says so once and lets you choose the recording that must not be missed; the server then records that one first. Channels on one multiplex share a tuner, and IPTV channels need none. This needs a login that may read the server's settings.

### Sleep

While this computer is recording, TVHplayer keeps it from going to sleep. It also stays awake while a recording is scheduled on the built-in server or another server on this computer; turn that off under **Settings → Sleep**. TVHplayer has to stay open for the built-in server to record, so it asks before quitting while it records to this computer or has recordings scheduled on the built-in server.

## Appearance

**Settings → Appearance**:

- **Application style**: TVHplayer, the app's own look; Organic, its rounder, warmer look from Jottr; or any style Qt offers on your computer, such as Breeze or Fusion.
- **Theme**: Follow System, Light or Dark.
- **Accent color**: the color of selections, focus and the main buttons, in every style.
- **Window color**: the background of windows and panels, in the TVHplayer and Organic styles. Organic's default is Paper.
- **Use TVHplayer's own title bar** (GNOME and KDE on Wayland, and KDE on X11): a title bar drawn by TVHplayer in place of the desktop's. Takes effect the next time TVHplayer starts.

## Playback

TVHplayer plays with **mpv** (libmpv), drawing into the window on Wayland and X11 so the interface stays sharp at fractional scale.

While a channel plays, the bar's seek bar, pause, and ±10 s buttons move within what mpv has buffered. **LIVE** shows how far behind you are; click it to catch up. The same commands are in the **Playback** menu. mpv keeps about a minute of HD in memory. **Settings → Playback → Keep the timeshift buffer on disk** sets `--cache-on-disk` for much longer, until the chosen disk limit is reached, then buffering continues in memory. The limit is checked every half-second, so writes can slightly exceed it. The file is deleted when the channel stops. Applies the next time a channel starts.

**Settings → Playback → Start channels faster** sets mpv's `--demuxer-lavf-analyzeduration=0.5`, for a slightly quicker picture. Turn it off if sound or a sound track goes missing. Applies the next time a channel starts.

**Settings → Playback → Hardware decoding** defaults to Software (CPU) on Windows and Hardware — automatic elsewhere. Hardware — automatic picks a safe GPU decoder; Hardware — copy-back, NVIDIA — copy-back, and (on Windows) Direct3D 11 — copy-back decode on the GPU then copy frames into system memory, which is often more reliable inside TVHplayer. If video has artifacts, switch back to Software and reopen the channel. Changes apply when the next stream starts; Playback Statistics shows the decoder actually in use.

## Keyboard shortcuts

Press F1 (**Help → Keyboard Shortcuts**) for the full list. The most used ones:

| Key | Action |
|---|---|
| Enter | Play the selected channel |
| P | Play or stop |
| Ctrl+PgUp / Ctrl+PgDown | Previous or next channel |
| M | Mute or unmute |
| Ctrl+Up / Ctrl+Down | Volume |
| F or F11, Escape | Fullscreen, leave fullscreen |
| Ctrl+F or S | Search channels |
| Ctrl+J | Jump to now playing |
| F5 | Reload the channel list |
| Ctrl+G | TV guide |
| Ctrl+R, Ctrl+E | Record on the server, stop it |
| Ctrl+Shift+R, Ctrl+Shift+E | Record on this computer, stop it |
| Ctrl+I | Add a source of channels |
| Ctrl+, | Settings |

## Troubleshooting

- **A channel will not start**: read the reason on the picture or over it. **No free adapter** means every tuner is busy; a weak signal shows while the channel starts.
- **Cannot connect to a server**: check that Tvheadend is running and reachable, and that the address includes `http://` and the port. Its page in **Menu → TV Sources…** says what went wrong, and **Try Again** there connects again.
- **Built-in server problems**: open its log on its page in **Menu → TV Sources…**, under **⋯ → Server Log**.
- **Imported channels are missing**: when **Settings → Channels → Hide channels that do not work** is on (it is off by default), channels that fail the stream test are hidden. Turn it off to see them all, or **Check channels now** to test them again.
- **A channel is faded and says Not working**: its stream failed the server's last test after an import or **Check channels now**. Right-click it and choose **Test Stream Again** to have the server try it now; the mark goes away when it works. To stop marking channels, turn off **Settings → Channels → Mark channels that do not work**.

**Help → Open Log Folder** opens the folder with `app.log` (TVHplayer) and `tvheadend.log` (the built-in server). Please attach both when you [report a bug](https://github.com/mfat/tvhplayer/issues/new).

## Additional Resources

- [Tvheadend documentation](https://docs.tvheadend.org/documentation)

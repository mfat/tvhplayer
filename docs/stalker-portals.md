# Stalker portals

Playlist → *Stalker portal* imports the live channels of a Stalker (Ministra)
account into the built-in server on Linux.

- `core/stalker.py` signs in and reads channels. The protocol follows Kodi's
  `pvr.stalker`; iptvnator's notes supplied where portals differ from it.
- `core/stalker_helper.py` listens on 127.0.0.1 while the built-in server
  runs. Channels on the server hold an address of the helper, which asks the
  portal for a new stream address at each start and redirects ffmpeg to it.
  Streams on the portal's own host that need the login pass through it.
- The helper's port is saved as `portal_port`. When another program has it,
  the channels are given the new port after the server starts.
- One session per account is shared by imports and playback, because a second
  sign-in ends the first. Keep-alive messages never sign in, so a set-top box
  that takes the account over keeps it until a channel is opened here.
- A portal may tie the first device ID it sees to the MAC address for good.
  Nothing is ever made up or derived; only what the user typed is sent.
- An empty or incomplete channel list is an error, never a reason to remove
  channels. One real portal sent an empty list minutes after its full one.
- Adult groups are read one by one when the whole list leaves them out.
- A new link that has lost the channel's number, or names the portal as
  `localhost`, is repaired. When a portal gives no link, the channel's own
  address is used if it is a real one.
- The guide comes from `get_epg_info` and is kept as the source
  `portal:<state_id>`. The helper turns it into XMLTV; channels join it by the
  portal's `xmltv_id`, or by an ID made from the channel's number. It asks for
  72 hours, then 24, then 6, since a portal with many channels may run out of
  memory over a long guide. Only channels with programmes are written, so the
  others can take another guide. One real portal had programmes for 1,066 of
  its 11,741 channels.

Not supported: other servers (channels would stop when the app is closed), the
Windows container, films, series, and HLS streams that need the login.

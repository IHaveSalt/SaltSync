<div align="center">

<img src="saltsync/assets/icon.svg" width="96" alt="">

# SaltSync

**IHaveSalt's YT Downloader**

Download music and videos from YouTube, and keep your playlists in sync.

<img src="docs/download.png" width="720" alt="SaltSync downloading a playlist">

</div>

## Features

- One box for songs, videos, albums and whole playlists
- Tags and square cover art added to every song
- Sync a playlist again to get only the new songs
- Finds songs that YouTube has replaced with a new upload
- Paces itself to avoid YouTube's limits

<div align="center">
<img src="docs/syncTab.png" width="49%" alt="Synced playlists">
<img src="docs/downloaded.png" width="49%" alt="A finished playlist">
</div>

## Install

**Windows 10 or 11**

Download `SaltSync-Windows.zip` from [Releases](../../releases/latest), extract it and run `SaltSync.exe`.
If Windows shows a warning, choose **More info**, then **Run anyway**. The app isn't signed.

**Linux**

Needs Python 3.10 or newer. Choose **Code**, then **Download ZIP** on this page, extract it, and run this in the folder:

```
bash install.sh
```

SaltSync then appears in your app menu. To remove it, run `bash uninstall.sh`.

## Downloads failing?

Open Settings, choose **Update yt-dlp**, and restart. If YouTube still refuses, wait a few hours.

## Good to know

- SaltSync never deletes your files, even when a song leaves the playlist.
- It never asks for a password, and browser cookies are off by default.
- Only download what you have the right to. SaltSync isn't connected to YouTube or Google.

## Licence

[GPL v3](LICENSE). Built with [yt-dlp and other open-source projects](THIRD_PARTY.md).

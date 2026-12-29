# Disklavier Studio

A modern, Spotify-style Mac app and local Wi-Fi controller for **Yamaha Disklavier Mark IV** pianos that lets you take any piano-oriented song or track with piano from YouTube, transcribe it locally, and play it on the real piano in your home. Everything runs **100% locally on your home network** with no cloud accounts, no subscriptions, and no API keys.

![Disklavier Studio Home](docs/screenshot-home.png)

## Features

- **Paste a YouTube URL & Play It on Your Piano:** Paste in a YouTube URL of a piano rendition (or a track with piano) from your own recordings, public-domain performances, or videos you have permission to use, and play it right on your piano at home. Uses a built-in one-click setup for open-source local models (**Demucs** stem separation + **Transkun** + **ByteDance Kong** high-resolution piano transcription), packages a verified two-hand Disklavier Mark IV (`-ym4.MID`) file, uploads it straight to your piano over Wi-Fi, automatically saves it to an **Added from YouTube** playlist, and lets you monitor every stage live (**Downloading -> Stemming -> Transcribing -> Refining -> Mark IV -> Upload**).
- **Automatic Piano Discovery & Sleep/Wake Recovery:** Automatically finds your Disklavier Mark IV on Wi-Fi via UPnP SSDP + fast `/24` subnet port-3191 scanning. Automatically rescans if your router assigns a new DHCP IP and recovers cleanly after Mac sleep/wake.
- **Full Library Sync & Instant Fuzzy Search:** Indexes all PianoSoft, User Library, Built-in Playlists, CD/Audio, Network, and Demo albums into a local SQLite database with typo-tolerant multi-word search across thousands of songs, artists, albums, and genres.
- **Real Album Art & Artist Portraits:** Automatically resolves album covers and artist portraits from public music metadata APIs and caches them locally.
- **Easy Custom Playlists & Up Next Queue:** Create, edit, reorder, shuffle, and play custom playlists anytime (even while the piano is playing), clone built-in piano playlists into editable copies, or push custom playlists back onto the piano hardware.
- **Live Acoustic Piano Controls:** Play/pause/stop/next/prev, interactive progress scrubber, Acoustic vs. Quiet Mode, Main Volume & full Balance Mixer (Voice, TG, Audio, Headphones, Mic), Tempo (50%-150%), Transpose (-12 to +12 semitones), Part Cancel (Left/Right/Pedal/Accompaniment), and Standby/Wake.
- **Upload MIDI Files, Folders & ZIPs Over Wi-Fi:** Drag and drop `.MID`, `.MIDI`, `.ZIP`, or entire folders straight onto your piano's `FromToPC` network share (built-in pure-Python SMB1 uploader).
- **Import Audio & Video Recordings:** Choose files or folders in **Add Music → Upload Files**. The local transcription engine turns the piano in MP3, M4A, WAV, FLAC, AAC, AIFF, ALAC, Ogg, Opus, WMA, MP4, M4V, MOV, and WebM recordings into Mark IV MIDI. Follow progress in **Processing**.
- **Control From Every Phone, iPad & Mac in the House:** Point any iPhone or iPad camera on the same Wi-Fi at the QR code in **Piano Studio**, then tap **Share -> Add to Home Screen**.

### Local YouTube-to-Piano Queue

![Disklavier Studio YouTube Processing Queue](docs/screenshot-youtube-queue.png)

## Managing your library

- After changing music in Finder or on the Yamaha remote, stop playback and choose **Piano Studio → Re-Sync Piano Library**. It asks the piano to scan From/To PC and refreshes the library shown in Studio. Cross-library moves or filename changes can require re-adding a track to Studio playlists.
- **Piano Studio → Export Library CSV** saves a spreadsheet you can open in Numbers. Rows are grouped by piano source, album, and artist.
- Use **Create Playlist from Results** in Search to save the displayed songs as a Studio playlist. Use the shuffle button inside an album or playlist, or choose a source in Albums and shuffle that source.
- In **Add Music**, select **Save converted MIDI on this Mac only** to skip the initial piano upload. In **Processing**, choose **Download MIDI** or **Send to Piano**. On the host Mac, choose **Disklavier Studio → Open Mac MIDI Vault in Finder** to see stored MIDI files.
- The Mac's display and screen saver can run during conversion. Studio keeps the Mac from idling to sleep while a conversion is active. Leave the lid open and use **Command-Q** when you want to quit and optionally put the connected piano in standby.

## Piano Compatibility

| Model | Status |
| --- | --- |
| **Yamaha Disklavier Mark IV** (PRC / port 3191 + HTTPDB + `FromToPC` SMB) | Fully supported |
| **Yamaha Disklavier E3** (compatible network firmware) | Expected to work |
| **Yamaha Disklavier ENSPIRE** (MusicCast HTTP/JSON API) | Not yet supported (PRs welcome) |

## Install on macOS (Drag & Drop)

1. Download the latest **`Disklavier-Studio-*.dmg`** from the [Releases](../../releases/latest) page.
2. Open the `.dmg` and drag **Disklavier Studio.app** into your **Applications** folder.
3. Open **Disklavier Studio** from Applications.
   - Because this is a community open-source build (ad-hoc signed), macOS may warn the first time: right-click **Disklavier Studio** -> **Open** (or allow it in **System Settings -> Privacy & Security**).
4. When macOS asks **"Disklavier Studio would like to find and connect to devices on your local network"**, click **Allow**.
5. On first launch, Disklavier Studio sets up its local Python runtime (~15 seconds), automatically discovers your Disklavier on Wi-Fi, and syncs your full song library!

### Optional: Enable Local Piano Transcription
Inside **Disklavier Studio**, click **Processing** in the left sidebar and click **Install Transcription Engine**. This one-time setup enables audio and video imports and YouTube transcription. It installs Python 3.11, `yt-dlp`, `ffmpeg`, PyTorch, Demucs, Transkun, and the Kong piano checkpoint. No Homebrew, `sudo`, or API keys required.

## Run From Source (Developers)

```bash
git clone https://github.com/jheitzeb/disklavier-studio.git
cd disklavier-studio

# Backend (Python 3.9+)
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# Frontend (Node 20+)
cd frontend && npm install && npm run build && cd ..

# Run local server (http://localhost:8088)
.venv/bin/python -m backend.serve
```

To build the self-contained universal macOS `.app` and `.dmg`:

```bash
./macos/build_app.sh
```

## Architecture

- **Native macOS Wrapper (`macos/DisklavierStudioApp.swift`):** Universal (`arm64` + `x86_64`) Cocoa + `WKWebView` + menu bar app that manages the local FastAPI backend silently (no Terminal window) and stores user data in `~/Library/Application Support/Disklavier Studio/`.
- **Backend (`backend/`):** FastAPI + WebSocket real-time hub, async TCP/XML Disklavier Mark IV client (`protocol.py`), HTTPDB library sync (`httpdb.py`), SQLite cache (`db.py`), pure-Python SMB1 uploader (`smb_upload.py`), and sequential FIFO YouTube transcription queue (`youtube_ingest.py`).
- **Frontend (`frontend/`):** React 19 + TypeScript + Tailwind CSS v4 + Lucide icons.

## Open-Source Credits

Disklavier Studio builds on these open-source projects:

- [Demucs](https://github.com/facebookresearch/demucs) (Meta Research) for piano stem separation
- [Transkun](https://github.com/Yujia-Yan/Transkun) for neural piano transcription
- [High-Resolution Piano Transcription (Kong et al.)](https://github.com/bytedance/piano_transcription) (Zenodo record 4034264) for onset/offset and sustain pedal refinement
- [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org/), [mido](https://github.com/mido/mido), [pysmb](https://github.com/miketeo/pysmb), [FastAPI](https://fastapi.tiangolo.com/), [React](https://react.dev/), and [Lucide](https://lucide.dev/)

## Disclaimer & Note From the Author

**Non-affiliation:** Disklavier Studio is an independent open-source project. It is not affiliated with, sponsored by, or endorsed by Yamaha Corporation. "Yamaha" and "Disklavier" are trademarks of Yamaha Corporation and are referenced solely to describe hardware compatibility.

**Copyright notice:** Please do not use the YouTube transcription feature for copyrighted music you do not have the rights to use. That's not nice. For example, *Over the Rainbow* played live in Tokyo by Keith Jarrett in 1984 is the most exquisite, incredible, beautiful rendition of that song I have ever heard. There should be a way that the appropriate people get paid for that if you are going to have something that beautiful played in your own home on your own piano. Only use this feature with your own recordings, public domain works, or audio you have permission to transcribe.

**About this project:** I'm not really the creator of this, I'm just the vibe coder. I didn't look at any of the code and spent a grand total of about 15 minutes putting this together. If you're struggling with anything here or want it to work differently for your setup, you might want to just ask superintelligence to create one on your own. It's not hard, folks. Software is solved. I'm not even sure what model I used to create this (I think it was Astra and Neon mostly).

## License

MIT License. Do whatever you want with this code. See [LICENSE](LICENSE).

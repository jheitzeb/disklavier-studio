# Installing Disklavier Studio on macOS

## Option 1: Mac App Installer (Recommended)

1. Download `Disklavier-Studio-v1.0.0.dmg` from GitHub Releases.
2. Open the DMG and drag **Disklavier Studio.app** into **Applications**.
3. Open **Disklavier Studio** from Applications (first launch may require Right-Click -> Open).
4. Click **Allow** when macOS asks for **Local Network** permission.
5. Wait ~15 seconds on first run while the app initializes its local runtime, discovers your Disklavier on Wi-Fi, and syncs your piano's song library.

## Option 2: Run From Terminal

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m backend.serve
```

Then open `http://localhost:8088` in Safari or Chrome.

## Sharing on Home Wi-Fi (iPhone / iPad / Other Macs)

- **iPhone / iPad:** Open **Piano Studio** inside the app, scan the QR code with your camera, then tap **Share -> Add to Home Screen**.
- **Other Macs on the same Wi-Fi:** Open the Wi-Fi URL shown in **Piano Studio** in Safari, then click **File -> Add to Dock...**.

## Troubleshooting

- **Piano shows "Disconnected" or "Local Network permission blocked":** Open **System Settings -> Privacy & Security -> Local Network** (or click the piano icon in your Mac's top menu bar -> **Local Network Settings...**) and turn **Disklavier Studio** ON.
- **Piano not found automatically:** Make sure your Mac and Disklavier are on the same Wi-Fi network, then go to **Piano Studio** -> click **Auto-Find** (or type the piano's IP address manually).

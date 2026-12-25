#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_BUNDLE="$ROOT_DIR/Disklavier Studio.app"
BUILD_TMP="$SCRIPT_DIR/build_tmp"
VERSION="${VERSION:-1.0.10}"
DMG_PATH="$ROOT_DIR/Disklavier-Studio-v${VERSION}.dmg"

rm -rf "$APP_BUNDLE" "$BUILD_TMP"
mkdir -p "$BUILD_TMP" "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources/app/frontend"

echo "Compiling universal Disklavier Studio binary (arm64 + x86_64)..."
swiftc -O -target arm64-apple-macos13.0 \
  -framework Cocoa -framework WebKit -framework Network \
  "$SCRIPT_DIR/DisklavierStudioApp.swift" -o "$BUILD_TMP/DisklavierStudio-arm64"

swiftc -O -target x86_64-apple-macos13.0 \
  -framework Cocoa -framework WebKit -framework Network \
  "$SCRIPT_DIR/DisklavierStudioApp.swift" -o "$BUILD_TMP/DisklavierStudio-x86_64"

lipo -create -output "$APP_BUNDLE/Contents/MacOS/Disklavier Studio" \
  "$BUILD_TMP/DisklavierStudio-arm64" "$BUILD_TMP/DisklavierStudio-x86_64"
chmod +x "$APP_BUNDLE/Contents/MacOS/Disklavier Studio"

echo "Embedding self-contained backend, frontend/dist, and YouTube toolkit inside .app..."
BUILD_COMMIT="$(git -C "$ROOT_DIR" rev-parse --short HEAD 2>/dev/null || echo 'release')"
BUILD_TIME="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
rsync -a --exclude '__pycache__' --exclude '*.pyc' --exclude '.DS_Store' \
  "$ROOT_DIR/backend" "$APP_BUNDLE/Contents/Resources/app/"
cat > "$APP_BUNDLE/Contents/Resources/app/backend/_build_info.py" <<EOF
BUILD_VERSION = "v${VERSION}"
BUILD_COMMIT = "${BUILD_COMMIT}"
BUILD_TIME = "${BUILD_TIME}"
EOF
rsync -a --exclude '.DS_Store' \
  "$ROOT_DIR/frontend/dist" "$APP_BUNDLE/Contents/Resources/app/frontend/"
rsync -a --exclude '__pycache__' --exclude '*.pyc' --exclude '.DS_Store' \
  "$ROOT_DIR/tools" "$APP_BUNDLE/Contents/Resources/app/"
cp "$ROOT_DIR/requirements.txt" "$APP_BUNDLE/Contents/Resources/app/requirements.txt"

echo "Generating AppIcon.icns..."
ICONSET="$BUILD_TMP/AppIcon.iconset"
mkdir -p "$ICONSET"
swift - "$ICONSET" <<'SWIFT'
import Cocoa
let outDir = CommandLine.arguments[1]
let sizes: [(Int, String)] = [
    (16, "icon_16x16.png"), (32, "icon_16x16@2x.png"),
    (32, "icon_32x32.png"), (64, "icon_32x32@2x.png"),
    (128, "icon_128x128.png"), (256, "icon_128x128@2x.png"),
    (256, "icon_256x256.png"), (512, "icon_256x256@2x.png"),
    (512, "icon_512x512.png"), (1024, "icon_512x512@2x.png"),
]
for (px, name) in sizes {
    let s = CGFloat(px)
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let rect = NSRect(x: 0, y: 0, width: s, height: s)

    let pad = s * 0.06
    let bgRect = rect.insetBy(dx: pad, dy: pad)
    let bgPath = NSBezierPath(roundedRect: bgRect, xRadius: s * 0.22, yRadius: s * 0.22)
    let grad = NSGradient(starting: NSColor(red: 0.10, green: 0.13, blue: 0.18, alpha: 1.0),
                          ending: NSColor(red: 0.04, green: 0.06, blue: 0.09, alpha: 1.0))!
    grad.draw(in: bgPath, angle: -90)
    NSColor(red: 0.06, green: 0.72, blue: 0.51, alpha: 0.35).setStroke()
    bgPath.lineWidth = max(1, s * 0.015)
    bgPath.stroke()

    let kbX = s * 0.17
    let kbY = s * 0.24
    let kbW = s * 0.66
    let kbH = s * 0.50
    let gap = s * 0.018
    let keyW = (kbW - gap * 4) / 5.0
    for i in 0..<5 {
        let kx = kbX + CGFloat(i) * (keyW + gap)
        let kRect = NSRect(x: kx, y: kbY, width: keyW, height: kbH)
        let kp = NSBezierPath(roundedRect: kRect, xRadius: s * 0.025, yRadius: s * 0.025)
        NSColor(white: 0.96, alpha: 1.0).setFill()
        kp.fill()
    }

    let bkW = keyW * 0.64
    let bkH = kbH * 0.60
    let bkY = kbY + kbH - bkH + s * 0.01
    for i in [0, 1, 3] {
        let bx = kbX + CGFloat(i + 1) * keyW + CGFloat(i) * gap - bkW * 0.5 + gap * 0.5
        let bRect = NSRect(x: bx, y: bkY, width: bkW, height: bkH)
        let bp = NSBezierPath(roundedRect: bRect, xRadius: s * 0.018, yRadius: s * 0.018)
        NSColor(red: 0.07, green: 0.08, blue: 0.11, alpha: 1.0).setFill()
        bp.fill()
    }

    let badgeD = s * 0.28
    let badgeRect = NSRect(x: s * 0.64, y: s * 0.14, width: badgeD, height: badgeD)
    let badgePath = NSBezierPath(ovalIn: badgeRect)
    NSColor(red: 0.06, green: 0.72, blue: 0.51, alpha: 1.0).setFill()
    badgePath.fill()

    let tri = NSBezierPath()
    let cx = badgeRect.midX + badgeD * 0.04
    let cy = badgeRect.midY
    let tr = badgeD * 0.25
    tri.move(to: NSPoint(x: cx - tr * 0.65, y: cy - tr))
    tri.line(to: NSPoint(x: cx - tr * 0.65, y: cy + tr))
    tri.line(to: NSPoint(x: cx + tr * 1.05, y: cy))
    tri.close()
    NSColor(red: 0.02, green: 0.16, blue: 0.09, alpha: 1.0).setFill()
    tri.fill()

    NSGraphicsContext.restoreGraphicsState()
    let data = rep.representation(using: .png, properties: [:])!
    try! data.write(to: URL(fileURLWithPath: "\(outDir)/\(name)"))
}
SWIFT
iconutil -c icns "$ICONSET" -o "$APP_BUNDLE/Contents/Resources/AppIcon.icns"

cat > "$APP_BUNDLE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key>
  <string>Disklavier Studio</string>
  <key>CFBundleIdentifier</key>
  <string>org.disklavier.studio</string>
  <key>CFBundleName</key>
  <string>Disklavier Studio</string>
  <key>CFBundleDisplayName</key>
  <string>Disklavier Studio</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${VERSION}</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSLocalNetworkUsageDescription</key>
  <string>Disklavier Studio needs Local Network access to discover and control your Yamaha Disklavier piano on Wi-Fi.</string>
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSAllowsArbitraryLoads</key>
    <true/>
    <key>NSAllowsLocalNetworking</key>
    <true/>
  </dict>
</dict>
</plist>
PLIST

codesign --force --deep --sign - "$APP_BUNDLE"

echo "Creating drag-to-Applications DMG ($DMG_PATH)..."
DMG_STAGE="$BUILD_TMP/dmg_stage"
mkdir -p "$DMG_STAGE"
cp -R "$APP_BUNDLE" "$DMG_STAGE/"
ln -s /Applications "$DMG_STAGE/Applications"
rm -f "$DMG_PATH"
hdiutil create -volname "Disklavier Studio" -srcfolder "$DMG_STAGE" -ov -format UDZO "$DMG_PATH" >/dev/null

rm -rf "$BUILD_TMP"
echo "Built self-contained app and DMG:"
du -sh "$APP_BUNDLE"
ls -lh "$DMG_PATH"

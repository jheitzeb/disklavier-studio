import Cocoa
import Network
import WebKit

class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    var window: NSWindow!
    var webView: WKWebView!
    var statusItem: NSStatusItem?
    var serverProcess: Process?
    var caffeinateProcess: Process?
    var keepAwakeStatusMenuItem: NSMenuItem?
    var keepAwakeAppMenuItem: NSMenuItem?
    let keepAwakeDefaultsKey = "KeepMacAwakeOnPower"
    var appDir: URL?
    var dataDir: URL!
    var venvDir: URL!
    var logsDir: URL!
    let port = 8088
    private var quitPending = false
    var localNetProbe: NWConnection?

    func applicationDidFinishLaunching(_ notification: Notification) {
        UserDefaults.standard.register(defaults: [keepAwakeDefaultsKey: true])
        resolvePaths()
        setupMainMenu()
        setupStatusBar()
        setupWindow()
        updateKeepAwakeState()
        triggerLocalNetworkPermissionProbe()
        startServerIfNeededAndLoad()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showMainWindow()
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        // Keep running in menu bar so iPhone/iPad can keep controlling the piano
        return false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard !quitPending else { return .terminateLater }
        quitPending = true

        let url = URL(string: "http://127.0.0.1:\(port)/api/status")!
        let request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 2)
        URLSession.shared.dataTask(with: request) { [weak self] data, _, _ in
            let status = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
            let piano = status?["state"] as? [String: Any]
            let canStandby = piano?["authenticated"] as? Bool == true && piano?["power"] as? String == "on"
            let processing = (status?["processing_count"] as? Int ?? 0) > 0

            DispatchQueue.main.async {
                guard let self else {
                    sender.reply(toApplicationShouldTerminate: true)
                    return
                }
                if !canStandby && !processing {
                    self.finishQuit(sender, quit: true)
                    return
                }
                let alert = NSAlert()
                alert.messageText = canStandby ? "Put the piano in standby before quitting?" : "Processing is still running"
                alert.informativeText = processing ? "Quitting will interrupt processing on this Mac." : ""
                alert.addButton(withTitle: "Cancel")
                if canStandby { alert.addButton(withTitle: "Standby and Quit") }
                alert.addButton(withTitle: "Quit")
                NSApp.activate(ignoringOtherApps: true)
                let choice = alert.runModal()
                if choice == .alertFirstButtonReturn {
                    self.finishQuit(sender, quit: false)
                } else if canStandby && choice == .alertSecondButtonReturn {
                    self.sendStandbyBeforeQuit(sender)
                } else {
                    self.finishQuit(sender, quit: true)
                }
            }
        }.resume()
        return .terminateLater
    }

    private func finishQuit(_ sender: NSApplication, quit: Bool) {
        quitPending = false
        sender.reply(toApplicationShouldTerminate: quit)
    }

    private func sendStandbyBeforeQuit(_ sender: NSApplication) {
        let url = URL(string: "http://127.0.0.1:\(port)/api/control/power")!
        var request = URLRequest(url: url, timeoutInterval: 5)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = Data(#"{"mode":"standby"}"#.utf8)
        URLSession.shared.dataTask(with: request) { [weak self] data, _, _ in
            let response = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
            let sent = response?["ok"] as? Bool == true
            DispatchQueue.main.async {
                guard let self else {
                    sender.reply(toApplicationShouldTerminate: sent)
                    return
                }
                if !sent {
                    let alert = NSAlert()
                    alert.messageText = "The standby command could not be sent"
                    alert.informativeText = "Check the piano connection or quit with the piano on."
                    alert.addButton(withTitle: "Cancel")
                    alert.addButton(withTitle: "Quit")
                    self.finishQuit(sender, quit: alert.runModal() == .alertSecondButtonReturn)
                } else {
                    self.finishQuit(sender, quit: true)
                }
            }
        }.resume()
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopCaffeinate()
        stopServerProcess()
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        // Hide window instead of quitting, like Spotify on macOS
        window.orderOut(nil)
        return false
    }

    private func resolvePaths() {
        let fm = FileManager.default
        let home = fm.homeDirectoryForCurrentUser
        let appSupport = home.appendingPathComponent("Library/Application Support/Disklavier Studio")

        // 1. Explicit developer/custom install pointer (~/.disklavier-studio-dir) takes priority if present
        let dotFile = home.appendingPathComponent(".disklavier-studio-dir")
        if let raw = try? String(contentsOf: dotFile, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines),
           !raw.isEmpty {
            let external = URL(fileURLWithPath: raw)
            if fm.fileExists(atPath: external.appendingPathComponent("backend/serve.py").path) {
                appDir = external
                dataDir = external.appendingPathComponent("data")
                venvDir = external.appendingPathComponent(".venv")
                logsDir = external.appendingPathComponent("logs")
                return
            }
        }

        // 2. Self-contained bundled app inside Disklavier Studio.app/Contents/Resources/app (standard release mode!)
        if let resURL = Bundle.main.resourceURL {
            let embedded = resURL.appendingPathComponent("app")
            if fm.fileExists(atPath: embedded.appendingPathComponent("backend/serve.py").path) {
                appDir = embedded
                dataDir = appSupport.appendingPathComponent("data")
                venvDir = appSupport.appendingPathComponent("venv")
                logsDir = appSupport.appendingPathComponent("logs")
                return
            }
        }

        // 3. Fallback to common local checkout folders
        let candidates = [
            URL(fileURLWithPath: "/Applications/disklavier-app"),
            home.appendingPathComponent("disklavier-app"),
            home.appendingPathComponent("Downloads/disklavier-app"),
            home.appendingPathComponent("Documents/disklavier-app"),
            home.appendingPathComponent("Desktop/disklavier-app"),
            home.appendingPathComponent("Development/disklavier-app"),
        ]
        for c in candidates {
            if fm.fileExists(atPath: c.appendingPathComponent("backend/serve.py").path) {
                appDir = c
                dataDir = c.appendingPathComponent("data")
                venvDir = c.appendingPathComponent(".venv")
                logsDir = c.appendingPathComponent("logs")
                return
            }
        }

        dataDir = appSupport.appendingPathComponent("data")
        venvDir = appSupport.appendingPathComponent("venv")
        logsDir = appSupport.appendingPathComponent("logs")
    }

    private func triggerLocalNetworkPermissionProbe() {
        let params = NWParameters.udp
        let conn = NWConnection(host: NWEndpoint.Host("239.255.255.250"), port: NWEndpoint.Port(rawValue: 1900)!, using: params)
        conn.stateUpdateHandler = { [weak self] state in
            switch state {
            case .ready:
                let msg = "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 1\r\nST: ssdp:all\r\n\r\n"
                conn.send(content: msg.data(using: .utf8), completion: .contentProcessed { _ in
                    conn.cancel()
                    self?.localNetProbe = nil
                })
            case .failed, .cancelled:
                self?.localNetProbe = nil
            default:
                break
            }
        }
        self.localNetProbe = conn
        conn.start(queue: DispatchQueue.global(qos: .utility))
    }

    private func setupMainMenu() {
        let mainMenu = NSMenu()

        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Open in Safari", action: #selector(openInBrowser), keyEquivalent: "b")
        appMenu.addItem(withTitle: "Open Mac MIDI Vault in Finder", action: #selector(openMIDIVault), keyEquivalent: "")
        appMenu.addItem(withTitle: "Reload", action: #selector(reloadWebView), keyEquivalent: "r")
        let awakeAppItem = NSMenuItem(title: "Keep Mac Awake on Power (Phones/iPads)", action: #selector(toggleKeepAwake), keyEquivalent: "")
        appMenu.addItem(awakeAppItem)
        keepAwakeAppMenuItem = awakeAppItem
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "Hide Disklavier Studio", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "Quit Disklavier Studio", action: #selector(quitApp), keyEquivalent: "q")
        appMenuItem.submenu = appMenu

        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editMenuItem.submenu = editMenu

        let windowMenuItem = NSMenuItem()
        mainMenu.addItem(windowMenuItem)
        let windowMenu = NSMenu(title: "Window")
        windowMenu.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "Close Window", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windowMenuItem.submenu = windowMenu

        NSApp.mainMenu = mainMenu
    }

    private func setupStatusBar() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let button = item.button {
            if let sym = NSImage(systemSymbolName: "pianokeys", accessibilityDescription: "Disklavier Studio") {
                sym.isTemplate = true
                button.image = sym
            } else {
                button.title = "DS"
            }
        }
        let menu = NSMenu()
        menu.addItem(withTitle: "Show Disklavier Studio", action: #selector(showMainWindow), keyEquivalent: "")
        menu.addItem(withTitle: "Open Mac MIDI Vault in Finder", action: #selector(openMIDIVault), keyEquivalent: "")
        menu.addItem(withTitle: "Open in Safari", action: #selector(openInBrowser), keyEquivalent: "")
        menu.addItem(withTitle: "Restart Piano Server", action: #selector(restartServer), keyEquivalent: "")
        let awakeStatusItem = NSMenuItem(title: "Keep Mac Awake on Power (Phones/iPads)", action: #selector(toggleKeepAwake), keyEquivalent: "")
        menu.addItem(awakeStatusItem)
        keepAwakeStatusMenuItem = awakeStatusItem
        menu.addItem(withTitle: "Local Network Settings...", action: #selector(openLocalNetworkSettings), keyEquivalent: "")
        menu.addItem(NSMenuItem.separator())
        menu.addItem(withTitle: "Quit Disklavier Studio", action: #selector(quitApp), keyEquivalent: "")
        item.menu = menu
        statusItem = item
    }

    private func setupWindow() {
        let rect = NSRect(x: 0, y: 0, width: 1180, height: 800)
        window = NSWindow(
            contentRect: rect,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Disklavier Studio"
        window.backgroundColor = NSColor(red: 0.07, green: 0.07, blue: 0.07, alpha: 1.0)
        window.appearance = NSAppearance(named: .darkAqua)
        window.titlebarAppearsTransparent = true
        window.minSize = NSSize(width: 420, height: 580)
        window.setFrameAutosaveName("DisklavierStudioMainWindow")
        if !window.setFrameUsingName("DisklavierStudioMainWindow") {
            window.center()
        }
        window.delegate = self

        let config = WKWebViewConfiguration()
        config.preferences.setValue(true, forKey: "allowFileAccessFromFileURLs")
        webView = WKWebView(frame: window.contentView!.bounds, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.setValue(false, forKey: "drawsBackground")
        window.contentView?.addSubview(webView)

        showLoadingHTML("Starting Disklavier Studio...")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func showLoadingHTML(_ message: String, detail: String = "") {
        let html = """
        <!doctype html>
        <html>
        <head><meta charset="utf-8"><style>
          body { margin:0; background:#121212; color:#f4f4f5; font-family:-apple-system,BlinkMacSystemFont,sans-serif;
                 display:flex; flex-direction:column; align-items:center; justify-content:center; height:100vh; text-align:center; padding:24px; box-sizing:border-box; }
          .spinner { width:36px; height:36px; border:3px solid rgba(255,255,255,0.12); border-top-color:#10b981; border-radius:50%; animation:spin .8s linear infinite; margin-bottom:18px; }
          @keyframes spin { to { transform:rotate(360deg); } }
          h2 { margin:0 0 8px; font-size:18px; font-weight:700; }
          p { margin:0; font-size:13px; color:#a1a1aa; max-width:440px; line-height:1.5; }
        </style></head>
        <body>
          <div class="spinner"></div>
          <h2>\(message)</h2>
          <p>\(detail)</p>
        </body></html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    private func checkServerAlive(completion: @escaping (Bool) -> Void) {
        guard let url = URL(string: "http://127.0.0.1:\(port)/api/status") else {
            completion(false)
            return
        }
        var req = URLRequest(url: url, timeoutInterval: 1.0)
        req.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            if let http = resp as? HTTPURLResponse, http.statusCode == 200 {
                completion(true)
            } else {
                completion(false)
            }
        }.resume()
    }

    private func startServerIfNeededAndLoad() {
        checkServerAlive { [weak self] alive in
            guard let self = self else { return }
            if alive {
                DispatchQueue.main.async {
                    self.loadAppURL()
                }
                return
            }
            self.launchBackendServer()
            self.waitForServerAndLoad(attemptsLeft: 60)
        }
    }

    private func hasCorePackages(pythonPath: String) -> Bool {
        let check = Process()
        check.executableURL = URL(fileURLWithPath: pythonPath)
        check.arguments = ["-c", "import fastapi, uvicorn, cryptography, smb, multipart"]
        check.standardOutput = Pipe()
        check.standardError = Pipe()
        guard (try? check.run()) != nil else { return false }
        check.waitUntilExit()
        return check.terminationStatus == 0
    }

    private func launchBackendServer() {
        guard let dir = appDir else {
            DispatchQueue.main.async {
                self.showLoadingHTML(
                    "Application files not found",
                    detail: "Please redownload Disklavier Studio from GitHub Releases and drag it into Applications."
                )
            }
            return
        }

        let fm = FileManager.default
        let home = fm.homeDirectoryForCurrentUser.path
        try? fm.createDirectory(at: dataDir, withIntermediateDirectories: true)
        try? fm.createDirectory(at: logsDir, withIntermediateDirectories: true)

        let venvPy = venvDir.appendingPathComponent("bin/python").path
        var pythonExec = ""
        if fm.isExecutableFile(atPath: venvPy) && hasCorePackages(pythonPath: venvPy) {
            pythonExec = venvPy
        } else {
            let candidates = [
                "\(home)/.asdf/shims/python3",
                "\(home)/.pyenv/shims/python3",
                "/opt/homebrew/bin/python3",
                "/usr/local/bin/python3",
                "/usr/bin/python3",
            ]
            for cand in candidates where fm.isExecutableFile(atPath: cand) {
                if hasCorePackages(pythonPath: cand) {
                    pythonExec = cand
                    break
                }
            }

            if pythonExec.isEmpty {
                DispatchQueue.main.async {
                    self.showLoadingHTML(
                        "First-time setup...",
                        detail: "Installing Disklavier Studio runtime (~15 seconds). This only happens once."
                    )
                }
                let reqPath = dir.appendingPathComponent("requirements.txt").path
                let venvPath = venvDir.path
                let bootstrapScript = """
                export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
                if ! command -v uv >/dev/null 2>&1; then
                  curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1 || true
                  export PATH="$HOME/.local/bin:$PATH"
                fi
                if command -v uv >/dev/null 2>&1; then
                  uv venv --python 3.11 "\(venvPath)" && uv pip install --python "\(venvPath)/bin/python" -r "\(reqPath)"
                else
                  PY=$(command -v python3 || echo /usr/bin/python3)
                  "$PY" -m venv "\(venvPath)" && "\(venvPath)/bin/python" -m pip install --upgrade pip --quiet && "\(venvPath)/bin/python" -m pip install -r "\(reqPath)" --quiet
                fi
                """
                let setup = Process()
                setup.executableURL = URL(fileURLWithPath: "/bin/bash")
                setup.arguments = ["-lc", bootstrapScript]
                let errLog = logsDir.appendingPathComponent("setup.log").path
                fm.createFile(atPath: errLog, contents: nil)
                if let h = FileHandle(forWritingAtPath: errLog) {
                    setup.standardOutput = h
                    setup.standardError = h
                }
                try? setup.run()
                setup.waitUntilExit()
                pythonExec = venvPy
            }
        }

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: pythonExec)
        proc.arguments = ["-m", "backend.serve"]
        proc.currentDirectoryURL = dir

        var env = ProcessInfo.processInfo.environment
        env["PORT"] = "\(port)"
        env["PYTHONUNBUFFERED"] = "1"
        env["DISKLAVIER_DATA_DIR"] = dataDir.path
        let extraPath = "\(home)/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["PATH"] = (env["PATH"].map { $0 + ":" } ?? "") + extraPath
        proc.environment = env

        let outPath = logsDir.appendingPathComponent("server.log").path
        let errPath = logsDir.appendingPathComponent("server.err.log").path
        fm.createFile(atPath: outPath, contents: nil)
        fm.createFile(atPath: errPath, contents: nil)
        if let outHandle = FileHandle(forWritingAtPath: outPath) {
            outHandle.seekToEndOfFile()
            proc.standardOutput = outHandle
        }
        if let errHandle = FileHandle(forWritingAtPath: errPath) {
            errHandle.seekToEndOfFile()
            proc.standardError = errHandle
        }

        do {
            try proc.run()
            self.serverProcess = proc
        } catch {
            DispatchQueue.main.async {
                self.showLoadingHTML("Failed to start piano server", detail: error.localizedDescription)
            }
        }
    }

    private func waitForServerAndLoad(attemptsLeft: Int) {
        checkServerAlive { [weak self] alive in
            guard let self = self else { return }
            if alive {
                DispatchQueue.main.async {
                    self.loadAppURL()
                }
            } else if attemptsLeft > 0 {
                DispatchQueue.global().asyncAfter(deadline: .now() + 0.35) {
                    self.waitForServerAndLoad(attemptsLeft: attemptsLeft - 1)
                }
            } else {
                DispatchQueue.main.async {
                    self.showLoadingHTML(
                        "Disklavier Studio took too long to start",
                        detail: "Check logs in ~/Library/Application Support/Disklavier Studio/logs or click the piano icon in the menu bar -> Restart Piano Server."
                    )
                }
            }
        }
    }

    private func loadAppURL() {
        if let url = URL(string: "http://localhost:\(port)") {
            webView.load(URLRequest(url: url))
        }
    }

    private func stopServerProcess() {
        if let p = serverProcess, p.isRunning {
            p.terminate()
        }
        serverProcess = nil
    }

    private var isKeepAwakeEnabled: Bool {
        UserDefaults.standard.bool(forKey: keepAwakeDefaultsKey)
    }

    private func startCaffeinate() {
        if let existing = caffeinateProcess, existing.isRunning {
            return
        }
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/usr/bin/caffeinate")
        // -s prevents system sleep only while on AC power (display can still sleep; battery sleeps normally)
        // -w ties caffeinate lifetime directly to this app's PID
        proc.arguments = ["-s", "-w", "\(ProcessInfo.processInfo.processIdentifier)"]
        proc.standardOutput = Pipe()
        proc.standardError = Pipe()
        do {
            try proc.run()
            caffeinateProcess = proc
        } catch {
            caffeinateProcess = nil
        }
    }

    private func stopCaffeinate() {
        if let p = caffeinateProcess, p.isRunning {
            p.terminate()
        }
        caffeinateProcess = nil
    }

    private func updateKeepAwakeState() {
        let enabled = isKeepAwakeEnabled
        let state: NSControl.StateValue = enabled ? .on : .off
        keepAwakeStatusMenuItem?.state = state
        keepAwakeAppMenuItem?.state = state
        if enabled {
            startCaffeinate()
        } else {
            stopCaffeinate()
        }
    }

    @objc func toggleKeepAwake() {
        UserDefaults.standard.set(!isKeepAwakeEnabled, forKey: keepAwakeDefaultsKey)
        updateKeepAwakeState()
    }

    func webView(
        _ webView: WKWebView,
        runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (Bool) -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "Disklavier Studio"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationResponse: WKNavigationResponse,
        decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void
    ) {
        let response = navigationResponse.response as? HTTPURLResponse
        let disposition = response?.value(forHTTPHeaderField: "Content-Disposition")?.lowercased()
        decisionHandler(disposition?.hasPrefix("attachment") == true ? .download : .allow)
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(
        _ download: WKDownload,
        decideDestinationUsing response: URLResponse,
        suggestedFilename: String,
        completionHandler: @escaping (URL?) -> Void
    ) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename
        panel.beginSheetModal(for: window) { result in
            completionHandler(result == .OK ? panel.url : nil)
        }
    }

    @objc func openMIDIVault() {
        let folder = dataDir.appendingPathComponent("midi_vault", isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            NSWorkspace.shared.open(folder)
        } catch {
            NSAlert(error: error).runModal()
        }
    }

    @objc func showMainWindow() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc func openInBrowser() {
        if let url = URL(string: "http://localhost:\(port)") {
            NSWorkspace.shared.open(url)
        }
    }

    @objc func reloadWebView() {
        loadAppURL()
    }

    @objc func restartServer() {
        stopServerProcess()
        let pkill = Process()
        pkill.executableURL = URL(fileURLWithPath: "/usr/bin/pkill")
        pkill.arguments = ["-f", "backend.serve"]
        try? pkill.run()
        pkill.waitUntilExit()

        showLoadingHTML("Restarting Disklavier Studio...")
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.8) { [weak self] in
            self?.launchBackendServer()
            self?.waitForServerAndLoad(attemptsLeft: 60)
        }
    }

    @objc func openLocalNetworkSettings() {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_LocalNetwork") {
            NSWorkspace.shared.open(url)
        }
    }

    @objc func quitApp() {
        NSApp.terminate(nil)
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = AppDelegate()
app.delegate = delegate
app.run()

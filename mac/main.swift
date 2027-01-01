// Okno Short Managera: uruchamia dołączony program, pokazuje jego stronę i siedzi na pasku menu.
//   Short Manager [--port 8770] [--support FOLDER] [--updates ADRES] [--after-update]
// Zamknięcie okna niczego nie przerywa. Program kończy dopiero „Zakończ” z menu albo sygnał TERM od aktualizacji.
import AppKit
import WebKit

let given = CommandLine.arguments.dropFirst().filter { $0 != "--after-update" && !$0.hasPrefix("-psn") }
let afterUpdate = CommandLine.arguments.contains("--after-update")

func option(_ name: String) -> String? {
    given.firstIndex(of: name).flatMap { $0 + 1 < given.endIndex ? given[$0 + 1] : nil }
}

let home = URL(string: "http://127.0.0.1:\(option("--port") ?? "8770")/")!
let support = option("--support").map { URL(fileURLWithPath: $0) }
    ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Short Manager 1")

/// Dołączony program: start, koniec i ponowny start, gdy sam się przewróci.
final class Engine {
    static let portTaken: Int32 = 3
    var stopped: ((String) -> Void)?  // nie da się go utrzymać przy życiu, w środku powód
    private var process: Process?, closing = false, falls: [Date] = [], waits = 0
    private let log = support.appendingPathComponent("program.log")

    func start() {
        let resources = Bundle.main.resourceURL!, process = Process()
        process.executableURL = resources.appendingPathComponent("python/bin/python3.12")
        process.arguments = ["-I", "-B", "-u", "-X", "utf8", "-m", "shortmanager", "--with-app", "--no-browser"] + given
        process.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser
        process.standardInput = FileHandle.nullDevice
        let output = openLog()
        process.standardOutput = output
        process.standardError = output
        process.terminationHandler = { [weak self] ended in DispatchQueue.main.async { self?.ended(ended) } }
        do {
            try process.run()
            self.process = process
        } catch {
            stopped?(error.localizedDescription)
        }
    }

    func restart() {
        falls = []
        waits = 0
        start()
    }

    /// Prosi o koniec, a po 20 sekundach nalega.
    func stop(then done: @escaping () -> Void) {
        closing = true
        guard let process, process.isRunning else { return done() }
        process.terminationHandler = { _ in DispatchQueue.main.async(execute: done) }
        process.terminate()
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { kill(process.processIdentifier, SIGKILL) }
    }

    private func ended(_ process: Process) {
        if closing { return }
        if process.terminationStatus == Engine.portTaken {  // poprzednie uruchomienie jeszcze się zamyka
            waits += 1
            if waits > 15 { return stopped!("Port \(home.port!) zajmuje inny program albo drugi Short Manager.") }
        } else {
            falls = falls.filter { $0.timeIntervalSinceNow > -60 } + [Date()]
            if falls.count >= 3 { return stopped!(lastWords()) }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [self] in if !closing { start() } }
    }

    private func openLog() -> FileHandle {
        let files = FileManager.default, old = support.appendingPathComponent("program-poprzedni.log")
        try? files.createDirectory(at: support, withIntermediateDirectories: true)
        if let size = try? files.attributesOfItem(atPath: log.path)[.size] as? Int, size > 1_000_000 {
            try? files.removeItem(at: old)
            try? files.moveItem(at: log, to: old)
        }
        if !files.fileExists(atPath: log.path) { files.createFile(atPath: log.path, contents: nil) }
        guard let handle = try? FileHandle(forWritingTo: log) else { return .nullDevice }
        handle.seekToEndOfFile()
        return handle
    }

    private func lastWords() -> String {
        let text = (try? String(contentsOf: log, encoding: .utf8)) ?? ""
        return text.split(separator: "\n").suffix(6).joined(separator: "\n")
    }
}

final class Delegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    let engine = Engine()
    var window: NSWindow!, page: WKWebView!, icon: NSStatusItem!
    let doing = NSMenuItem(title: "Uruchamia się", action: nil, keyEquivalent: "")
    var busy = false, loaded = false, activity: NSObjectProtocol?, terminated: DispatchSourceSignal?

    func applicationDidFinishLaunching(_ note: Notification) {
        activity = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "Kolejka pracuje także przy zamkniętym oknie")
        signal(SIGTERM, SIG_IGN)
        terminated = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        terminated!.setEventHandler { [self] in  // tak zamyka program podmien.sh, więc po aktualizacji okno ma wrócić tam, gdzie było
            UserDefaults.standard.set(NSApp.isActive && window.isVisible, forKey: "front")
            engine.stop { exit(0) }
        }
        terminated!.resume()
        makeMenu()
        makeIcon()
        makeWindow()
        message("Uruchamiam program")
        engine.stopped = { [self] why in
            let worked = loaded
            loaded = false
            message("Program się nie uruchomił", why)
            if worked || !afterUpdate { show() }  // nieudaną aktualizację zaraz cofnie podmien.sh
        }
        engine.start()
        look()
        if !afterUpdate { return show() }
        if UserDefaults.standard.bool(forKey: "front") {
            show()
            window.orderFrontRegardless()
        } else if UserDefaults.standard.bool(forKey: "window") {
            window.orderBack(nil)
        }
    }

    // MARK: okno

    func makeWindow() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1040, height: 780), styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Short Manager"
        window.minSize = NSSize(width: 400, height: 480)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.center()
        window.setFrameAutosaveName("okno")
        page = WKWebView(frame: .zero)
        page.navigationDelegate = self
        page.uiDelegate = self
        window.contentView = page
    }

    @objc func show() {
        UserDefaults.standard.set(true, forKey: "window")
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
    }

    func windowWillClose(_ note: Notification) { UserDefaults.standard.set(false, forKey: "window") }
    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { false }
    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows: Bool) -> Bool { show(); return true }

    /// Zdanie zamiast strony, gdy programu jeszcze albo już nie ma.
    func message(_ title: String, _ more: String = "") {
        func safe(_ text: String) -> String { text.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;") }
        page.loadHTMLString("""
        <meta name="color-scheme" content="light dark"><style>body{font:15px -apple-system;display:grid;place-content:center;height:90vh;text-align:center}
        pre{font:12px ui-monospace;text-align:left;white-space:pre-wrap;max-width:80vw;opacity:.7}a{color:LinkText}</style>
        <div><b>\(safe(title))</b>\(more.isEmpty ? "" : "<pre>\(safe(more))</pre><a href='sm:again'>Spróbuj ponownie</a>")</div>
        """, baseURL: nil)
    }

    // MARK: stan na pasku menu

    /// Co dwie sekundy pyta program, co robi. Pierwsza odpowiedź otwiera stronę.
    func look() {
        var question = URLRequest(url: home.appendingPathComponent("api/state"))
        question.timeoutInterval = 5
        URLSession.shared.dataTask(with: question) { data, _, _ in
            let state = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            DispatchQueue.main.async { [self] in
                if let state {
                    doing.title = state["doing"] as? String ?? ""
                    busy = state["busy"] as? Bool ?? false
                    if !loaded {
                        loaded = true
                        page.load(URLRequest(url: home))
                    }
                }
                icon.button?.image = NSImage(systemSymbolName: busy ? "film.stack.fill" : "film.stack", accessibilityDescription: "Short Manager")
                DispatchQueue.main.asyncAfter(deadline: .now() + (loaded ? 2 : 0.3)) { [self] in look() }
            }
        }.resume()
    }

    func makeIcon() {
        icon = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        icon.button?.image = NSImage(systemSymbolName: "film.stack", accessibilityDescription: "Short Manager")
        let menu = NSMenu()
        doing.isEnabled = false
        menu.addItem(doing)
        menu.addItem(.separator())
        menu.addItem(withTitle: "Otwórz Short Manager", action: #selector(show), keyEquivalent: "")
        menu.addItem(withTitle: "Zakończ", action: #selector(NSApplication.terminate), keyEquivalent: "")
        icon.menu = menu
    }

    /// To samo zdanie na ikonie w Docku, bo na Macu z pełnym paskiem menu ikona programu chowa się pod kamerą.
    func applicationDockMenu(_ app: NSApplication) -> NSMenu? {
        let menu = NSMenu()
        menu.addItem(withTitle: doing.title, action: nil, keyEquivalent: "")
        return menu
    }

    func makeMenu() {
        let bar = NSMenu()
        func add(_ title: String, _ items: [(String, Selector, String)]) {
            let menu = NSMenu(title: title), holder = NSMenuItem()
            for (name, action, key) in items { menu.addItem(withTitle: name, action: action, keyEquivalent: key) }
            holder.submenu = menu
            bar.addItem(holder)
        }
        add("Short Manager", [("O programie", #selector(NSApplication.orderFrontStandardAboutPanel(_:)), ""), ("Ukryj", #selector(NSApplication.hide), "h"),
                              ("Zakończ", #selector(NSApplication.terminate), "q")])
        add("Edycja", [("Cofnij", Selector(("undo:")), "z"), ("Przywróć", Selector(("redo:")), "Z"), ("Wytnij", #selector(NSText.cut), "x"), ("Kopiuj", #selector(NSText.copy(_:)), "c"),
                       ("Wklej", #selector(NSText.paste), "v"), ("Zaznacz wszystko", #selector(NSText.selectAll), "a")])
        add("Okno", [("Otwórz Short Manager", #selector(show), "0"), ("Odśwież", #selector(refresh), "r"), ("Zminimalizuj", #selector(NSWindow.performMiniaturize), "m"),
                     ("Zamknij", #selector(NSWindow.performClose), "w")])
        NSApp.mainMenu = bar
    }

    @objc func refresh() { if loaded { page.reload() } }

    // MARK: koniec

    func applicationShouldTerminate(_ app: NSApplication) -> NSApplication.TerminateReply {
        if busy {
            let question = NSAlert()
            question.messageText = "Zakończyć Short Managera?"
            question.informativeText = "Praca się zatrzyma i ruszy dalej, gdy znów go otworzysz. Żeby pracował w tle, wystarczy zamknąć okno."
            question.addButton(withTitle: "Zakończ")
            question.addButton(withTitle: "Anuluj")
            NSApp.activate(ignoringOtherApps: true)
            if question.runModal() != .alertFirstButtonReturn { return .terminateCancel }
        }
        engine.stop { NSApp.reply(toApplicationShouldTerminate: true) }
        return .terminateLater
    }

    // MARK: strona

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        if url.scheme == "sm" {
            message("Uruchamiam program")
            engine.restart()
            return decisionHandler(.cancel)
        }
        if ["http", "https"].contains(url.scheme), url.host != home.host || url.port != home.port {
            NSWorkspace.shared.open(url)
            return decisionHandler(.cancel)
        }
        decisionHandler(action.shouldPerformDownload ? .download : .allow)
    }

    /// Link, który chce nowego okna, otwiera się w zwykłej przeglądarce.
    func webView(_ view: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url, ["http", "https"].contains(url.scheme) { NSWorkspace.shared.open(url) }
        return nil
    }

    func webView(_ view: WKWebView, runOpenPanelWith wanted: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = wanted.allowsMultipleSelection
        panel.beginSheetModal(for: window) { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    func webViewWebContentProcessDidTerminate(_ view: WKWebView) { view.reload() }

    func webView(_ view: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename name: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = name
        panel.beginSheetModal(for: window) { answer in
            guard answer == .OK, let place = panel.url else { return completionHandler(nil) }
            try? FileManager.default.removeItem(at: place)  // zgodę na zastąpienie dało już okno zapisu
            completionHandler(place)
        }
    }
}

let app = NSApplication.shared
let delegate = Delegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()

// JARVIS.app: el icono que abre y cierra JARVIS sin pasar por la Terminal.
// No decide nada: llama a la orden «jarvis» de la carpeta y, si falla, enseña lo que haya contestado.
import AppKit

final class Launcher: NSObject, NSApplicationDelegate {
    private let orders = DispatchQueue(label: "jarvis") // de una en una: «Salir» espera a que termine de abrirse
    private var opening = false
    private var awake: NSObjectProtocol?

    /// La orden que está junto al icono o, si lo han llevado a otro sitio, la de la carpeta donde se creó.
    private lazy var command: URL? = {
        let made = Bundle.main.object(forInfoDictionaryKey: "JARVISFolder") as? String ?? ""
        return [Bundle.main.bundleURL.deletingLastPathComponent(), URL(fileURLWithPath: made)]
            .map { $0.appendingPathComponent("jarvis") }
            .first { file in
                var folder: ObjCBool = false
                return FileManager.default.fileExists(atPath: file.path, isDirectory: &folder) && !folder.boolValue
            }
    }()

    func applicationWillFinishLaunching(_: Notification) {
        let menu = NSMenu()
        menu.addItem(withTitle: "Abrir JARVIS", action: #selector(open), keyEquivalent: "n").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "Salir de JARVIS", action: #selector(NSApplication.terminate), keyEquivalent: "q")
        let bar = NSMenu()
        bar.addItem(withTitle: "JARVIS", action: nil, keyEquivalent: "").submenu = menu
        NSApp.mainMenu = bar
    }

    func applicationDidFinishLaunching(_: Notification) {
        // Una aplicación sin ventanas va a medio gas: así macOS no la frena.
        awake = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "JARVIS está en marcha")
        open()
    }

    /// Clic en el icono con JARVIS ya abierto: vuelve a enseñar la página.
    func applicationShouldHandleReopen(_: NSApplication, hasVisibleWindows _: Bool) -> Bool {
        open()
        return false
    }

    /// «Salir», cerrar la sesión o apagar el Mac: JARVIS se cierra ordenadamente antes de que desaparezca el icono.
    func applicationShouldTerminate(_ app: NSApplication) -> NSApplication.TerminateReply {
        run(["stop"]) { _, _ in app.reply(toApplicationShouldTerminate: true) }
        return .terminateLater
    }

    @objc private func open() {
        guard !opening else { return }
        opening = true
        run(["start"] + CommandLine.arguments.dropFirst()) { [self] code, said in
            opening = false
            guard code != 0 else { return }
            explain(said)
            NSApp.terminate(nil)
        }
    }

    private func run(_ arguments: [String], then: @escaping (Int32, String) -> Void) {
        let command = command
        orders.async {
            let process = Process(), output = Pipe()
            process.executableURL = command
            process.arguments = arguments
            process.standardInput = FileHandle.nullDevice
            process.standardOutput = output
            process.standardError = output
            var code: Int32 = 1, said = "No encuentro la carpeta de JARVIS. Deja este icono dentro de ella."
            if command != nil {
                do {
                    try process.run()
                    said = String(decoding: output.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                    process.waitUntilExit()
                    code = process.terminationStatus
                } catch { said = error.localizedDescription }
            }
            DispatchQueue.main.async { then(code, said) }
        }
    }

    private func explain(_ said: String) {
        var reason = said.replacingOccurrences(of: "\u{1B}\\[[0-9;]*m", with: "", options: .regularExpression)
        if reason.contains("Operation not permitted") {
            reason = "macOS no le deja leer su propia carpeta. Actívalo en Ajustes del Sistema → Privacidad y seguridad → Archivos y carpetas → JARVIS, y vuelve a abrirlo."
        }
        FileHandle.standardError.write(Data((reason + "\n").utf8))
        let alert = NSAlert()
        alert.messageText = "JARVIS no se ha podido abrir"
        alert.informativeText = reason.trimmingCharacters(in: .whitespacesAndNewlines)
        NSApp.activate(ignoringOtherApps: true)
        alert.runModal()
    }
}

let launcher = Launcher()
NSApplication.shared.delegate = launcher
NSApplication.shared.run()

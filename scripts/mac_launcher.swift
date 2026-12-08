import Cocoa

// A native parent gives macOS a stable application identity for microphone access.
let application = NSApplication.shared
application.setActivationPolicy(.regular)
let resources = Bundle.main.resourceURL!.appendingPathComponent("studio")
let process = Process()
process.executableURL = resources.appendingPathComponent("runtime/bin/python3")
process.arguments = ["-s", "-X", "utf8", resources.appendingPathComponent("Studio.pyw").path]
process.currentDirectoryURL = resources
var environment = ProcessInfo.processInfo.environment
environment.removeValue(forKey: "PYTHONHOME")
environment.removeValue(forKey: "PYTHONPATH")
environment["HF_HUB_OFFLINE"] = "1"
environment["TRANSFORMERS_OFFLINE"] = "1"
process.environment = environment
let logs = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/Transcriptor")
try FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
let log = logs.appendingPathComponent("application.log")
FileManager.default.createFile(atPath: log.path, contents: nil)
let output = try FileHandle(forWritingTo: log)
process.standardError = output
process.standardOutput = output
process.terminationHandler = { _ in DispatchQueue.main.async { application.terminate(nil) } }
do {
    try process.run()
    application.run()
} catch {
    let alert = NSAlert()
    alert.messageText = "Не удалось запустить Transcriptor"
    alert.informativeText = error.localizedDescription
    alert.runModal()
}

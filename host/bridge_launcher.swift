import Foundation

// Minimal macOS .app launcher for AI-Passport wireless bridge so launchd + TCC Accessibility
// attribute permissions cleanly to "AI Passport Bridge.app" rather than a system Python binary.

let exeURL = URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath()
// .../AI-Passport/host/AI Passport Bridge.app/Contents/MacOS/AI-Passport-Bridge -> .../AI-Passport
let rootURL = exeURL
    .deletingLastPathComponent() // MacOS
    .deletingLastPathComponent() // Contents
    .deletingLastPathComponent() // AI Passport Bridge.app
    .deletingLastPathComponent() // host
    .deletingLastPathComponent() // AI-Passport

let pythonPath = rootURL.appendingPathComponent(".venv/bin/python").path
let launchPyPath = rootURL.appendingPathComponent("host/launch.py").path

let proc = Process()
proc.executableURL = URL(fileURLWithPath: pythonPath)
proc.arguments = ["-u", launchPyPath] + Array(CommandLine.arguments.dropFirst())
proc.currentDirectoryURL = rootURL
proc.standardInput = FileHandle.standardInput
proc.standardOutput = FileHandle.standardOutput
proc.standardError = FileHandle.standardError

signal(SIGTERM, SIG_IGN)
signal(SIGINT, SIG_IGN)

let termSrc = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
termSrc.setEventHandler {
    if proc.isRunning { proc.terminate() }
}
termSrc.resume()

let intSrc = DispatchSource.makeSignalSource(signal: SIGINT, queue: .main)
intSrc.setEventHandler {
    if proc.isRunning { proc.interrupt() }
}
intSrc.resume()

do {
    try proc.run()
} catch {
    fputs("Failed to launch AI Passport bridge: \(error)\n", stderr)
    exit(1)
}

proc.waitUntilExit()
exit(proc.terminationStatus)

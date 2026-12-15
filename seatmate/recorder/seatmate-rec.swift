// seatmate-rec: record the macOS default input to 16 kHz mono 16-bit WAV segments
// named seg_YYYYMMDD_HHMMSS.wav. Uses AVAudioEngine, which delivers every buffer;
// ffmpeg's avfoundation input drops about 11% of the audio on Apple-silicon Macs.
//
// Usage: seatmate-rec <output folder> <seconds per segment>
// SIGINT or SIGTERM closes the current file and exits 0.
import AVFoundation
import Foundation

func log(_ message: String) {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
}

func fail(_ message: String, _ code: Int32) -> Never {
    log(message)
    exit(code)
}

let arguments = CommandLine.arguments
guard arguments.count == 3, let segmentSeconds = Double(arguments[2]), segmentSeconds > 0 else {
    fail("Usage: seatmate-rec <output folder> <seconds per segment>", 2)
}
let outputDir = URL(fileURLWithPath: arguments[1], isDirectory: true)
var isDir: ObjCBool = false
guard FileManager.default.fileExists(atPath: outputDir.path, isDirectory: &isDir), isDir.boolValue else {
    fail("Output folder not found: \(outputDir.path)", 1)
}

let outputFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)!
let framesPerSegment = AVAudioFramePosition(segmentSeconds * 16000)
let nameFormatter: DateFormatter = {
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.dateFormat = "'seg_'yyyyMMdd_HHmmss'.wav'"
    return f
}()

struct RecorderError: LocalizedError {
    let errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

final class Recorder {
    let engine = AVAudioEngine()
    let queue = DispatchQueue(label: "seatmate-rec.writer")
    var converter: AVAudioConverter?
    var file: AVAudioFile?
    var framesInFile: AVAudioFramePosition = 0

    func start() throws {
        let input = engine.inputNode
        let inputFormat = input.outputFormat(forBus: 0)
        guard inputFormat.sampleRate > 0, inputFormat.channelCount > 0 else {
            throw RecorderError("No input device found")
        }
        guard let newConverter = AVAudioConverter(from: inputFormat, to: outputFormat) else {
            throw RecorderError("Cannot convert the input device's audio format: \(inputFormat)")
        }
        queue.sync { converter = newConverter }
        input.installTap(onBus: 0, bufferSize: 4096, format: inputFormat) { buffer, _ in
            self.queue.sync { self.write(buffer, inputRate: inputFormat.sampleRate) }
        }
        engine.prepare()
        try engine.start()
    }

    // Runs on `queue`.
    func write(_ buffer: AVAudioPCMBuffer, inputRate: Double) {
        guard let converter = converter else { return }
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * outputFormat.sampleRate / inputRate) + 64
        guard let converted = AVAudioPCMBuffer(pcmFormat: outputFormat, frameCapacity: capacity) else { return }
        var supplied = false
        var error: NSError?
        converter.convert(to: converted, error: &error) { _, status in
            if supplied {
                status.pointee = .noDataNow
                return nil
            }
            supplied = true
            status.pointee = .haveData
            return buffer
        }
        if let error = error {
            log("Audio conversion failed: \(error.localizedDescription)")
            return
        }
        do {
            if file == nil || framesInFile >= framesPerSegment {
                try openNewFile()
            }
            try file?.write(from: converted)
            framesInFile += AVAudioFramePosition(converted.frameLength)
        } catch {
            fail("Could not write the audio file: \(error.localizedDescription)", 1)
        }
    }

    // Runs on `queue`.
    func openNewFile() throws {
        file = nil  // closing the previous segment finalizes its header
        var date = Date()
        var url = outputDir.appendingPathComponent(nameFormatter.string(from: date))
        while FileManager.default.fileExists(atPath: url.path) {
            date = date.addingTimeInterval(1)
            url = outputDir.appendingPathComponent(nameFormatter.string(from: date))
        }
        file = try AVAudioFile(forWriting: url, settings: outputFormat.settings,
                               commonFormat: .pcmFormatInt16, interleaved: true)
        framesInFile = 0
    }

    func restart() {
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        do {
            try start()
            log("Input device changed; capture restarted")
        } catch {
            fail("Could not continue recording after the input device changed: \(error.localizedDescription)", 1)
        }
    }

    func finish() {
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        queue.sync { file = nil }
    }
}

let recorder = Recorder()

var signalSources: [DispatchSourceSignal] = []
for sig in [SIGINT, SIGTERM] {
    signal(sig, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
    source.setEventHandler {
        recorder.finish()
        exit(0)
    }
    source.resume()
    signalSources.append(source)
}

NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange,
                                       object: recorder.engine, queue: .main) { _ in
    recorder.restart()
}

// With microphone access denied, AVAudioEngine may start and deliver silence or nothing.
// Fail loudly instead; a first-time prompt (.notDetermined) is left to the engine start.
switch AVCaptureDevice.authorizationStatus(for: .audio) {
case .denied, .restricted:
    fail("No microphone access: allow the app you are using (Terminal, Claude and so on) in System Settings → Privacy & Security → Microphone", 3)
default:
    break
}

do {
    try recorder.start()
} catch {
    fail("Could not start recording: \(error.localizedDescription)", 1)
}
log("Recording started: \(recorder.engine.inputNode.outputFormat(forBus: 0))")
dispatchMain()

// Local-only speech for macOS 26+. No microphone handle, language installation,
// file URL, audio cache, embedded identity, cloud recognizer or network client.
import Foundation
import Speech
import AVFAudio

enum VoiceFailure: Error { case unavailable, malformed }

enum VoicePCM {
    // The Python service verifies the single canonical WAV format and passes
    // only the payload (little-endian 16 kHz PCM, mono, up to twenty seconds).
    static func decode(_ pcm: Data) throws -> AVAudioPCMBuffer {
        guard !pcm.isEmpty, pcm.count <= 640000, pcm.count % 2 == 0,
              let format = AVAudioFormat(commonFormat: .pcmFormatInt16,
                                         sampleRate: 16000, channels: 1, interleaved: false),
              let input = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: UInt32(pcm.count/2)),
              let channel = input.int16ChannelData else { throw VoiceFailure.malformed }
        input.frameLength = input.frameCapacity
        pcm.copyBytes(to: UnsafeMutableRawBufferPointer(start: channel[0], count: pcm.count))
        return input
    }

    static func convert(_ input: AVAudioPCMBuffer, to format: AVAudioFormat) throws -> AVAudioPCMBuffer {
        if input.format == format { return input }
        guard format.channelCount == 1, (8000...96000).contains(format.sampleRate),
              let converter = AVAudioConverter(from: input.format, to: format),
              let output = AVAudioPCMBuffer(pcmFormat: format, frameCapacity:
                    UInt32(ceil(Double(input.frameLength) * format.sampleRate / 16000)) + 2048)
        else { throw VoiceFailure.unavailable }
        var error: NSError?
        let source = OnceBuffer(input)
        let result = converter.convert(to: output, error: &error) { _, status in
            source.take(status)
        }
        guard result != .error, error == nil, output.frameLength > 0 else {
            throw VoiceFailure.malformed
        }
        return output
    }

    // One converter synchronously consumes a single in-memory audio buffer.
    private final class OnceBuffer: @unchecked Sendable {
        private var input: AVAudioPCMBuffer?
        init(_ input: AVAudioPCMBuffer) { self.input = input }
        func take(_ status: UnsafeMutablePointer<AVAudioConverterInputStatus>) -> AVAudioBuffer? {
            guard let audio = input else {
                status.pointee = .endOfStream
                return nil
            }
            input = nil
            status.pointee = .haveData
            return audio
        }
    }
}

@available(macOS 26.0, *)
enum InstalledChinese {
    case transcriber(Locale)
    case dictation(Locale)

    static func current() async throws -> Self {
        func chinese(_ locale: Locale) -> Bool {
            locale.language.languageCode?.identifier == "zh" &&
            (locale.region?.identifier == "CN" ||
             (locale.region == nil && locale.language.script?.identifier == "Hans"))
        }
        if SpeechTranscriber.isAvailable,
           let locale = await SpeechTranscriber.installedLocales.first(where: chinese) {
            return .transcriber(locale)
        }
        if let locale = await DictationTranscriber.installedLocales.first(where: chinese) {
            return .dictation(locale)
        }
        throw VoiceFailure.unavailable
    }

    func text(_ input: AVAudioPCMBuffer) async throws -> String {
        switch self {
        case .transcriber(let locale):
            let recognizer = SpeechTranscriber(locale: locale, preset: .transcription)
            return try await analyze(input, recognizer) {
                var text = ""
                for try await item in recognizer.results where item.isFinal {
                    text += String(item.text.characters)
                }
                return text
            }
        case .dictation(let locale):
            let recognizer = DictationTranscriber(locale: locale, preset: .shortDictation)
            return try await analyze(input, recognizer) {
                var text = ""
                for try await item in recognizer.results where item.isFinal {
                    text += String(item.text.characters)
                }
                return text
            }
        }
    }

    private func analyze(_ input: AVAudioPCMBuffer, _ module: any SpeechModule,
                         collect: @escaping @Sendable () async throws -> String) async throws -> String {
        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(
            compatibleWith: [module], considering: input.format
        ) else { throw VoiceFailure.unavailable }
        let frames = try VoicePCM.convert(input, to: format)
        let analyzer = SpeechAnalyzer(modules: [module])
        let (sequence, continuation) = AsyncStream<AnalyzerInput>.makeStream()
        continuation.yield(AnalyzerInput(buffer: frames))
        continuation.finish()
        let consumer = Task { try await collect() }
        do {
            try await analyzer.start(inputSequence: sequence)
            try await analyzer.finalizeAndFinishThroughEndOfInput()
            return try await consumer.value
        } catch {
            consumer.cancel()
            await analyzer.cancelAndFinishNow()
            throw error
        }
    }
}

@main struct ShizhiSpeech {
    static func main() async {
        guard #available(macOS 26.0, *), CommandLine.arguments.count == 2 else { exit(2) }
        do {
            switch CommandLine.arguments[1] {
            case "--check":
                _ = try await InstalledChinese.current()
                print("ready")
            case "--transcribe":
                let bytes = FileHandle.standardInput.readDataToEndOfFile()
                let input = try VoicePCM.decode(bytes)
                let service = try await InstalledChinese.current()
                let text = try await service.text(input)
                let payload = try JSONEncoder().encode(["text": text])
                guard payload.count <= 8192 else { exit(3) }
                FileHandle.standardOutput.write(payload)
            default: exit(2)
            }
        } catch { exit(1) }
    }
}

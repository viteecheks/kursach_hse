import Foundation
import Vision
import AppKit

let probe = VNRecognizeTextRequest()
probe.usesCPUOnly = true
probe.recognitionLevel = .accurate
let languages = try probe.supportedRecognitionLanguages()
guard languages.contains("ru-RU") else {
    print(languages)
    exit(1)
}
for arg in CommandLine.arguments.dropFirst() {
    try autoreleasepool {
        let started = ProcessInfo.processInfo.systemUptime
        let req = VNRecognizeTextRequest()
        req.usesCPUOnly = true
        req.recognitionLevel = .accurate
        req.recognitionLanguages = ["ru-RU","en-US"]
        req.usesLanguageCorrection = false
        let handler = VNImageRequestHandler(url: URL(fileURLWithPath:arg))
        do { try handler.perform([req]) } catch {
            req.usesCPUOnly = false
            try handler.perform([req])
        }
        let rows = (req.results ?? []).compactMap { item -> [String:Any]? in
            guard let result = item.topCandidates(1).first else { return nil }
            let b = item.boundingBox
            return ["text":result.string,"confidence":result.confidence,
                    "box":[b.minX,1-b.maxY,b.maxX,1-b.minY]]
        }
        let data = try JSONSerialization.data(withJSONObject:["image":URL(fileURLWithPath:arg).lastPathComponent,"rows":rows,"seconds":ProcessInfo.processInfo.systemUptime-started], options:.sortedKeys)
        print(String(decoding:data,as:UTF8.self))
        fflush(stdout)
    }
}

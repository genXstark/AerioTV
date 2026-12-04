import AppKit
import Vision

let url = URL(fileURLWithPath: CommandLine.arguments[1])
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
try VNImageRequestHandler(url: url).perform([request])
let text = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string.lowercased() }.joined(separator: " ")
let hasBrand = text.contains("wolves tv")
let hasSetup = ["playlist", "set up", "setup", "connect", "get started", "welcome", "restore", "add a server"].contains(where: text.contains)
exit(hasBrand && hasSetup ? 0 : 1)

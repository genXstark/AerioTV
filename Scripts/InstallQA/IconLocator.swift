#if os(iOS)
import CoreGraphics
import UIKit

// SpringBoard does not always expose a newly installed web clip as an XCUI icon.
// Compare its supplied artwork with the visible Home Screen before sending a tap.
enum IconLocator {
    private static func pixels(_ image: CGImage, width: Int, height: Int) -> [UInt8]? {
        var output = [UInt8](repeating: 0, count: width * height * 4)
        let drawn = output.withUnsafeMutableBytes { bytes -> Bool in
            guard let space = CGColorSpace(name: CGColorSpace.sRGB),
                  let canvas = CGContext(data: bytes.baseAddress, width: width, height: height,
                    bitsPerComponent: 8, bytesPerRow: 4 * width, space: space,
                    bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue)
            else { return false }
            canvas.interpolationQuality = .high
            canvas.draw(image, in: CGRect(x: 0, y: 0, width: CGFloat(width), height: CGFloat(height)))
            return true
        }
        return drawn ? output : nil
    }

    static func center(in image: CGImage, reference: CGImage) -> CGVector? {
        let width = 180
        let height = Int((Double(image.height) * Double(width) / Double(image.width)).rounded())
        guard height > width, let screen = pixels(image, width: width, height: height) else { return nil }
        let locations = [0.20, 0.32, 0.44, 0.56, 0.68, 0.80]
        // Confirmed on the recorded installation. The installed icon scored about
        // 16 per colour component. The pre-install Home Screen scored above 32.
        var best = 24 * locations.count * locations.count * 3
        var result: CGVector?
        for size in [27, 29, 25, 31, 23, 33] {
            guard let pattern = pixels(reference, width: size, height: size) else { continue }
            var points: [(offset: Int, red: Int, green: Int, blue: Int)] = []
            for v in locations {
                for u in locations {
                    let x = Int(Double(size) * u), y = Int(Double(size) * v)
                    let index = (y * size + x) * 4
                    points.append(((y * width + x) * 4, Int(pattern[index]),
                                   Int(pattern[index + 1]), Int(pattern[index + 2])))
                }
            }
            for y in (height / 20)..<min(height - size, height * 82 / 100) {
                for x in 0..<(width - size) {
                    let base = (y * width + x) * 4
                    var cost = 0
                    for point in points {
                        let i = base + point.offset
                        cost += abs(Int(screen[i]) - point.red)
                        cost += abs(Int(screen[i + 1]) - point.green)
                        cost += abs(Int(screen[i + 2]) - point.blue)
                        if cost >= best { break }
                    }
                    if cost < best {
                        best = cost
                        result = CGVector(dx: (CGFloat(x) + CGFloat(size)/2) / CGFloat(width),
                                          dy: (CGFloat(y) + CGFloat(size)/2) / CGFloat(height))
                    }
                }
            }
        }
        return result
    }
}
#endif

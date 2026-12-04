import Foundation
import CoreGraphics
import ImageIO

// Compare the centre of the picture. Omit the status bar and player chrome.
let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { exit(2) }
let w = CGFloat(image.width), h = CGFloat(image.height)
guard let crop = image.cropping(to: CGRect(x: w*0.2, y: h*0.46, width: w*0.6, height: h*0.08)) else { exit(2) }
var bytes = [UInt8](repeating: 0, count: 256)
bytes.withUnsafeMutableBytes { ptr in
    guard let context = CGContext(data: ptr.baseAddress, width: 32, height: 8, bitsPerComponent: 8,
                                  bytesPerRow: 32, space: CGColorSpaceCreateDeviceGray(), bitmapInfo: 0) else { exit(2) }
    context.draw(crop, in: CGRect(x: 0, y: 0, width: 32, height: 8))
}
FileHandle.standardOutput.write(Data(bytes))

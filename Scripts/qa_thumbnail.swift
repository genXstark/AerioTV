import Foundation
import CoreGraphics
import ImageIO

let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { exit(2) }
let w = CGFloat(image.width), h = CGFloat(image.height)
let pictureHeight = min(h, w * 9 / 16)
let y = (h - pictureHeight) / 2
// Preserve the original central sample. The four interior regions also catch motion
// around a static anchor desk without counting the phone's status bar or transport.
let regions = [
    CGRect(x: w*0.2, y: h*0.46, width: w*0.6, height: h*0.08),
    CGRect(x: w*0.14, y: y + pictureHeight*0.22, width: w*0.34, height: pictureHeight*0.23),
    CGRect(x: w*0.52, y: y + pictureHeight*0.22, width: w*0.34, height: pictureHeight*0.23),
    CGRect(x: w*0.14, y: y + pictureHeight*0.55, width: w*0.34, height: pictureHeight*0.23),
    CGRect(x: w*0.52, y: y + pictureHeight*0.55, width: w*0.34, height: pictureHeight*0.23)
]
for region in regions {
    guard let crop = image.cropping(to: region) else { exit(2) }
    var bytes = [UInt8](repeating: 0, count: 256)
    bytes.withUnsafeMutableBytes { ptr in
        guard let context = CGContext(data: ptr.baseAddress, width: 32, height: 8, bitsPerComponent: 8,
                                      bytesPerRow: 32, space: CGColorSpaceCreateDeviceGray(), bitmapInfo: 0) else { exit(2) }
        context.draw(crop, in: CGRect(x: 0, y: 0, width: 32, height: 8))
    }
    FileHandle.standardOutput.write(Data(bytes))
}

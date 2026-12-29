// Rysuje ikonę: pionowa rolka z trójkątem odtwarzania.   icon FOLDER.iconset
import AppKit

let folder = URL(fileURLWithPath: CommandLine.arguments[1])
try! FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)

func draw(_ pixels: Int) -> Data {
    let image = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                 colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: image)
    let scale = CGFloat(pixels) / 1024
    func box(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ round: CGFloat) -> NSBezierPath {
        NSBezierPath(roundedRect: NSRect(x: x * scale, y: y * scale, width: w * scale, height: h * scale), xRadius: round * scale, yRadius: round * scale)
    }
    NSGradient(starting: NSColor(red: 0.20, green: 0.42, blue: 0.98, alpha: 1), ending: NSColor(red: 0.08, green: 0.22, blue: 0.72, alpha: 1))!
        .draw(in: box(100, 100, 824, 824, 186), angle: -90)
    NSColor.white.withAlphaComponent(0.35).setFill()
    box(232, 292, 250, 440, 52).fill()
    box(542, 292, 250, 440, 52).fill()
    NSColor.white.setFill()
    box(347, 232, 330, 560, 64).fill()
    NSColor(red: 0.10, green: 0.28, blue: 0.82, alpha: 1).setFill()
    let play = NSBezierPath()
    play.move(to: NSPoint(x: 452 * scale, y: 622 * scale))
    play.line(to: NSPoint(x: 452 * scale, y: 402 * scale))
    play.line(to: NSPoint(x: 612 * scale, y: 512 * scale))
    play.close()
    play.lineJoinStyle = .round
    play.lineWidth = 28 * scale
    play.fill()
    NSColor(red: 0.10, green: 0.28, blue: 0.82, alpha: 1).setStroke()
    play.stroke()
    NSGraphicsContext.restoreGraphicsState()
    return image.representation(using: .png, properties: [:])!
}

for size in [16, 32, 128, 256, 512] {
    try! draw(size).write(to: folder.appendingPathComponent("icon_\(size)x\(size).png"))
    try! draw(size * 2).write(to: folder.appendingPathComponent("icon_\(size)x\(size)@2x.png"))
}

// Generate the Jarvis AppIcon.icns: a dark glass squircle with a glowing
// HUD arc-reactor (segmented rings and a bright core).
//   swift scripts/make_jarvis_icon.swift Resources/AppIcon.icns
import AppKit

let outPath = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "Resources/AppIcon.icns"

func color(_ hex: UInt32, alpha: CGFloat = 1.0) -> CGColor {
    CGColor(srgbRed: CGFloat((hex >> 16) & 0xFF) / 255, green: CGFloat((hex >> 8) & 0xFF) / 255,
            blue: CGFloat(hex & 0xFF) / 255, alpha: alpha)
}

func drawIcon(size px: Int) -> NSBitmapImageRep {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                               samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                               bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    let g = NSGraphicsContext(bitmapImageRep: rep)!
    NSGraphicsContext.current = g
    let ctx = g.cgContext
    let s = CGFloat(px)
    let space = CGColorSpaceCreateDeviceRGB()
    // Squircle body (Apple's grid: 824/1024 with 100 px margin).
    let inset = s * 100 / 1024, side = s * 824 / 1024
    let body = CGPath(roundedRect: CGRect(x: inset, y: inset, width: side, height: side),
                      cornerWidth: side * 0.225, cornerHeight: side * 0.225, transform: nil)
    ctx.saveGState()
    ctx.setShadow(offset: CGSize(width: 0, height: -s * 0.01), blur: s * 0.03, color: color(0x000000, alpha: 0.45))
    ctx.addPath(body); ctx.setFillColor(color(0x070B16)); ctx.fillPath()
    ctx.restoreGState()
    ctx.saveGState()
    ctx.addPath(body); ctx.clip()
    let bg = CGGradient(colorsSpace: space, colors: [color(0x0E1A33), color(0x05080F)] as CFArray, locations: [0, 1])!
    ctx.drawLinearGradient(bg, start: CGPoint(x: 0, y: s), end: CGPoint(x: 0, y: 0), options: [])
    let c = CGPoint(x: s / 2, y: s / 2)
    // Ambient cyan glow.
    let glow = CGGradient(colorsSpace: space, colors: [color(0x22C6F2, alpha: 0.55), color(0x22C6F2, alpha: 0.12),
                                                       color(0x22C6F2, alpha: 0)] as CFArray, locations: [0, 0.45, 1])!
    ctx.drawRadialGradient(glow, startCenter: c, startRadius: 0, endCenter: c, endRadius: s * 0.42, options: [])
    // HUD tick ring.
    ctx.setStrokeColor(color(0x6FE0FF, alpha: 0.55))
    ctx.setLineWidth(max(1, s * 0.006))
    for i in 0..<60 {
        let a = CGFloat(i) / 60 * 2 * .pi
        let r0 = s * (i % 5 == 0 ? 0.335 : 0.345), r1 = s * 0.36
        ctx.move(to: CGPoint(x: c.x + cos(a) * r0, y: c.y + sin(a) * r0))
        ctx.addLine(to: CGPoint(x: c.x + cos(a) * r1, y: c.y + sin(a) * r1))
    }
    ctx.strokePath()
    // Outer segmented ring.
    ctx.setShadow(offset: .zero, blur: s * 0.03, color: color(0x22C6F2, alpha: 0.9))
    ctx.setStrokeColor(color(0x22C6F2))
    ctx.setLineWidth(s * 0.03)
    ctx.setLineCap(.round)
    for i in 0..<10 {
        let a0 = CGFloat(i) / 10 * 2 * .pi + 0.08, a1 = a0 + 2 * .pi / 10 - 0.22
        ctx.addArc(center: c, radius: s * 0.27, startAngle: a0, endAngle: a1, clockwise: false)
        ctx.strokePath()
    }
    // Inner ring.
    ctx.setStrokeColor(color(0x6FE0FF, alpha: 0.9))
    ctx.setLineWidth(s * 0.018)
    ctx.addArc(center: c, radius: s * 0.18, startAngle: 0, endAngle: 2 * .pi, clockwise: false)
    ctx.strokePath()
    // Core.
    let core = CGGradient(colorsSpace: space, colors: [color(0xFFFFFF), color(0xB8F2FF), color(0x22C6F2, alpha: 0.9),
                                                       color(0x22C6F2, alpha: 0)] as CFArray, locations: [0, 0.35, 0.7, 1])!
    ctx.setShadow(offset: .zero, blur: 0, color: nil)
    ctx.drawRadialGradient(core, startCenter: c, startRadius: 0, endCenter: c, endRadius: s * 0.13, options: [])
    ctx.restoreGState()
    NSGraphicsContext.restoreGraphicsState()
    return rep
}

let fm = FileManager.default
let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("Jarvis-\(getpid()).iconset")
try? fm.removeItem(at: tmp)
try fm.createDirectory(at: tmp, withIntermediateDirectories: true)
for pt in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let name = "icon_\(pt)x\(pt)\(scale == 2 ? "@2x" : "").png"
        try drawIcon(size: pt * scale).representation(using: .png, properties: [:])!.write(to: tmp.appendingPathComponent(name))
    }
}
if let preview = ProcessInfo.processInfo.environment["JARVIS_ICON_PREVIEW"], !preview.isEmpty {
    try? fm.removeItem(atPath: preview)
    try fm.copyItem(at: tmp.appendingPathComponent("icon_512x512@2x.png"), to: URL(fileURLWithPath: preview))
}
let p = Process()
p.executableURL = URL(fileURLWithPath: "/usr/bin/iconutil")
p.arguments = ["-c", "icns", tmp.path, "-o", outPath]
try p.run(); p.waitUntilExit()
try? fm.removeItem(at: tmp)
print(p.terminationStatus == 0 ? "wrote \(outPath)" : "iconutil failed")

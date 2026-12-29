// Pomocnik Short Managera: znajduje twarze na klatkach (Vision) i sprawdza, czy czcionka jest dostępna.
//   helper faces a.jpg b.jpg  ->  [{"file":"a.jpg","faces":[{"x":0.1,"y":0.2,"w":0.3,"h":0.4}]}]   (ułamki kadru, y od góry)
//   helper font Veneer-Regular <foldery z czcionkami…>  ->  {"found":true}
import AppKit
import Vision

func output(_ value: Any) {
    FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: value))
}

func faces(in path: String) -> [[String: Double]] {
    let request = VNDetectFaceRectanglesRequest()
    try? VNImageRequestHandler(url: URL(fileURLWithPath: path)).perform([request])
    return (request.results ?? []).filter { $0.confidence >= 0.5 }.map {
        let box = $0.boundingBox
        return ["x": box.minX, "y": 1 - box.maxY, "w": box.width, "h": box.height]
    }
}

/// Czcionki z Adobe Fonts nie są widoczne w systemie, leżą w ukrytym folderze Adobe. Tam szukamy ich po nazwie.
func font(_ name: String, in folders: [String]) -> Bool {
    if NSFont(name: name, size: 12) != nil { return true }
    for folder in folders {
        for case let file as URL in FileManager.default.enumerator(at: URL(fileURLWithPath: folder), includingPropertiesForKeys: nil) ?? .init() {
            let fonts = CTFontManagerCreateFontDescriptorsFromURL(file as CFURL) as? [CTFontDescriptor] ?? []
            if fonts.contains(where: { CTFontDescriptorCopyAttribute($0, kCTFontNameAttribute) as? String == name }) { return true }
        }
    }
    return false
}

let arguments = Array(CommandLine.arguments.dropFirst())
switch arguments.first {
case "faces":
    let files = Array(arguments.dropFirst())
    var found = [[[String: Double]]](repeating: [], count: files.count)
    let lock = NSLock()
    DispatchQueue.concurrentPerform(iterations: files.count) { index in
        let result = autoreleasepool { faces(in: files[index]) }
        lock.withLock { found[index] = result }
    }
    output(zip(files, found).map { ["file": $0, "faces": $1] as [String: Any] })
case "font" where arguments.count >= 2:
    output(["found": font(arguments[1], in: Array(arguments.dropFirst(2)))])
default:
    FileHandle.standardError.write("Użycie: helper faces <pliki> | helper font <nazwa> <foldery>\n".data(using: .utf8)!)
    exit(2)
}

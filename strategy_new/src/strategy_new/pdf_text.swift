import Foundation
import PDFKit

guard CommandLine.arguments.count > 1 else {
    fputs("Missing PDF path\n", stderr)
    exit(2)
}

let fileURL = URL(fileURLWithPath: CommandLine.arguments[1])
guard let document = PDFDocument(url: fileURL), let text = document.string else {
    fputs("PDF has no extractable text\n", stderr)
    exit(1)
}

print(text)

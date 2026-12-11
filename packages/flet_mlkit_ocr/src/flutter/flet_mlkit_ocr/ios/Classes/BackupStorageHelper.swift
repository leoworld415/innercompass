import Flutter
import UIKit

/// Native iOS backup storage (Documents/InnerCompass, visible in Files app) & Share Sheet helper.
final class BackupStorageHelper {
    private static func sanitizeFileName(_ raw: String) -> String {
        let allowed = CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")
        let cleaned = raw.unicodeScalars.map { allowed.contains($0) ? Character($0) : "_" }
        let str = String(cleaned)
        return str.isEmpty ? "inner_compass_backup.json" : str
    }

    private static func writeBackupFile(fileName: String, content: String) -> (URL?, String) {
        let safeName = sanitizeFileName(fileName)
        guard let docsDir = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first else {
            return (nil, "")
        }
        let targetDir = docsDir.appendingPathComponent("InnerCompass", isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: targetDir, withIntermediateDirectories: true)
            let fileURL = targetDir.appendingPathComponent(safeName)
            guard let data = content.data(using: .utf8) else {
                return (nil, "")
            }
            try data.write(to: fileURL, options: .atomic)
            return (fileURL, "Files/InnerCompass/\(safeName)")
        } catch {
            return (nil, "")
        }
    }

    static func saveBackupToDownloads(
        fileName: String,
        content: String,
        result: @escaping FlutterResult
    ) {
        guard !content.isEmpty else {
            result("")
            return
        }
        let (_, displayPath) = writeBackupFile(fileName: fileName, content: content)
        result(displayPath)
    }

    static func shareBackupFile(
        fileName: String,
        content: String,
        result: @escaping FlutterResult
    ) {
        guard !content.isEmpty else {
            result(false)
            return
        }
        let (fileURL, _) = writeBackupFile(fileName: fileName, content: content)
        guard let url = fileURL else {
            result(false)
            return
        }

        DispatchQueue.main.async {
            guard let presenter = topViewController() else {
                result(false)
                return
            }
            let activityVC = UIActivityViewController(activityItems: [url], applicationActivities: nil)
            // Anchor popover cleanly on iPad to prevent UIPopoverPresentationController crash
            if let popover = activityVC.popoverPresentationController {
                popover.sourceView = presenter.view
                popover.sourceRect = CGRect(
                    x: presenter.view.bounds.midX,
                    y: presenter.view.bounds.midY,
                    width: 1,
                    height: 1
                )
                popover.permittedArrowDirections = []
            }
            presenter.present(activityVC, animated: true) {
                result(true)
            }
        }
    }

    private static func topViewController() -> UIViewController? {
        for scene in UIApplication.shared.connectedScenes {
            guard let windowScene = scene as? UIWindowScene else { continue }
            guard let root = windowScene.windows.first(where: { $0.isKeyWindow })?.rootViewController
                ?? windowScene.windows.first?.rootViewController else {
                continue
            }
            var top = root
            while let presented = top.presentedViewController {
                top = presented
            }
            return top
        }
        return nil
    }
}

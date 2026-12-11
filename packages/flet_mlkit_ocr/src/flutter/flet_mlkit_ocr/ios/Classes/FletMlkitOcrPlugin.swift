import Flutter
import UIKit
import UserNotifications

/// Native iOS MethodChannel router for InnerCompass.
/// Mirrors the Android plugin channel ("com.leochoi.innercompass/native") so the
/// shared Python & Dart codebase works identically across Android and iOS.
@objc public class FletMlkitOcrPlugin: NSObject, FlutterPlugin, UNUserNotificationCenterDelegate {
    private static var sharedInstance: FletMlkitOcrPlugin?

    @objc public static func register(with registrar: FlutterPluginRegistrar) {
        let channel = FlutterMethodChannel(
            name: "com.leochoi.innercompass/native",
            binaryMessenger: registrar.messenger()
        )
        let instance = FletMlkitOcrPlugin()
        sharedInstance = instance
        registrar.addMethodCallDelegate(instance, channel: channel)

        // Allow test/scheduled notifications to display banners even while app is open
        UNUserNotificationCenter.current().delegate = instance
    }

    public func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        if #available(iOS 14.0, *) {
            completionHandler([.banner, .sound, .list])
        } else {
            completionHandler([.alert, .sound])
        }
    }

    public func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
        let args = call.arguments as? [String: Any] ?? [:]

        switch call.method {
        case "canBiometric":
            result(BiometricHelper.canStrongBiometric())

        case "authenticateBiometric":
            let title = (args["title"] as? String) ?? "Unlock InnerCompass"
            let subtitle = (args["subtitle"] as? String) ?? ""
            let cancelText = (args["cancelText"] as? String) ?? "Use PIN"
            BiometricHelper.authenticate(
                title: title,
                subtitle: subtitle,
                cancelText: cancelText,
                result: result
            )

        case "setPrivacyScreen":
            let enabled = (args["enabled"] as? Bool) ?? false
            BiometricHelper.setPrivacyScreen(enabled: enabled, result: result)

        case "saveBackupToDownloads":
            let fileName = (args["fileName"] as? String) ?? "inner_compass_auto_latest.json"
            let content = (args["content"] as? String) ?? ""
            BackupStorageHelper.saveBackupToDownloads(
                fileName: fileName,
                content: content,
                result: result
            )

        case "shareBackupFile":
            let fileName = (args["fileName"] as? String) ?? "inner_compass_backup.json"
            let content = (args["content"] as? String) ?? ""
            BackupStorageHelper.shareBackupFile(
                fileName: fileName,
                content: content,
                result: result
            )

        case "requestNotificationPermission":
            ReminderScheduler.requestPermission(result: result)

        case "syncDailyReminders":
            let alarmsJson = (args["alarmsJson"] as? String) ?? "[]"
            ReminderScheduler.syncAlarms(alarmsJson: alarmsJson, result: result)

        case "showInstantNotification":
            let id = (args["id"] as? NSNumber)?.intValue ?? 9901
            let channelId = (args["channel"] as? String) ?? "innercompass_meds"
            let title = (args["title"] as? String) ?? "InnerCompass"
            let body = (args["body"] as? String) ?? ""
            ReminderScheduler.showInstantNotification(
                id: id,
                channel: channelId,
                title: title,
                body: body,
                result: result
            )

        default:
            result(FlutterMethodNotImplemented)
        }
    }
}

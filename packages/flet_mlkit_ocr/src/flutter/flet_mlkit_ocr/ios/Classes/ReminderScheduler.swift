import Flutter
import Foundation
import UserNotifications

/// Native iOS daily background reminder scheduler using UNUserNotificationCenter.
/// Repeating UNCalendarNotificationTriggers fire reliably even when the app is
/// terminated, screen is locked, or after an iPhone/iPad restart.
final class ReminderScheduler {
    private static let idPrefix = "innercompass_alarm_"

    static func requestPermission(result: @escaping FlutterResult) {
        let center = UNUserNotificationCenter.current()
        center.requestAuthorization(options: [.alert, .sound, .badge]) { granted, _ in
            DispatchQueue.main.async {
                result(granted)
            }
        }
    }

    static func syncAlarms(alarmsJson: String, result: @escaping FlutterResult) {
        let center = UNUserNotificationCenter.current()
        center.getPendingNotificationRequests { pending in
            let oldIds = pending
                .map { $0.identifier }
                .filter { $0.hasPrefix(idPrefix) }
            if !oldIds.isEmpty {
                center.removePendingNotificationRequests(withIdentifiers: oldIds)
            }

            guard let data = alarmsJson.data(using: .utf8),
                  let rawArray = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]] else {
                DispatchQueue.main.async { result(0) }
                return
            }

            let lock = NSLock()
            var scheduledCount = 0
            let group = DispatchGroup()

            for item in rawArray {
                let id = (item["id"] as? NSNumber)?.intValue ?? 0
                let hour = (item["hour"] as? NSNumber)?.intValue ?? -1
                let minute = (item["minute"] as? NSNumber)?.intValue ?? -1
                let title = (item["title"] as? String) ?? "InnerCompass"
                let body = (item["body"] as? String) ?? ""
                let channel = (item["channel"] as? String) ?? "innercompass_meds"

                guard id > 0, (0...23).contains(hour), (0...59).contains(minute) else {
                    continue
                }

                let content = UNMutableNotificationContent()
                content.title = title
                content.body = body
                content.sound = .default
                content.threadIdentifier = channel
                if #available(iOS 15.0, *) {
                    content.interruptionLevel = .timeSensitive
                }

                var dateComponents = DateComponents()
                dateComponents.hour = hour
                dateComponents.minute = minute

                let trigger = UNCalendarNotificationTrigger(dateMatching: dateComponents, repeats: true)
                let request = UNNotificationRequest(
                    identifier: "\(idPrefix)\(id)",
                    content: content,
                    trigger: trigger
                )

                group.enter()
                center.add(request) { err in
                    if err == nil {
                        lock.lock()
                        scheduledCount += 1
                        lock.unlock()
                    }
                    group.leave()
                }
            }

            group.notify(queue: .main) {
                result(scheduledCount)
            }
        }
    }

    static func showInstantNotification(
        id: Int,
        channel: String,
        title: String,
        body: String,
        result: @escaping FlutterResult
    ) {
        let center = UNUserNotificationCenter.current()
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        content.threadIdentifier = channel
        if #available(iOS 15.0, *) {
            content.interruptionLevel = .timeSensitive
        }

        let trigger = UNTimeIntervalNotificationTrigger(timeInterval: 1.0, repeats: false)
        let request = UNNotificationRequest(
            identifier: "innercompass_test_\(id)",
            content: content,
            trigger: trigger
        )
        center.add(request) { err in
            DispatchQueue.main.async {
                result(err == nil)
            }
        }
    }
}

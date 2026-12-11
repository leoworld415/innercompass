import Flutter
import LocalAuthentication
import UIKit

/// Native iOS Face ID / Touch ID authentication & App Switcher privacy blur veil.
final class BiometricHelper {
    private static let privacyVeilTag = 941501
    private static var privacyEnabled = false
    private static var observersInstalled = false

    static func canStrongBiometric() -> Bool {
        let context = LAContext()
        var error: NSError?
        return context.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &error)
    }

    static func authenticate(
        title: String,
        subtitle: String,
        cancelText: String,
        result: @escaping FlutterResult
    ) {
        let context = LAContext()
        context.localizedFallbackTitle = cancelText.isEmpty ? "Use PIN" : cancelText

        var authError: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &authError) else {
            DispatchQueue.main.async {
                result([
                    "ok": false,
                    "reason": "unavailable",
                    "message": authError?.localizedDescription ?? "Biometric unavailable",
                ])
            }
            return
        }

        let reasonText = subtitle.isEmpty ? (title.isEmpty ? "Unlock InnerCompass" : title) : subtitle
        context.evaluatePolicy(
            .deviceOwnerAuthenticationWithBiometrics,
            localizedReason: reasonText
        ) { success, evalError in
            DispatchQueue.main.async {
                if success {
                    result(["ok": true, "reason": "ok", "message": ""])
                    return
                }
                let nsErr = evalError as NSError?
                let code = LAError.Code(rawValue: nsErr?.code ?? -1)
                let reason: String
                switch code {
                case .userCancel, .appCancel, .systemCancel, .userFallback:
                    reason = "cancelled"
                case .biometryLockout:
                    reason = "lockout"
                case .biometryNotAvailable, .biometryNotEnrolled:
                    reason = "unavailable"
                default:
                    reason = "error"
                }
                result([
                    "ok": false,
                    "reason": reason,
                    "message": nsErr?.localizedDescription ?? "",
                ])
            }
        }
    }

    static func setPrivacyScreen(enabled: Bool, result: @escaping FlutterResult) {
        DispatchQueue.main.async {
            privacyEnabled = enabled
            installLifecycleObserversIfNeeded()
            if !enabled {
                removePrivacyVeil()
            }
            result(true)
        }
    }

    private static func installLifecycleObserversIfNeeded() {
        guard !observersInstalled else { return }
        observersInstalled = true
        let nc = NotificationCenter.default
        nc.addObserver(
            forName: UIApplication.willResignActiveNotification,
            object: nil,
            queue: .main
        ) { _ in
            if privacyEnabled {
                showPrivacyVeil()
            }
        }
        nc.addObserver(
            forName: UIApplication.didBecomeActiveNotification,
            object: nil,
            queue: .main
        ) { _ in
            removePrivacyVeil()
        }
    }

    private static func activeKeyWindow() -> UIWindow? {
        for scene in UIApplication.shared.connectedScenes {
            guard let windowScene = scene as? UIWindowScene else { continue }
            if let key = windowScene.windows.first(where: { $0.isKeyWindow }) {
                return key
            }
            if let first = windowScene.windows.first {
                return first
            }
        }
        return nil
    }

    private static func showPrivacyVeil() {
        guard let window = activeKeyWindow() else { return }
        if window.viewWithTag(privacyVeilTag) != nil { return }
        let blur = UIBlurEffect(style: .systemMaterial)
        let veil = UIVisualEffectView(effect: blur)
        veil.frame = window.bounds
        veil.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        veil.tag = privacyVeilTag
        window.addSubview(veil)
    }

    private static func removePrivacyVeil() {
        for scene in UIApplication.shared.connectedScenes {
            guard let windowScene = scene as? UIWindowScene else { continue }
            for window in windowScene.windows {
                window.viewWithTag(privacyVeilTag)?.removeFromSuperview()
            }
        }
    }
}

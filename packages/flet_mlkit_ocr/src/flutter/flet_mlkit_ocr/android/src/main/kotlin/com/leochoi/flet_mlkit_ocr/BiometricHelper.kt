package com.leochoi.flet_mlkit_ocr

import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.CancellationSignal
import android.view.WindowManager
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Pure Android framework Class-3 strong biometric authentication & Privacy Screen helper.
 * Uses zero AndroidX/FragmentActivity dependencies so it works cleanly inside FlutterActivity.
 */
object BiometricHelper {
    fun canStrongBiometric(activity: Activity?, appContext: Context?): Boolean {
        val ctx = activity ?: appContext ?: return false
        return try {
            when {
                Build.VERSION.SDK_INT >= Build.VERSION_CODES.R -> {
                    val bm = ctx.getSystemService(BiometricManager::class.java)
                    bm != null &&
                        bm.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) ==
                        BiometricManager.BIOMETRIC_SUCCESS
                }
                Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q -> {
                    val bm = ctx.getSystemService(BiometricManager::class.java)
                    @Suppress("DEPRECATION")
                    bm != null && bm.canAuthenticate() == BiometricManager.BIOMETRIC_SUCCESS
                }
                Build.VERSION.SDK_INT >= Build.VERSION_CODES.P -> {
                    ctx.packageManager.hasSystemFeature(PackageManager.FEATURE_FINGERPRINT)
                }
                else -> false
            }
        } catch (_: Throwable) {
            false
        }
    }

    fun authenticateBiometric(
        activity: Activity?,
        appContext: Context?,
        title: String,
        subtitle: String,
        cancelText: String,
        result: MethodChannel.Result,
    ) {
        val act = activity
        if (act == null || Build.VERSION.SDK_INT < Build.VERSION_CODES.P) {
            result.success(
                mapOf("ok" to false, "reason" to "unavailable", "message" to "Biometric unavailable")
            )
            return
        }
        if (!canStrongBiometric(activity, appContext)) {
            result.success(
                mapOf("ok" to false, "reason" to "unavailable", "message" to "Strong biometric not enrolled")
            )
            return
        }

        val replied = AtomicBoolean(false)
        fun finishOnce(ok: Boolean, reason: String, message: String = "") {
            if (replied.compareAndSet(false, true)) {
                act.runOnUiThread {
                    result.success(mapOf("ok" to ok, "reason" to reason, "message" to message))
                }
            }
        }

        act.runOnUiThread {
            try {
                val executor = act.mainExecutor
                val builder = BiometricPrompt.Builder(act)
                    .setTitle(title)
                    .setNegativeButton(cancelText, executor) { _, _ ->
                        finishOnce(false, "cancelled", "")
                    }
                if (subtitle.isNotEmpty()) {
                    builder.setSubtitle(subtitle)
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    builder.setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
                }
                val prompt = builder.build()
                val cancellation = CancellationSignal()
                prompt.authenticate(
                    cancellation,
                    executor,
                    object : BiometricPrompt.AuthenticationCallback() {
                        override fun onAuthenticationSucceeded(authResult: BiometricPrompt.AuthenticationResult) {
                            finishOnce(true, "ok", "")
                        }

                        override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                            val reason = when (errorCode) {
                                BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED,
                                BiometricPrompt.BIOMETRIC_ERROR_CANCELED -> "cancelled"
                                BiometricPrompt.BIOMETRIC_ERROR_LOCKOUT,
                                BiometricPrompt.BIOMETRIC_ERROR_LOCKOUT_PERMANENT -> "lockout"
                                else -> "error"
                            }
                            finishOnce(false, reason, errString.toString())
                        }

                        override fun onAuthenticationFailed() {
                            // System stays open for retry until lockout or user cancels.
                        }
                    },
                )
            } catch (t: Throwable) {
                finishOnce(false, "error", t.message ?: t.toString())
            }
        }
    }

    fun setPrivacyScreen(activity: Activity?, enabled: Boolean, result: MethodChannel.Result) {
        val act = activity
        if (act == null) {
            result.success(false)
            return
        }
        act.runOnUiThread {
            try {
                if (enabled) {
                    act.window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
                } else {
                    act.window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
                }
                result.success(true)
            } catch (_: Throwable) {
                result.success(false)
            }
        }
    }
}

package com.leochoi.flet_mlkit_ocr

import android.app.Activity
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.net.Uri
import android.os.Build
import android.os.CancellationSignal
import android.os.Environment
import android.provider.MediaStore
import android.view.WindowManager
import io.flutter.embedding.engine.plugins.FlutterPlugin
import io.flutter.embedding.engine.plugins.activity.ActivityAware
import io.flutter.embedding.engine.plugins.activity.ActivityPluginBinding
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import io.flutter.plugin.common.PluginRegistry
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean

class FletMlkitOcrPlugin :
    FlutterPlugin,
    MethodChannel.MethodCallHandler,
    ActivityAware,
    PluginRegistry.RequestPermissionsResultListener {

    companion object {
        private const val REQ_POST_NOTIFICATIONS = 9415
    }

    private var channel: MethodChannel? = null
    private var appContext: Context? = null
    private var activity: Activity? = null
    private var activityBinding: ActivityPluginBinding? = null
    private var pendingNotifPermResult: MethodChannel.Result? = null

    override fun onAttachedToEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        appContext = binding.applicationContext
        channel = MethodChannel(binding.binaryMessenger, "com.leochoi.innercompass/native")
        channel?.setMethodCallHandler(this)
    }

    override fun onDetachedFromEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        channel?.setMethodCallHandler(null)
        channel = null
        appContext = null
    }

    override fun onAttachedToActivity(binding: ActivityPluginBinding) {
        activity = binding.activity
        activityBinding = binding
        binding.addRequestPermissionsResultListener(this)
    }

    override fun onDetachedFromActivityForConfigChanges() {
        activityBinding?.removeRequestPermissionsResultListener(this)
        activityBinding = null
        activity = null
    }

    override fun onReattachedToActivityForConfigChanges(binding: ActivityPluginBinding) {
        activity = binding.activity
        activityBinding = binding
        binding.addRequestPermissionsResultListener(this)
    }

    override fun onDetachedFromActivity() {
        activityBinding?.removeRequestPermissionsResultListener(this)
        activityBinding = null
        activity = null
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ): Boolean {
        if (requestCode != REQ_POST_NOTIFICATIONS) return false
        val granted = grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED
        pendingNotifPermResult?.success(granted)
        pendingNotifPermResult = null
        return true
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "canBiometric" -> result.success(canStrongBiometric())
            "authenticateBiometric" -> {
                val title = call.argument<String>("title") ?: "Unlock InnerCompass"
                val subtitle = call.argument<String>("subtitle") ?: ""
                val cancelText = call.argument<String>("cancelText") ?: "Use PIN"
                authenticateBiometric(title, subtitle, cancelText, result)
            }
            "setPrivacyScreen" -> {
                val enabled = call.argument<Boolean>("enabled") ?: false
                setPrivacyScreen(enabled, result)
            }
            "saveBackupToDownloads" -> {
                val fileName = call.argument<String>("fileName") ?: "inner_compass_auto_latest.json"
                val content = call.argument<String>("content") ?: ""
                saveBackupToDownloads(fileName, content, result)
            }
            "shareBackupFile" -> {
                val fileName = call.argument<String>("fileName") ?: "inner_compass_backup.json"
                val content = call.argument<String>("content") ?: ""
                val chooserTitle = call.argument<String>("chooserTitle") ?: "Share Backup to Google Drive"
                shareBackupFile(fileName, content, chooserTitle, result)
            }
            "requestNotificationPermission" -> requestNotificationPermission(result)
            "syncDailyReminders" -> {
                val alarmsJson = call.argument<String>("alarmsJson") ?: "[]"
                val ctx = appContext ?: activity
                if (ctx == null) {
                    result.success(0)
                } else {
                    result.success(ReminderScheduler.syncAlarms(ctx, alarmsJson))
                }
            }
            "showInstantNotification" -> {
                val ctx = appContext ?: activity
                val id = call.argument<Int>("id") ?: 9901
                val channel = call.argument<String>("channel") ?: ReminderScheduler.CHANNEL_MEDS
                val title = call.argument<String>("title") ?: "InnerCompass"
                val body = call.argument<String>("body") ?: ""
                if (ctx == null) {
                    result.success(false)
                } else {
                    result.success(ReminderScheduler.showNotification(ctx, id, channel, title, body))
                }
            }
            else -> result.notImplemented()
        }
    }

    private fun canStrongBiometric(): Boolean {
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

    private fun authenticateBiometric(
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
        if (!canStrongBiometric()) {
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

    private fun setPrivacyScreen(enabled: Boolean, result: MethodChannel.Result) {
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

    private fun writeMediaStoreDownload(ctx: Context, fileName: String, content: String): Pair<Uri?, String> {
        val safeName = fileName.replace(Regex("[^A-Za-z0-9._-]"), "_")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val resolver = ctx.contentResolver
            val relPath = Environment.DIRECTORY_DOWNLOADS + "/InnerCompass/"
            val collection = MediaStore.Downloads.EXTERNAL_CONTENT_URI

            val selection = "${MediaStore.MediaColumns.DISPLAY_NAME} = ? AND ${MediaStore.MediaColumns.RELATIVE_PATH} = ?"
            val selectionArgs = arrayOf(safeName, relPath)
            var targetUri = resolver.query(
                collection,
                arrayOf(MediaStore.MediaColumns._ID),
                selection,
                selectionArgs,
                null,
            )?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val id = cursor.getLong(0)
                    android.content.ContentUris.withAppendedId(collection, id)
                } else null
            }

            if (targetUri == null) {
                val values = ContentValues().apply {
                    put(MediaStore.MediaColumns.DISPLAY_NAME, safeName)
                    put(MediaStore.MediaColumns.MIME_TYPE, "application/json")
                    put(MediaStore.MediaColumns.RELATIVE_PATH, relPath)
                }
                targetUri = resolver.insert(collection, values)
            }

            if (targetUri != null) {
                resolver.openOutputStream(targetUri, "wt")?.use { out ->
                    out.write(content.toByteArray(Charsets.UTF_8))
                    out.flush()
                }
                return Pair(targetUri, "Download/InnerCompass/$safeName")
            }
        }
        return Pair(null, "")
    }

    private fun saveBackupToDownloads(
        fileName: String,
        content: String,
        result: MethodChannel.Result,
    ) {
        val ctx = appContext ?: activity
        if (ctx == null || content.isEmpty()) {
            result.success("")
            return
        }
        try {
            val (_, displayPath) = writeMediaStoreDownload(ctx, fileName, content)
            if (displayPath.isNotEmpty()) {
                result.success(displayPath)
                return
            }
            val safeName = fileName.replace(Regex("[^A-Za-z0-9._-]"), "_")
            val extDir = ctx.getExternalFilesDir("backups")
            if (extDir != null) {
                extDir.mkdirs()
                val f = File(extDir, safeName)
                f.writeText(content, Charsets.UTF_8)
                result.success(f.absolutePath)
                return
            }
            result.success("")
        } catch (_: Throwable) {
            result.success("")
        }
    }

    private fun shareBackupFile(
        fileName: String,
        content: String,
        chooserTitle: String,
        result: MethodChannel.Result,
    ) {
        val act = activity
        val ctx = act ?: appContext
        if (ctx == null || content.isEmpty()) {
            result.success(false)
            return
        }
        try {
            val (uri, _) = writeMediaStoreDownload(ctx, fileName, content)
            if (uri == null || act == null) {
                result.success(false)
                return
            }
            act.runOnUiThread {
                try {
                    val shareIntent = Intent(Intent.ACTION_SEND).apply {
                        type = "application/json"
                        putExtra(Intent.EXTRA_STREAM, uri)
                        putExtra(Intent.EXTRA_SUBJECT, fileName)
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    val chooser = Intent.createChooser(shareIntent, chooserTitle)
                    act.startActivity(chooser)
                    result.success(true)
                } catch (_: Throwable) {
                    result.success(false)
                }
            }
        } catch (_: Throwable) {
            result.success(false)
        }
    }

    private fun requestNotificationPermission(result: MethodChannel.Result) {
        val ctx = activity ?: appContext
        if (ctx == null) {
            result.success(false)
            return
        }
        ReminderScheduler.ensureChannels(ctx)
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            result.success(true)
            return
        }
        val perm = "android.permission.POST_NOTIFICATIONS"
        if (ctx.checkSelfPermission(perm) == PackageManager.PERMISSION_GRANTED) {
            result.success(true)
            return
        }
        val act = activity
        if (act == null) {
            result.success(false)
            return
        }
        pendingNotifPermResult?.success(false)
        pendingNotifPermResult = result
        act.runOnUiThread {
            try {
                act.requestPermissions(arrayOf(perm), REQ_POST_NOTIFICATIONS)
            } catch (_: Throwable) {
                pendingNotifPermResult?.success(false)
                pendingNotifPermResult = null
            }
        }
    }
}

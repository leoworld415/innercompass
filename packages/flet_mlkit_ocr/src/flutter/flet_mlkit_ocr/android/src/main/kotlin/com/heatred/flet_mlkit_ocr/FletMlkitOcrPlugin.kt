package com.heatred.flet_mlkit_ocr

import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import io.flutter.embedding.engine.plugins.FlutterPlugin
import io.flutter.embedding.engine.plugins.activity.ActivityAware
import io.flutter.embedding.engine.plugins.activity.ActivityPluginBinding
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import io.flutter.plugin.common.PluginRegistry

/**
 * Native Android MethodChannel router for InnerCompass.
 * Delegates implementation cleanly to BiometricHelper, BackupStorageHelper, and ReminderScheduler
 * while preserving the existing package name & BroadcastReceiver classes for seamless upgrades.
 */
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
        channel = MethodChannel(binding.binaryMessenger, "com.heatred.innercompass/native")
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
            "canBiometric" -> result.success(BiometricHelper.canStrongBiometric(activity, appContext))
            "authenticateBiometric" -> {
                val title = call.argument<String>("title") ?: "Unlock InnerCompass"
                val subtitle = call.argument<String>("subtitle") ?: ""
                val cancelText = call.argument<String>("cancelText") ?: "Use PIN"
                BiometricHelper.authenticateBiometric(activity, appContext, title, subtitle, cancelText, result)
            }
            "setPrivacyScreen" -> {
                val enabled = call.argument<Boolean>("enabled") ?: false
                BiometricHelper.setPrivacyScreen(activity, enabled, result)
            }
            "saveBackupToDownloads" -> {
                val fileName = call.argument<String>("fileName") ?: "inner_compass_auto_latest.json"
                val content = call.argument<String>("content") ?: ""
                BackupStorageHelper.saveBackupToDownloads(appContext ?: activity, fileName, content, result)
            }
            "shareBackupFile" -> {
                val fileName = call.argument<String>("fileName") ?: "inner_compass_backup.json"
                val content = call.argument<String>("content") ?: ""
                val chooserTitle = call.argument<String>("chooserTitle") ?: "Share Backup to Google Drive"
                BackupStorageHelper.shareBackupFile(activity, appContext, fileName, content, chooserTitle, result)
            }
            "requestNotificationPermission" -> requestNotificationPermission(result)
            "syncDailyReminders" -> {
                val alarmsJson = call.argument<String>("alarmsJson") ?: "[]"
                val ctx = appContext ?: activity
                result.success(if (ctx == null) 0 else ReminderScheduler.syncAlarms(ctx, alarmsJson))
            }
            "showInstantNotification" -> {
                val ctx = appContext ?: activity
                val id = call.argument<Int>("id") ?: 9901
                val channelId = call.argument<String>("channel") ?: ReminderScheduler.CHANNEL_MEDS
                val title = call.argument<String>("title") ?: "InnerCompass"
                val body = call.argument<String>("body") ?: ""
                result.success(
                    if (ctx == null) false
                    else ReminderScheduler.showNotification(ctx, id, channelId, title, body)
                )
            }
            else -> result.notImplemented()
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

package com.heatred.flet_mlkit_ocr

import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import org.json.JSONArray
import java.util.Calendar

object ReminderScheduler {
    private const val PREFS_NAME = "innercompass_reminders_v1"
    private const val KEY_ALARMS_JSON = "alarms_json"
    private const val KEY_ACTIVE_IDS = "active_ids"

    const val CHANNEL_MEDS = "innercompass_meds"
    const val CHANNEL_MOOD = "innercompass_mood"

    const val EXTRA_ID = "ic_id"
    const val EXTRA_HOUR = "ic_hour"
    const val EXTRA_MINUTE = "ic_minute"
    const val EXTRA_CHANNEL = "ic_channel"
    const val EXTRA_TITLE = "ic_title"
    const val EXTRA_BODY = "ic_body"

    fun ensureChannels(ctx: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return

        val medChannel = NotificationChannel(
            CHANNEL_MEDS,
            "Medication Reminders / 食藥提醒",
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "Proactive daily medication dose reminders"
            enableVibration(true)
            setShowBadge(true)
        }
        val moodChannel = NotificationChannel(
            CHANNEL_MOOD,
            "Mood Check-in / 心情日誌提醒",
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "Gentle daily reminders to log your mood & sleep"
            enableVibration(true)
            setShowBadge(true)
        }
        nm.createNotificationChannel(medChannel)
        nm.createNotificationChannel(moodChannel)
    }

    fun showNotification(
        ctx: Context,
        id: Int,
        channelId: String,
        title: String,
        body: String,
    ): Boolean {
        return try {
            ensureChannels(ctx)
            val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
                ?: return false
            val targetChannel = if (channelId == CHANNEL_MOOD) CHANNEL_MOOD else CHANNEL_MEDS

            val launchIntent = ctx.packageManager.getLaunchIntentForPackage(ctx.packageName)?.apply {
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP
            }
            val contentPi = if (launchIntent != null) {
                PendingIntent.getActivity(
                    ctx,
                    id,
                    launchIntent,
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
                )
            } else null

            val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                Notification.Builder(ctx, targetChannel)
            } else {
                @Suppress("DEPRECATION")
                Notification.Builder(ctx)
                    .setPriority(Notification.PRIORITY_HIGH)
                    .setDefaults(Notification.DEFAULT_ALL)
            }

            val iconRes = if (ctx.applicationInfo.icon != 0) {
                ctx.applicationInfo.icon
            } else {
                android.R.drawable.ic_popup_reminder
            }

            builder
                .setSmallIcon(iconRes)
                .setContentTitle(title)
                .setContentText(body)
                .setStyle(Notification.BigTextStyle().bigText(body))
                .setAutoCancel(true)
                .setCategory(Notification.CATEGORY_REMINDER)
                .setVisibility(Notification.VISIBILITY_PRIVATE)
            if (contentPi != null) {
                builder.setContentIntent(contentPi)
            }

            nm.notify(id, builder.build())
            true
        } catch (_: Throwable) {
            false
        }
    }

    private fun buildAlarmPendingIntent(
        ctx: Context,
        id: Int,
        hour: Int,
        minute: Int,
        channel: String,
        title: String,
        body: String,
    ): PendingIntent {
        val intent = Intent(ctx, ReminderReceiver::class.java).apply {
            putExtra(EXTRA_ID, id)
            putExtra(EXTRA_HOUR, hour)
            putExtra(EXTRA_MINUTE, minute)
            putExtra(EXTRA_CHANNEL, channel)
            putExtra(EXTRA_TITLE, title)
            putExtra(EXTRA_BODY, body)
        }
        return PendingIntent.getBroadcast(
            ctx,
            id,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
    }

    private fun cancelAlarmById(ctx: Context, id: Int) {
        val am = ctx.getSystemService(Context.ALARM_SERVICE) as? AlarmManager ?: return
        val intent = Intent(ctx, ReminderReceiver::class.java)
        val pi = PendingIntent.getBroadcast(
            ctx,
            id,
            intent,
            PendingIntent.FLAG_NO_CREATE or PendingIntent.FLAG_IMMUTABLE,
        )
        if (pi != null) {
            am.cancel(pi)
            pi.cancel()
        }
    }

    fun scheduleSingleAlarm(
        ctx: Context,
        id: Int,
        hour: Int,
        minute: Int,
        channel: String,
        title: String,
        body: String,
        forceTomorrow: Boolean = false,
    ) {
        val am = ctx.getSystemService(Context.ALARM_SERVICE) as? AlarmManager ?: return
        val cal = Calendar.getInstance().apply {
            set(Calendar.HOUR_OF_DAY, hour)
            set(Calendar.MINUTE, minute)
            set(Calendar.SECOND, 0)
            set(Calendar.MILLISECOND, 0)
        }
        val nowMs = System.currentTimeMillis()
        if (forceTomorrow || cal.timeInMillis <= nowMs + 5_000L) {
            cal.add(Calendar.DAY_OF_YEAR, 1)
        }

        val pi = buildAlarmPendingIntent(ctx, id, hour, minute, channel, title, body)
        val triggerMs = cal.timeInMillis
        try {
            val canExact = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                am.canScheduleExactAlarms()
            } else {
                true
            }
            if (canExact) {
                am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerMs, pi)
            } else {
                am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerMs, pi)
            }
        } catch (_: SecurityException) {
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerMs, pi)
        } catch (_: Throwable) {
            // Swallow unexpected OEM alarm quirks safely
        }
    }

    fun syncAlarms(ctx: Context, alarmsJson: String): Int {
        ensureChannels(ctx)
        val prefs = ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

        // Cancel all previously scheduled alarms first so muted/deleted items never fire
        val oldIds = prefs.getStringSet(KEY_ACTIVE_IDS, emptySet()) ?: emptySet()
        for (rawId in oldIds) {
            rawId.toIntOrNull()?.let { cancelAlarmById(ctx, it) }
        }

        val newIds = mutableSetOf<String>()
        var count = 0
        try {
            val arr = JSONArray(alarmsJson)
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                val id = obj.optInt("id", 0)
                val hour = obj.optInt("hour", -1)
                val minute = obj.optInt("minute", -1)
                val channel = obj.optString("channel", CHANNEL_MEDS)
                val title = obj.optString("title", "InnerCompass")
                val body = obj.optString("body", "")
                if (id <= 0 || hour !in 0..23 || minute !in 0..59) continue
                scheduleSingleAlarm(ctx, id, hour, minute, channel, title, body, forceTomorrow = false)
                newIds.add(id.toString())
                count += 1
            }
        } catch (_: Throwable) {
            // Keep preferences clean if malformed
        }

        prefs.edit()
            .putString(KEY_ALARMS_JSON, alarmsJson)
            .putStringSet(KEY_ACTIVE_IDS, newIds)
            .apply()
        return count
    }

    fun rescheduleAllFromPrefs(ctx: Context) {
        val prefs = ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val saved = prefs.getString(KEY_ALARMS_JSON, null) ?: return
        syncAlarms(ctx, saved)
    }
}

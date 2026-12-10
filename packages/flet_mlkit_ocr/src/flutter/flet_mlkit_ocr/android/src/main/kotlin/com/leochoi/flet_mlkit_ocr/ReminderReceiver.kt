package com.leochoi.flet_mlkit_ocr

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getIntExtra(ReminderScheduler.EXTRA_ID, 0)
        val hour = intent.getIntExtra(ReminderScheduler.EXTRA_HOUR, -1)
        val minute = intent.getIntExtra(ReminderScheduler.EXTRA_MINUTE, -1)
        val channel = intent.getStringExtra(ReminderScheduler.EXTRA_CHANNEL) ?: ReminderScheduler.CHANNEL_MEDS
        val title = intent.getStringExtra(ReminderScheduler.EXTRA_TITLE) ?: "InnerCompass"
        val body = intent.getStringExtra(ReminderScheduler.EXTRA_BODY) ?: ""
        if (id <= 0) return

        ReminderScheduler.showNotification(context, id, channel, title, body)
        if (hour in 0..23 && minute in 0..59) {
            ReminderScheduler.scheduleSingleAlarm(
                context,
                id,
                hour,
                minute,
                channel,
                title,
                body,
                forceTomorrow = true,
            )
        }
    }
}

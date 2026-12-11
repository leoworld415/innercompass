package com.heatred.flet_mlkit_ocr

import android.app.Activity
import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import io.flutter.plugin.common.MethodChannel
import java.io.File

/**
 * Android Scoped-Storage MediaStore.Downloads writer & system Share-sheet helper
 * for encrypted auto-backups and 1-tap Share to Google Drive.
 */
object BackupStorageHelper {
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
                    ContentUris.withAppendedId(collection, id)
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

    fun saveBackupToDownloads(
        ctx: Context?,
        fileName: String,
        content: String,
        result: MethodChannel.Result,
    ) {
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

    fun shareBackupFile(
        activity: Activity?,
        appContext: Context?,
        fileName: String,
        content: String,
        chooserTitle: String,
        result: MethodChannel.Result,
    ) {
        val ctx = activity ?: appContext
        if (ctx == null || content.isEmpty()) {
            result.success(false)
            return
        }
        try {
            val (uri, _) = writeMediaStoreDownload(ctx, fileName, content)
            if (uri == null || activity == null) {
                result.success(false)
                return
            }
            activity.runOnUiThread {
                try {
                    val shareIntent = Intent(Intent.ACTION_SEND).apply {
                        type = "application/json"
                        putExtra(Intent.EXTRA_STREAM, uri)
                        putExtra(Intent.EXTRA_SUBJECT, fileName)
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    val chooser = Intent.createChooser(shareIntent, chooserTitle)
                    activity.startActivity(chooser)
                    result.success(true)
                } catch (_: Throwable) {
                    result.success(false)
                }
            }
        } catch (_: Throwable) {
            result.success(false)
        }
    }
}

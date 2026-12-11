import 'dart:convert';
import 'dart:io';

import 'package:flet/flet.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:google_mlkit_text_recognition/google_mlkit_text_recognition.dart';

class MlKitOcrService extends FletService {
  static const MethodChannel _nativeChannel =
      MethodChannel('com.heatred.innercompass/native');

  MlKitOcrService({required super.control});

  @override
  void init() {
    super.init();
    control.addInvokeMethodListener(_invokeMethod);
  }

  Future<dynamic> _invokeMethod(String name, dynamic args) async {
    switch (name) {
      case "recognize_file":
        final path = (args?["file_path"] ?? "").toString();
        final scriptName = (args?["script"] ?? "chinese").toString().toLowerCase();
        if (path.isEmpty) {
          return "";
        }
        return _recognizeFile(path, scriptName);
      case "recognize_bytes":
        final b64 = (args?["image_base64"] ?? "").toString();
        final scriptName = (args?["script"] ?? "chinese").toString().toLowerCase();
        if (b64.isEmpty) {
          return "";
        }
        return _recognizeBytes(b64, scriptName);
      case "can_biometric":
        if (!Platform.isAndroid && !Platform.isIOS) {
          return false;
        }
        try {
          final ok = await _nativeChannel.invokeMethod<bool>("canBiometric");
          return ok ?? false;
        } catch (e) {
          debugPrint("can_biometric error: $e");
          return false;
        }
      case "authenticate_biometric":
        if (!Platform.isAndroid && !Platform.isIOS) {
          return {"ok": false, "reason": "unavailable", "message": ""};
        }
        try {
          final res = await _nativeChannel.invokeMethod<dynamic>(
            "authenticateBiometric",
            {
              "title": (args?["title"] ?? "Unlock InnerCompass").toString(),
              "subtitle": (args?["subtitle"] ?? "").toString(),
              "cancelText": (args?["cancel_text"] ?? "Use PIN").toString(),
            },
          );
          if (res is Map) {
            return Map<String, dynamic>.from(res);
          }
          return {"ok": false, "reason": "error", "message": ""};
        } catch (e) {
          debugPrint("authenticate_biometric error: $e");
          return {"ok": false, "reason": "error", "message": e.toString()};
        }
      case "set_privacy_screen":
        if (!Platform.isAndroid && !Platform.isIOS) {
          return false;
        }
        try {
          final ok = await _nativeChannel.invokeMethod<bool>(
            "setPrivacyScreen",
            {"enabled": args?["enabled"] == true},
          );
          return ok ?? false;
        } catch (e) {
          debugPrint("set_privacy_screen error: $e");
          return false;
        }
      case "save_backup_to_downloads":
        if (!Platform.isAndroid && !Platform.isIOS) {
          return "";
        }
        try {
          final savedPath = await _nativeChannel.invokeMethod<String>(
            "saveBackupToDownloads",
            {
              "fileName": (args?["file_name"] ?? "inner_compass_auto_latest.json").toString(),
              "content": (args?["content"] ?? "").toString(),
            },
          );
          return savedPath ?? "";
        } catch (e) {
          debugPrint("save_backup_to_downloads error: $e");
          return "";
        }
      case "share_backup_file":
        if (!Platform.isAndroid && !Platform.isIOS) {
          return false;
        }
        try {
          final ok = await _nativeChannel.invokeMethod<bool>(
            "shareBackupFile",
            {
              "fileName": (args?["file_name"] ?? "inner_compass_backup.json").toString(),
              "content": (args?["content"] ?? "").toString(),
              "chooserTitle": (args?["chooser_title"] ?? "Share Backup to Google Drive").toString(),
            },
          );
          return ok ?? false;
        } catch (e) {
          debugPrint("share_backup_file error: $e");
          return false;
        }
      case "request_notification_permission":
        if (!Platform.isAndroid && !Platform.isIOS) {
          return false;
        }
        try {
          final ok = await _nativeChannel.invokeMethod<bool>("requestNotificationPermission");
          return ok ?? false;
        } catch (e) {
          debugPrint("request_notification_permission error: $e");
          return false;
        }
      case "sync_daily_reminders":
        if (!Platform.isAndroid && !Platform.isIOS) {
          return 0;
        }
        try {
          final cnt = await _nativeChannel.invokeMethod<int>(
            "syncDailyReminders",
            {"alarmsJson": (args?["alarms_json"] ?? "[]").toString()},
          );
          return cnt ?? 0;
        } catch (e) {
          debugPrint("sync_daily_reminders error: $e");
          return 0;
        }
      case "show_instant_notification":
        if (!Platform.isAndroid && !Platform.isIOS) {
          return false;
        }
        try {
          final ok = await _nativeChannel.invokeMethod<bool>(
            "showInstantNotification",
            {
              "id": args?["id"] ?? 9901,
              "channel": (args?["channel"] ?? "innercompass_meds").toString(),
              "title": (args?["title"] ?? "InnerCompass").toString(),
              "body": (args?["body"] ?? "").toString(),
            },
          );
          return ok ?? false;
        } catch (e) {
          debugPrint("show_instant_notification error: $e");
          return false;
        }
      default:
        throw Exception("Unknown MlKitOcr method: $name");
    }
  }

  Future<String> _runRecognizer(String filePath, String scriptName) async {
    if (!Platform.isAndroid && !Platform.isIOS) {
      throw UnsupportedError("On-device ML Kit OCR is supported on Android and iOS.");
    }
    final script = scriptName == "latin"
        ? TextRecognitionScript.latin
        : TextRecognitionScript.chinese;
    final recognizer = TextRecognizer(script: script);
    try {
      final inputImage = InputImage.fromFilePath(filePath);
      final recognized = await recognizer.processImage(inputImage);

      // Sort all recognized lines strictly top-to-bottom (then left-to-right)
      // with resolution-independent vertical tolerance so QHD+ screenshots keep
      // HA Go drug names and their Chinese instructions in reading order.
      final lines = <TextLine>[];
      for (final block in recognized.blocks) {
        lines.addAll(block.lines);
      }
      if (lines.isEmpty) {
        return recognized.text;
      }
      lines.sort((a, b) {
        final minH = a.boundingBox.height < b.boundingBox.height
            ? a.boundingBox.height
            : b.boundingBox.height;
        final rowTol = minH * 0.5 > 14.0 ? minH * 0.5 : 14.0;
        final cyDiff = a.boundingBox.center.dy - b.boundingBox.center.dy;
        if (cyDiff.abs() > rowTol) {
          return cyDiff < 0 ? -1 : 1;
        }
        return a.boundingBox.left.compareTo(b.boundingBox.left);
      });
      return lines.map((l) => l.text.trim()).where((s) => s.isNotEmpty).join("\n");
    } catch (e) {
      debugPrint("MlKitOcrService error: $e");
      rethrow;
    } finally {
      await recognizer.close();
    }
  }

  Future<String> _recognizeFile(String filePath, String scriptName) async {
    return _runRecognizer(filePath, scriptName);
  }

  Future<String> _recognizeBytes(String b64, String scriptName) async {
    if (!Platform.isAndroid && !Platform.isIOS) {
      throw UnsupportedError("On-device ML Kit OCR is supported on Android and iOS.");
    }
    final bytes = base64Decode(b64);
    final isPng = bytes.length >= 4 &&
        bytes[0] == 0x89 &&
        bytes[1] == 0x50 &&
        bytes[2] == 0x4E &&
        bytes[3] == 0x47;
    final ext = isPng ? "png" : "jpg";
    final tempFile = File(
      "${Directory.systemTemp.path}/ic_ocr_${DateTime.now().microsecondsSinceEpoch}.$ext",
    );
    try {
      await tempFile.writeAsBytes(bytes, flush: true);
      return await _runRecognizer(tempFile.path, scriptName);
    } finally {
      try {
        if (await tempFile.exists()) {
          await tempFile.delete();
        }
      } catch (_) {}
    }
  }

  @override
  void dispose() {
    control.removeInvokeMethodListener(_invokeMethod);
    super.dispose();
  }
}

import 'dart:convert';
import 'dart:io';

import 'package:flet/flet.dart';
import 'package:flutter/foundation.dart';
import 'package:google_mlkit_text_recognition/google_mlkit_text_recognition.dart';

class MlKitOcrService extends FletService {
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

package com.leochoi.flet_mlkit_ocr

import io.flutter.embedding.engine.plugins.FlutterPlugin

class FletMlkitOcrPlugin : FlutterPlugin {
    override fun onAttachedToEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        // ML Kit Chinese text recognition model is registered via Gradle dependency.
    }

    override fun onDetachedFromEngine(binding: FlutterPlugin.FlutterPluginBinding) {}
}

import 'package:flet/flet.dart';

import 'mlkit_ocr_service.dart';

class Extension extends FletExtension {
  @override
  FletService? createService(Control control) {
    switch (control.type) {
      case "MlKitOcr":
        return MlKitOcrService(control: control);
      default:
        return null;
    }
  }
}

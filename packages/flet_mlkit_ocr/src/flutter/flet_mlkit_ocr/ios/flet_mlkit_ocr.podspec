Pod::Spec.new do |s|
  s.name             = 'flet_mlkit_ocr'
  s.version          = '0.1.0'
  s.summary          = 'On-device OCR, Biometrics, Privacy Screen, Backup Share & Local Reminders for InnerCompass.'
  s.description      = <<-DESC
    Native iOS bridge for InnerCompass providing Face ID / Touch ID authentication,
    App Switcher privacy blur veil, Files app backup storage & Share Sheet, and
    UNUserNotificationCenter daily medication & mood reminders alongside ML Kit OCR.
  DESC
  s.homepage         = 'https://github.com/leoworld415/innercompass'
  s.license          = { :type => 'MIT' }
  s.author           = { 'Leo Choi' => 'leoworld415@gmail.com' }
  s.source           = { :path => '.' }
  s.source_files     = 'Classes/**/*'
  s.dependency 'Flutter'
  s.platform         = :ios, '15.5'
  s.swift_version    = '5.0'
  s.pod_target_xcconfig = {
    'DEFINES_MODULE' => 'YES',
    'EXCLUDED_ARCHS[sdk=iphonesimulator*]' => 'i386'
  }
end

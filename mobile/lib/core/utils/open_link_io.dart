import 'package:flutter/services.dart';

const _channel = MethodChannel('ar_society/links');

/// Asks MainActivity to hand the address to the browser. False when that is not possible.
Future<bool> launchExternal(String url) async {
  try {
    return await _channel.invokeMethod<bool>('open', url) ?? false;
  } on PlatformException {
    return false;
  } on MissingPluginException {
    return false;
  }
}

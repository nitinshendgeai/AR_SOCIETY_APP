import 'package:web/web.dart' as web;

Future<bool> launchExternal(String url) async {
  web.window.open(url, '_blank', 'noopener');
  return true;
}

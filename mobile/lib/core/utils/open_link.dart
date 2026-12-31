import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'open_link_io.dart' if (dart.library.js_interop) 'open_link_web.dart';

/// The public pages Google Play requires the app to link to (served from mobile/web/).
const privacyPolicyUrl = 'https://society.duxos.in/privacy.html';
const deleteAccountUrl = 'https://society.duxos.in/delete-account.html';

/// Opens [url] in the phone's browser (a new tab on the web). If nothing can open it, the address is copied and
/// shown so the person can still reach the page.
Future<void> openLink(BuildContext context, String url) async {
  final messenger = ScaffoldMessenger.maybeOf(context);
  if (await launchExternal(url)) return;
  await Clipboard.setData(ClipboardData(text: url));
  messenger?.showSnackBar(SnackBar(content: Text(url)));
}

import 'package:flutter/material.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/shared/utils/csv_file.dart';

/// "Check passwords" (admin): which logins still use the default password, and who has not changed theirs yet.
Future<void> checkPasswords(BuildContext context) async {
  final password = await showDialog<String>(context: context, builder: (_) => const _Ask());
  if (password == null || !context.mounted) return;
  await showDialog<void>(context: context, builder: (_) => _Result(password: password));
}

class _Ask extends StatefulWidget {
  const _Ask();

  @override
  State<_Ask> createState() => _AskState();
}

class _AskState extends State<_Ask> {
  final _password = TextEditingController();

  @override
  void dispose() {
    _password.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: const Text('Check passwords'),
        content: SizedBox(
          width: 420,
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Text(
              'Type the default password you gave out to see which logins still use it. Leave it empty to only see who '
              'has not changed theirs. Passwords cannot be read, and what you type is not saved.',
              style: TextStyle(fontSize: 13, height: 1.4),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('check-password-field'),
              controller: _password,
              autofocus: true,
              decoration: const InputDecoration(labelText: 'Default password (optional)'),
            ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(context, _password.text), child: const Text('Check')),
        ],
      );
}

const _stateText = {
  'never_signed_in': 'Never signed in',
  'must_change': 'Must still change the password',
  'own_password': 'Has set their own password',
};

class _Result extends StatefulWidget {
  final String password;
  const _Result({required this.password});

  @override
  State<_Result> createState() => _ResultState();
}

class _ResultState extends State<_Result> {
  final List<Map> _people = [];
  int _total = 0;
  bool _done = false;
  String? _error;

  bool get _tested => widget.password.isNotEmpty;

  @override
  void initState() {
    super.initState();
    _go();
  }

  Future<void> _go() async {
    try {
      int? offset = 0;
      while (offset != null && mounted) {
        final reply = Map<String, dynamic>.from((await ApiClient.instance.post('/users/password-check',
                data: {if (_tested) 'password': widget.password, 'offset': offset}))
            .data as Map);
        _total = reply['total'] as int;
        _people.addAll((reply['people'] as List).cast<Map>());
        offset = reply['next_offset'] as int?;
        if (mounted) setState(() {});
      }
    } catch (e) {
      _error = friendlyErrorMessage(e);
    }
    if (mounted) setState(() => _done = true);
  }

  Future<void> _download() async {
    String cell(Object? v) => '"${'${v ?? ''}'.replaceAll('"', '""')}"';
    final csv = [
      'Name,Mobile,Email,Role,Status,Uses the default password',
      for (final p in _people)
        [
          cell(p['name']),
          cell(p['mobile']),
          cell(p['email']),
          cell((p['roles'] as List).join(' / ')),
          cell(_stateText[p['state']]),
          cell(_tested ? (p['matches'] == true ? 'Yes' : 'No') : 'Not checked'),
        ].join(','),
    ].join('\n');
    await saveCsvFile(csv, 'password_check.csv');
  }

  @override
  Widget build(BuildContext context) {
    final same = _people.where((p) => p['matches'] == true).length;
    final pending = _people.where((p) => p['state'] != 'own_password').length;
    final listed = _people.where((p) => p['matches'] == true || p['state'] != 'own_password').toList();
    return AlertDialog(
      title: const Text('Password check'),
      content: SizedBox(
        width: 420,
        height: 420,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (!_done) ...[
            LinearProgressIndicator(value: _total == 0 ? null : _people.length / _total),
            const SizedBox(height: 8),
            Text('Checked ${_people.length} of $_total…'),
          ],
          if (_error != null)
            Text('Stopped before the end: $_error', style: TextStyle(color: AppTheme.error)),
          if (_done) ...[
            if (_tested)
              Text('$same of ${_people.length} logins still use this password.',
                  style: const TextStyle(fontWeight: FontWeight.w700)),
            Text('$pending of ${_people.length} have not changed their first password.'),
            const SizedBox(height: 8),
            Expanded(
              child: ListView.builder(
                itemCount: listed.length,
                itemBuilder: (_, i) {
                  final p = listed[i];
                  return ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    title: Text('${p['name']} · ${p['mobile'] ?? p['email'] ?? ''}'),
                    subtitle: Text([
                      (p['roles'] as List).join(', '),
                      _stateText[p['state']] ?? '',
                      if (p['matches'] == true) 'uses the default password',
                    ].join(' · ')),
                  );
                },
              ),
            ),
          ],
        ]),
      ),
      actions: [
        if (_done && _people.isNotEmpty) TextButton(onPressed: _download, child: const Text('Download list')),
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close')),
      ],
    );
  }
}

import 'package:flutter/material.dart';
import 'package:ar_society_app/core/api/api_client.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/shared/utils/csv_file.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

/// "Create missing logins": shows what would be done, does it after a yes, then offers the new logins and their
/// temporary passwords as a spreadsheet. The passwords exist only in the server's replies, so they are kept on screen
/// until the admin closes it.
Future<void> createMissingLogins(BuildContext context) async {
  try {
    final plan = await _run(dryRun: true);
    if (!context.mounted) return;
    final create = _rows(plan, 'create'), link = _rows(plan, 'link'), skipped = _rows(plan, 'skipped');
    if (create.isEmpty && link.isEmpty && skipped.isEmpty) {
      AppToast.success(context, 'Every resident with a mobile number already has a login');
      return;
    }
    final canRun = create.isNotEmpty || link.isNotEmpty;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Create missing logins'),
        content: _Body(children: [
          Text('${_count(create.length, 'new login')} will be created and '
              '${_count(link.length, 'resident')} linked to a login they already have.'),
          const SizedBox(height: 8),
          const Text('Residents without a mobile number are not included.'),
          ..._skipped(skipped),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(canRun ? 'Cancel' : 'Close')),
          if (canRun) FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Create')),
        ],
      ),
    );
    if (ok != true || !context.mounted) return;
    await showDialog<void>(context: context, barrierDismissible: false, builder: (_) => const _Running());
  } catch (e) {
    if (context.mounted) showErrorToast(context, e);
  }
}

Future<Map<String, dynamic>> _run({required bool dryRun}) async => Map<String, dynamic>.from((await ApiClient.instance
        .post('/residents/login-status/create-logins', data: {'dry_run': dryRun})).data as Map);

List<Map> _rows(Map<String, dynamic> reply, String key) => (reply[key] as List).cast<Map>();

String _count(int n, String what) => '$n $what${n == 1 ? '' : 's'}';

List<Widget> _skipped(List<Map> skipped) => [
      if (skipped.isNotEmpty) ...[
        const SizedBox(height: 12),
        Text('Left for you to check (${skipped.length}):',
            style: TextStyle(fontWeight: FontWeight.w700, color: AppTheme.warning)),
        for (final s in skipped)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text('${s['name']} · ${s['flat']} · ${s['mobile']}\n${s['reason']}',
                style: const TextStyle(fontSize: 12)),
          ),
      ],
    ];

class _Body extends StatelessWidget {
  final List<Widget> children;
  const _Body({required this.children});

  @override
  Widget build(BuildContext context) => SizedBox(
        width: 420,
        child: SingleChildScrollView(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: children)),
      );
}

/// Asks the server batch after batch, then shows the result.
class _Running extends StatefulWidget {
  const _Running();

  @override
  State<_Running> createState() => _RunningState();
}

class _RunningState extends State<_Running> {
  final List<Map> _made = [];
  int _linked = 0;
  bool _done = false;
  bool _downloaded = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _go();
  }

  Future<void> _go() async {
    try {
      while (true) {
        final reply = await _run(dryRun: false);
        final made = _rows(reply, 'create');
        _made.addAll(made);
        _linked += _rows(reply, 'link').length;
        if ((reply['remaining'] as int) == 0 || made.isEmpty) break;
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
      'Resident,Flat,Mobile (login),Temporary password',
      for (final p in _made)
        [cell(p['name']), cell(p['flat']), cell(p['mobile']), cell(p['password'])].join(','),
    ].join('\n');
    if (await saveCsvFile(csv, 'resident_logins.csv') && mounted) setState(() => _downloaded = true);
  }

  @override
  Widget build(BuildContext context) => PopScope(
        canPop: false,
        child: AlertDialog(
          title: Text(_done ? 'Logins created' : 'Creating logins…'),
          content: _Body(children: [
            if (!_done) const LinearProgressIndicator(),
            const SizedBox(height: 8),
            Text('${_count(_made.length, 'new login')} created, ${_count(_linked, 'resident')} linked.'),
            if (_error != null) ...[
              const SizedBox(height: 8),
              Text('Stopped: $_error\nRun it again to finish. If a reply was lost, set a starting password for '
                  'those residents (the key icon).', style: TextStyle(color: AppTheme.error)),
            ],
            if (_done && _made.isNotEmpty) ...[
              const SizedBox(height: 12),
              Text(
                'Download the passwords now: they are not shown again. Each resident must change theirs at first '
                'sign-in. Keep the file private.',
                style: TextStyle(color: AppTheme.warning),
              ),
            ],
          ]),
          actions: [
            if (_done && _made.isNotEmpty)
              FilledButton(onPressed: _download, child: Text(_downloaded ? 'Download again' : 'Download passwords')),
            if (_done)
              TextButton(
                onPressed: () => Navigator.pop(context),
                child: Text(_made.isEmpty || _downloaded ? 'Close' : 'Close without downloading'),
              ),
          ],
        ),
      );
}

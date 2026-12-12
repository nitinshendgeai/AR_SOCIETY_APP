import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/features/staff/data/daily_checklist_api.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// For the manager: who has ticked which lines of a daily checklist on a day (today to start with).
class DailyChecklistReportScreen extends ConsumerStatefulWidget {
  final String templateId, name;
  const DailyChecklistReportScreen({super.key, required this.templateId, required this.name});

  @override
  ConsumerState<DailyChecklistReportScreen> createState() => _State();
}

class _State extends ConsumerState<DailyChecklistReportScreen> {
  late DateTime _day;

  @override
  void initState() {
    super.initState();
    final n = DateTime.now();
    _day = DateTime(n.year, n.month, n.day);
  }

  Future<void> _pick() async {
    final n = DateTime.now();
    final d = await showDatePicker(
        context: context, initialDate: _day, firstDate: DateTime(n.year - 2), lastDate: DateTime(n.year, n.month, n.day));
    if (d != null) setState(() => _day = d);
  }

  @override
  Widget build(BuildContext context) {
    final report = ref.watch(dailyReportProvider((id: widget.templateId, day: _day)));
    return AppPage(
      title: widget.name,
      body: ListView(padding: const EdgeInsets.all(16), children: [
        Row(children: [
          Expanded(
              child: Text('Who ticked it on ${DateFormat('EEE, d MMM y').format(_day)}',
                  style: const TextStyle(fontWeight: FontWeight.w700))),
          TextButton.icon(onPressed: _pick, icon: const Icon(Icons.calendar_today_rounded, size: 16), label: const Text('Change day')),
        ]),
        const SizedBox(height: 8),
        report.when(
          loading: () => const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
          error: (_, __) => const Padding(padding: EdgeInsets.all(16), child: Text("Couldn't load. Pull back and try again.")),
          data: (people) => people.isEmpty
              ? const Padding(
                  padding: EdgeInsets.all(16),
                  child: Text('Nobody holds the roles this checklist is for yet.'))
              : Column(children: [for (final p in people) _PersonCard(p)]),
        ),
      ]),
    );
  }
}

class _PersonCard extends StatelessWidget {
  final DailyPersonReport p;
  const _PersonCard(this.p);

  @override
  Widget build(BuildContext context) {
    final complete = p.total > 0 && p.doneCount == p.total;
    final color = complete ? AppTheme.success : (p.doneCount == 0 ? AppTheme.error : AppTheme.warning);
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: ExpansionTile(
        key: Key('person-${p.name}'),
        leading: Icon(complete ? Icons.check_circle_rounded : Icons.pending_rounded, color: color),
        title: Text(p.name, style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: Text('${p.roles.join(', ')} · ${p.doneCount} of ${p.total} done'),
        children: [
          for (final i in p.items)
            ListTile(
              dense: true,
              leading: Icon(i.done ? Icons.check_box_rounded : Icons.check_box_outline_blank_rounded,
                  size: 18, color: i.done ? AppTheme.success : AppTheme.textSecondary),
              title: Text(i.title),
              trailing: i.tickedAt == null
                  ? null
                  : Text(DateFormat('h:mm a').format(i.tickedAt!.toLocal()), style: const TextStyle(fontSize: 12)),
            ),
        ],
      ),
    );
  }
}

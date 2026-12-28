import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/theme/design_tokens.dart';
import 'package:ar_society_app/features/governance/data/governance_api.dart';
import 'package:ar_society_app/features/governance/presentation/screens/documents_screen.dart'
    show downloadSocietyDoc, openSocietyDoc;
import 'package:ar_society_app/shared/widgets/premium.dart';

/// The newest "Minutes" file in the society's documents, on the resident's home screen with Open and Download.
/// The office uploads it on the Documents screen; committee-only files are never sent to a resident by the server.
class LatestMinutesCard extends ConsumerWidget {
  final String societyId;
  const LatestMinutesCard({super.key, required this.societyId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final docs = ref.watch(documentsProvider(societyId));
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(AppSpacing.l),
      decoration: BoxDecoration(
        color: AppTheme.cardBg,
        borderRadius: BorderRadius.circular(AppTheme.radiusXl),
        boxShadow: AppTheme.cardShadow,
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          AccentBadge(icon: Icons.description_rounded, accent: kAccents[1], size: 36),
          const SizedBox(width: 10),
          Expanded(
            child: Text(context.tr('Latest minutes of meeting'),
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppTheme.textSecondary)),
          ),
        ]),
        const SizedBox(height: AppSpacing.s),
        docs.when(
          loading: () => const Padding(
              padding: EdgeInsets.symmetric(vertical: AppSpacing.s), child: LinearProgressIndicator()),
          error: (_, __) => Row(children: [
            Expanded(child: Text(context.tr('Could not load the minutes'))),
            TextButton(
              onPressed: () => ref.invalidate(documentsProvider(societyId)),
              child: Text(context.tr('Retry')),
            ),
          ]),
          // The server lists newest first.
          data: (all) => _body(context, ref, all.where((d) => d.category == 'minutes').firstOrNull),
        ),
      ]),
    );
  }

  Widget _body(BuildContext context, WidgetRef ref, SocietyDoc? d) {
    final all = TextButton(
      onPressed: () => context.push(AppRoutes.documents),
      child: Text(context.tr('All documents')),
    );
    if (d == null) {
      return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(context.tr('No minutes have been uploaded yet'),
            style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
        all,
      ]);
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(d.title, style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: AppTheme.textPrimary)),
      if (d.createdAt != null)
        Text(DateFormat('d MMM yyyy').format(d.createdAt!),
            style: TextStyle(fontSize: 13, color: AppTheme.textSecondary)),
      const SizedBox(height: AppSpacing.m),
      Wrap(spacing: 8, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
        FilledButton.icon(
          onPressed: () => openSocietyDoc(context, ref, d),
          icon: const Icon(Icons.open_in_new_rounded, size: 18),
          label: Text(context.tr('Open')),
        ),
        OutlinedButton.icon(
          onPressed: () => downloadSocietyDoc(context, ref, d),
          icon: const Icon(Icons.download_rounded, size: 18),
          label: Text(context.tr('Download')),
        ),
        all,
      ]),
    ]);
  }
}

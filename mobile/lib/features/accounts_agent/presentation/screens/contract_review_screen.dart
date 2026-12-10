import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:share_plus/share_plus.dart';
import 'package:ar_society_app/features/accounts_agent/data/contract_review_api.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/shared/utils/file_saver.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';
import 'package:ar_society_app/shared/widgets/app_widgets.dart';

Color _sevColour(String s) => switch (s) {
      'HIGH' => const Color(0xFFE53935),
      'MEDIUM' => const Color(0xFFF59E0B),
      _ => const Color(0xFF1E88E5),
    };

String _sevLabel(String s) => switch (s) {
      'HIGH' => 'High',
      'MEDIUM' => 'Medium',
      _ => 'Low',
    };

/// Upload a draft contract or any document: the app lists risky wording (quoted, with the page), missing protections and
/// blanks with suggested changes, and gives a PDF with the flagged passages highlighted. It is a checklist, not legal advice.
class ContractReviewScreen extends ConsumerStatefulWidget {
  const ContractReviewScreen({super.key});
  @override
  ConsumerState<ContractReviewScreen> createState() => _ContractReviewScreenState();
}

class _ContractReviewScreenState extends ConsumerState<ContractReviewScreen> {
  bool _busy = false;
  ContractReview? _open;

  Future<void> _upload() async {
    final pick = await FilePicker.platform
        .pickFiles(withData: true, type: FileType.custom, allowedExtensions: ['pdf', 'docx', 'doc', 'txt', 'png', 'jpg', 'jpeg']);
    final f = pick?.files.firstOrNull;
    if (f == null || f.bytes == null || !mounted) return;
    setState(() => _busy = true);
    try {
      final r = await ref.read(contractReviewApiProvider).upload(bytes: f.bytes!, fileName: f.name);
      ref.invalidate(contractReviewsProvider);
      if (mounted) setState(() => _open = r);
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pdf(ContractReview r, {required bool share}) async {
    setState(() => _busy = true);
    final name = 'Review-${r.title.replaceAll(RegExp(r'[^A-Za-z0-9]+'), '_')}.pdf';
    try {
      final bytes = await ref.read(contractReviewApiProvider).pdf(r.id);
      if (share) {
        await Share.shareXFiles([XFile.fromData(bytes, name: name, mimeType: 'application/pdf')],
            fileNameOverrides: [name], subject: 'Contract review — ${r.title}');
      } else if (await saveFileBytes(bytes, name, mimeType: 'application/pdf') && mounted) {
        AppToast.success(context, '$name downloaded');
      }
    } catch (e) {
      if (mounted) showErrorToast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final mayUpload = ref.watch(currentUserProvider)?.isAdminOrCommittee ?? false;
    final open = _open;
    return AppPage(
      title: 'Contract & document review',
      subtitle: 'Upload a draft contract or any document — get legal-terms points and a highlighted PDF',
      maxWidth: 900,
      floatingActionButton: mayUpload && open == null
          ? FloatingActionButton.extended(
              onPressed: _busy ? null : _upload, icon: const Icon(Icons.upload_file_rounded), label: const Text('Upload a document'))
          : null,
      body: _busy
          ? const Center(child: CircularProgressIndicator())
          : open != null
              ? _Detail(review: open, onBack: () => setState(() => _open = null), onPdf: (share) => _pdf(open, share: share))
              : _History(onOpen: (r) async {
                  setState(() => _busy = true);
                  try {
                    final full = await ref.read(contractReviewApiProvider).get(r.id);
                    if (mounted) setState(() => _open = full);
                  } catch (e) {
                    if (mounted) showErrorToast(context, e);
                  } finally {
                    if (mounted) setState(() => _busy = false);
                  }
                }),
    );
  }
}

class _History extends ConsumerWidget {
  final void Function(ContractReview) onOpen;
  const _History({required this.onOpen});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final list = ref.watch(contractReviewsProvider);
    return list.when(
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (e, _) => Center(child: Text('$e')),
      data: (rows) => ListView(padding: const EdgeInsets.all(16), children: [
        const Text(
            'Upload a draft contract (PDF, Word, text or a clear scan). The app reads it against a checklist for housing-society '
            'contracts, shows the exact wording it is worried about with the page number, lists protections that are missing, '
            'and suggests changes and clause wording. You can download a PDF with the passages highlighted.',
            style: TextStyle(fontSize: 13.5)),
        const SizedBox(height: 8),
        const Text('This is an automated checklist, not legal advice. Have your advocate confirm every point before signing.',
            style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600)),
        const SizedBox(height: 16),
        if (rows.isEmpty) const Text('No documents reviewed yet.'),
        for (final r in rows)
          Card(
            child: ListTile(
              title: Text(r.title),
              subtitle: Text('${r.fileName} · ${r.pageCount} page(s) · ${r.high} high, ${r.medium} medium, ${r.low} low'),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => onOpen(r),
            ),
          ),
      ]),
    );
  }
}

class _Detail extends StatelessWidget {
  final ContractReview review;
  final VoidCallback onBack;
  final void Function(bool share) onPdf;
  const _Detail({required this.review, required this.onBack, required this.onPdf});

  @override
  Widget build(BuildContext context) {
    final r = review;
    return ListView(padding: const EdgeInsets.all(16), children: [
      Row(children: [
        TextButton.icon(onPressed: onBack, icon: const Icon(Icons.arrow_back), label: const Text('All reviews')),
      ]),
      Text(r.title, style: Theme.of(context).textTheme.titleLarge),
      Text('${r.fileName} · ${r.pageCount} page(s)${r.kindLabel == null ? '' : ' · ${r.kindLabel}'}', style: const TextStyle(fontSize: 12.5)),
      const SizedBox(height: 10),
      Wrap(spacing: 8, runSpacing: 8, children: [
        FilledButton.icon(onPressed: () => onPdf(false), icon: const Icon(Icons.picture_as_pdf_outlined), label: const Text('Download highlighted PDF')),
        OutlinedButton.icon(onPressed: () => onPdf(true), icon: const Icon(Icons.share_outlined), label: const Text('Share')),
      ]),
      const SizedBox(height: 12),
      Wrap(spacing: 8, children: [
        Chip(label: Text('${r.total} points')),
        Chip(label: Text('${r.high} high'), backgroundColor: _sevColour('HIGH').withValues(alpha: 0.18)),
        Chip(label: Text('${r.medium} medium'), backgroundColor: _sevColour('MEDIUM').withValues(alpha: 0.18)),
        Chip(label: Text('${r.low} low'), backgroundColor: _sevColour('LOW').withValues(alpha: 0.18)),
      ]),
      const SizedBox(height: 8),
      Text(r.disclaimer, style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600)),
      for (final i in r.issues) Padding(padding: const EdgeInsets.only(top: 4), child: Text(i, style: const TextStyle(fontSize: 12.5))),
      if (r.aiNote != null) Padding(padding: const EdgeInsets.only(top: 4), child: Text(r.aiNote!, style: const TextStyle(fontSize: 12.5))),
      const SizedBox(height: 12),
      if (r.findings.isEmpty) const Text('The checklist raised no points. That does not mean the document is safe to sign.'),
      for (final f in r.findings) _FindingCard(f: f),
    ]);
  }
}

class _FindingCard extends StatelessWidget {
  final ContractFinding f;
  const _FindingCard({required this.f});

  @override
  Widget build(BuildContext context) {
    final colour = _sevColour(f.severity);
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
              decoration: BoxDecoration(color: colour.withValues(alpha: 0.18), borderRadius: BorderRadius.circular(6)),
              child: Text(_sevLabel(f.severity), style: TextStyle(color: colour, fontWeight: FontWeight.w700, fontSize: 12)),
            ),
            const SizedBox(width: 8),
            Expanded(child: Text('${f.no}. ${f.title}', style: const TextStyle(fontWeight: FontWeight.w700))),
          ]),
          const SizedBox(height: 4),
          Text('${f.kindLabel}${f.page == null ? '' : ' · page ${f.page}'}${f.source == 'ai' ? ' · AI reading' : ''}',
              style: const TextStyle(fontSize: 12)),
          if (f.quote != null) ...[
            const SizedBox(height: 8),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(8),
              decoration: BoxDecoration(color: colour.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(6)),
              child: Text(f.quote!, style: const TextStyle(fontSize: 13, fontStyle: FontStyle.italic)),
            ),
          ],
          const SizedBox(height: 8),
          Text(f.issue, style: const TextStyle(fontSize: 13.5)),
          const SizedBox(height: 6),
          Text('Suggested change: ${f.suggestion}', style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600)),
          if (f.suggestedWording != null) ...[
            const SizedBox(height: 6),
            SelectableText('Suggested wording: ${f.suggestedWording}', style: const TextStyle(fontSize: 13)),
          ],
          if (f.bylawRefs.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text('Related bye-laws: ${f.bylawRefs.map((b) => '${b['clause_ref'] ?? ''} ${b['heading'] ?? ''}'.trim()).take(3).join('; ')}',
                style: const TextStyle(fontSize: 12)),
          ],
        ]),
      ),
    );
  }
}

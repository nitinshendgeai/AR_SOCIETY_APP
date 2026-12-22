import 'package:dio/dio.dart';
import 'package:ar_society_app/core/api/api_client.dart';

/// The Accounts Agent assistant: bye-law questions with clause references, entries drafted for approval, and
/// notice / agenda drafts. The society is taken from the signed-in user by the server.
List<Map<String, dynamic>> _maps(Object? v) => [for (final x in (v as List? ?? const [])) (x as Map).cast<String, dynamic>()];

/// One bye-law clause the answer is based on.
class BylawSource {
  final String cite; // "C1"
  final String clauseRef;
  final String? heading;
  final int? page;
  final String source; // "Registered bye-laws" | "Bye-law amendment" | "Model bye-laws"
  final String documentTitle;
  final bool societySpecific;
  final bool verified; // document and clause both verified
  final bool cited;
  final String text;
  const BylawSource(this.cite, this.clauseRef, this.heading, this.page, this.source, this.documentTitle,
      this.societySpecific, this.verified, this.cited, this.text);
  factory BylawSource.fromJson(Map<String, dynamic> j) => BylawSource(
        j['cite'] as String? ?? '',
        j['clause_ref'] as String? ?? '',
        j['heading'] as String?,
        j['page'] as int?,
        j['source'] as String? ?? '',
        j['document_title'] as String? ?? '',
        j['society_specific'] as bool? ?? false,
        (j['document_verified'] as bool? ?? false) && (j['clause_verified'] as bool? ?? false),
        j['cited'] as bool? ?? true,
        j['text'] as String? ?? '',
      );
  String get label => '${source.isEmpty ? 'Bye-laws' : source} — clause $clauseRef${page == null ? '' : ', page $page'}';
}

class BylawAnswer {
  final String answer;
  final bool answeredBySources;
  final bool needsProfessionalReview;
  final bool aiGenerated;
  final List<String> notes;
  final String? societyFacts;
  final List<BylawSource> sources;
  final String disclaimer;
  /// "ai" (a request was sent), "saved_answer" (an earlier AI answer reused: no tokens) or "library" (no AI).
  final String answeredFrom;
  /// Why no AI tokens were spent, when that is worth saying ("Same question answered before…", "budget used up…").
  final String? tokenNote;
  const BylawAnswer(this.answer, this.answeredBySources, this.needsProfessionalReview, this.aiGenerated, this.notes,
      this.societyFacts, this.sources, this.disclaimer, {this.answeredFrom = 'library', this.tokenNote});
  factory BylawAnswer.fromJson(Map<String, dynamic> j) => BylawAnswer(
        j['answer'] as String? ?? '',
        j['answered_by_sources'] as bool? ?? false,
        j['needs_professional_review'] as bool? ?? true,
        j['ai_generated'] as bool? ?? false,
        [for (final n in (j['notes'] as List? ?? const [])) '$n'],
        j['society_facts'] as String?,
        [for (final s in _maps(j['sources'])) BylawSource.fromJson(s)],
        j['disclaimer'] as String? ?? '',
        answeredFrom: j['answered_from'] as String? ?? 'library',
        tokenNote: j['token_note'] as String?,
      );
  List<BylawSource> get cited => sources.where((s) => s.cited).toList();
}

class DraftLine {
  final String account;
  final double debit;
  final double credit;
  const DraftLine(this.account, this.debit, this.credit);
}

/// The agent's answer when an entry belongs to another screen, where the app posts it the proper way: a member's
/// payment (Billing: credits the member's dues and marks the bill paid) or a payment of a vendor's booked bill (Vendor
/// Bills: settles the bill through Sundry Creditors).
class EntryRedirect {
  final String kind; // member_receipt | vendor_bill_payment
  final String message;
  final String accounting;
  final String? flat;
  final String amount;
  final List<Map<String, dynamic>> bills;
  final String? flatId;
  final String? vendorId;
  /// cash | upi | bank_transfer | cheque | neft | rtgs, read from the description.
  final String paymentMode;
  final String? reference;
  /// The agent can record it itself once the person confirms (it knows the flat; the amount fits the bills).
  final bool canRecord;
  const EntryRedirect(this.kind, this.message, this.accounting, this.flat, this.amount, this.bills,
      {this.flatId, this.vendorId, this.paymentMode = 'bank_transfer', this.reference, this.canRecord = false});
  factory EntryRedirect.fromJson(Map<String, dynamic> j) => EntryRedirect(
        j['kind'] as String? ?? '',
        j['message'] as String? ?? '',
        j['accounting'] as String? ?? '',
        j['flat'] as String?,
        '${j['amount'] ?? ''}',
        _maps(j['bills']),
        flatId: j['flat_id'] as String?,
        vendorId: j['vendor_id'] as String?,
        paymentMode: j['payment_mode'] as String? ?? 'bank_transfer',
        reference: j['reference'] as String?,
        canRecord: j['can_record'] as bool? ?? false,
      );

  /// What "Record it for me" sends, once the person confirmed (with the mode and reference they settled on).
  Map<String, dynamic> recordPayload({required String mode, String? reference, String? text}) => {
        'kind': kind,
        'amount': amount,
        if (flatId != null) 'flat_id': flatId,
        if (vendorId != null) 'vendor_id': vendorId,
        'payment_mode': mode,
        if ((reference ?? '').trim().isNotEmpty) 'reference': reference!.trim(),
        if ((text ?? '').trim().isNotEmpty) 'text': text!.trim(),
        'confirm': true,
      };
}

/// What the agent recorded: the receipt / payment, the bills it settled, and the entry in one sentence.
class EntryRecorded {
  final String summary;
  final String? reference;
  final List<String> settled;
  final String status;
  const EntryRecorded(this.summary, this.reference, this.settled, this.status);
  factory EntryRecorded.fromJson(Map<String, dynamic> j) => EntryRecorded(
        j['summary'] as String? ?? '',
        j['reference'] as String?,
        [for (final x in (j['settled'] as List? ?? const [])) '$x'],
        j['status'] as String? ?? '',
      );
}

/// How the agent sorted an entry: the entry type, why, the entry it makes, what to check, and the types to switch to.
class EntrySkill {
  final String key;
  final String name;
  final String kind;
  final String summary;
  final List<String> reasons;
  final List<String> cautions;
  final String? accounting;
  final List<EntryTypeRef> alternatives;
  const EntrySkill(this.key, this.name, this.kind, this.summary, this.reasons, this.cautions, this.accounting, this.alternatives);
  factory EntrySkill.fromJson(Map<String, dynamic> j) => EntrySkill(
        j['key'] as String? ?? '',
        j['name'] as String? ?? '',
        j['kind'] as String? ?? '',
        j['summary'] as String? ?? '',
        [for (final x in (j['reasons'] as List? ?? const [])) '$x'],
        [for (final x in (j['cautions'] as List? ?? const [])) '$x'],
        j['accounting'] as String?,
        [for (final a in _maps(j['alternatives'])) EntryTypeRef(a['key'] as String? ?? '', a['name'] as String? ?? '')],
      );
}

class EntryTypeRef {
  final String key;
  final String name;
  const EntryTypeRef(this.key, this.name);
}

/// One thing the agent needs to know before it can finish: a choice, a few words, or an amount.
class EntryQuestion {
  final String id;
  final String text;
  /// choice | text | amount
  final String kind;
  final List<({String value, String label})> options;
  final String? defaultValue;
  final String? hint;
  const EntryQuestion(this.id, this.text, this.kind, this.options, this.defaultValue, this.hint);
  factory EntryQuestion.fromJson(Map<String, dynamic> j) => EntryQuestion(
        j['id'] as String? ?? '',
        j['text'] as String? ?? '',
        j['kind'] as String? ?? 'text',
        [for (final o in _maps(j['options'])) (value: '${o['value']}', label: '${o['label']}')],
        j['default'] as String?,
        j['hint'] as String?,
      );
}

/// What the agent asks instead of guessing. Sent back with the same description, once answered.
class EntryQuestions {
  final String message;
  final List<EntryQuestion> questions;
  /// The entry type these questions belong to (sent back with the answers), when the agent had already chosen one.
  final String? treatmentKey;
  final String? treatmentName;
  const EntryQuestions(this.message, this.questions, this.treatmentKey, this.treatmentName);
  factory EntryQuestions.fromJson(Map<String, dynamic> j) {
    final t = j['treatment'] as Map?;
    return EntryQuestions(
      j['message'] as String? ?? '',
      [for (final q in _maps(j['questions'])) EntryQuestion.fromJson(q)],
      t?['key'] as String?,
      t?['name'] as String?,
    );
  }
}

/// An entry that is not drafted here, and where it belongs.
class EntryAdvice {
  final String title;
  final String message;
  /// depreciation | resolutions
  final String route;
  final String routeLabel;
  const EntryAdvice(this.title, this.message, this.route, this.routeLabel);
  factory EntryAdvice.fromJson(Map<String, dynamic> j) =>
      EntryAdvice(j['title'] as String? ?? '', j['message'] as String? ?? '', j['route'] as String? ?? '', j['route_label'] as String? ?? '');
}

/// An entry type the agent can sort (for choosing one by hand).
class EntryTreatment {
  final String key;
  final String name;
  final String kind;
  final String summary;
  final String example;
  const EntryTreatment(this.key, this.name, this.kind, this.summary, this.example);
  factory EntryTreatment.fromJson(Map<String, dynamic> j) => EntryTreatment(
        j['key'] as String? ?? '',
        j['name'] as String? ?? '',
        j['kind'] as String? ?? '',
        j['summary'] as String? ?? '',
        j['example'] as String? ?? '',
      );
}

/// A ledger the agent suggests instead of (or beside) the one used, with why.
class LedgerAlternative {
  final String ledgerId;
  final String ledger;
  final String reason;
  const LedgerAlternative(this.ledgerId, this.ledger, this.reason);
  factory LedgerAlternative.fromJson(Map<String, dynamic> j) =>
      LedgerAlternative(j['ledger_id'] as String? ?? '', j['ledger'] as String? ?? '', j['reason'] as String? ?? '');
}

/// The ledger recommendation: which ledger, from what evidence, how sure, and the other choices.
class EntryLedgerSuggestion {
  final String? ledgerId;
  final String? ledger;
  final String source;          // user | vendor_history | description_reading | description_history | word_map | entry_type
  final String reason;
  final String confidence;      // high | medium | low
  final List<LedgerAlternative> alternatives;
  /// What the agent itself recommended, when the person chose a different ledger.
  final LedgerAlternative? agentRecommended;
  final bool? followedRecommendation;
  const EntryLedgerSuggestion(this.ledgerId, this.ledger, this.source, this.reason, this.confidence, this.alternatives,
      this.agentRecommended, this.followedRecommendation);
  factory EntryLedgerSuggestion.fromJson(Map<String, dynamic> j) {
    final rec = j['agent_recommended'] as Map?;
    return EntryLedgerSuggestion(
      j['ledger_id'] as String?,
      j['ledger'] as String?,
      j['source'] as String? ?? '',
      j['reason'] as String? ?? '',
      j['confidence'] as String? ?? 'low',
      [for (final a in _maps(j['alternatives'])) LedgerAlternative.fromJson(a)],
      rec == null ? null : LedgerAlternative(rec['ledger_id'] as String? ?? '', rec['ledger'] as String? ?? '', rec['reason'] as String? ?? ''),
      j['followed_recommendation'] as bool?,
    );
  }
}

/// A voucher already in the books that looks like the entry being drafted (a warning, never a block).
class DuplicateMatch {
  final String voucherId;
  final String voucherNumber;
  final String voucherDate;
  final String amount;
  final String approvalStatus;
  final String? reference;
  final String? narration;
  final String level;           // likely | possible
  final List<String> reasons;
  const DuplicateMatch(this.voucherId, this.voucherNumber, this.voucherDate, this.amount, this.approvalStatus, this.reference,
      this.narration, this.level, this.reasons);
  factory DuplicateMatch.fromJson(Map<String, dynamic> j) => DuplicateMatch(
        j['voucher_id'] as String? ?? '',
        j['voucher_number'] as String? ?? '',
        j['voucher_date'] as String? ?? '',
        j['amount'] as String? ?? '',
        j['approval_status'] as String? ?? '',
        j['reference'] as String?,
        j['narration'] as String?,
        j['level'] as String? ?? 'possible',
        [for (final x in (j['reasons'] as List? ?? const [])) '$x'],
      );
}

/// GST that needs a person's look. The agent never works out a rate, a split or input-credit eligibility.
class GstReview {
  final String? vendorGstin;
  final List<String> flags;
  final String message;
  const GstReview(this.vendorGstin, this.flags, this.message);
  factory GstReview.fromJson(Map<String, dynamic> j) => GstReview(
        j['vendor_gstin'] as String?,
        [for (final x in (j['flags'] as List? ?? const [])) '$x'],
        j['message'] as String? ?? '',
      );
}

class BalanceTotals {
  final String debit;
  final String credit;
  final bool balanced;
  const BalanceTotals(this.debit, this.credit, this.balanced);
  factory BalanceTotals.fromJson(Map<String, dynamic> j) =>
      BalanceTotals(j['debit'] as String? ?? '0', j['credit'] as String? ?? '0', j['balanced'] as bool? ?? false);
}

/// A field the person set to something other than what the agent read.
class EntryEdit {
  final String field;
  final String agent;
  final String you;
  const EntryEdit(this.field, this.agent, this.you);
  factory EntryEdit.fromJson(Map<String, dynamic> j) =>
      EntryEdit(j['field'] as String? ?? '', j['agent'] as String? ?? '', j['you'] as String? ?? '');
}

/// What the agent read from the description (field → value), used to fill the form's own fields.
class EntryReading {
  final String? by;
  final Map<String, dynamic> fields;
  const EntryReading(this.by, this.fields);
  factory EntryReading.fromJson(Map<String, dynamic> j) =>
      EntryReading(j['by'] as String?, (j['fields'] as Map? ?? const {}).cast<String, dynamic>());
  String? text(String key) => fields[key] is String ? fields[key] as String : null;
  String? refId(String key) => fields[key] is Map ? (fields[key] as Map)['id'] as String? : null;
}

List<DuplicateMatch> _dups(Object? v) => [for (final d in _maps(v)) DuplicateMatch.fromJson(d)];
List<EntryEdit> _edits(Object? v) => [for (final d in _maps(v)) EntryEdit.fromJson(d)];

/// For the approver: what the agent worked out for a voucher it drafted.
class EntryDraftRecord {
  final String? originalText;
  final String? readBy;
  final EntryReading? reading;
  final EntryLedgerSuggestion? suggestion;
  final List<DuplicateMatch> duplicates;
  final GstReview? gst;
  final List<EntryEdit> changedByPreparer;
  final BalanceTotals? balance;
  final List<String> documents;
  const EntryDraftRecord(this.originalText, this.readBy, this.reading, this.suggestion, this.duplicates, this.gst,
      this.changedByPreparer, this.balance, this.documents);
  factory EntryDraftRecord.fromJson(Map<String, dynamic> j) => EntryDraftRecord(
        j['original_text'] as String?,
        j['read_by'] as String?,
        j['reading'] == null ? null : EntryReading.fromJson((j['reading'] as Map).cast<String, dynamic>()),
        j['ledger_suggestion'] == null ? null : EntryLedgerSuggestion.fromJson((j['ledger_suggestion'] as Map).cast<String, dynamic>()),
        _dups(j['duplicates']),
        j['gst'] == null ? null : GstReview.fromJson((j['gst'] as Map).cast<String, dynamic>()),
        _edits(j['changed_by_preparer']),
        j['balance'] == null ? null : BalanceTotals.fromJson((j['balance'] as Map).cast<String, dynamic>()),
        [for (final d in _maps(j['documents'])) d['file_name'] as String? ?? 'Document'],
      );
}

/// The voucher the agent proposes (and, once saved, the pending voucher it created).
class EntryDraftResult {
  final String voucherType;
  final String voucherDate;
  final double amount;
  final String? narration;
  final String? reference;
  final List<DraftLine> lines;
  final List<String> basis;
  final List<String> unclear;
  final bool saved;
  final String? voucherNumber;
  final String? approvalStatus;
  /// Set instead of a voucher when the entry belongs to Billing or Vendor Bills.
  final EntryRedirect? redirect;
  /// How the agent sorted the entry (with a voucher), what it needs to know (questions), or where the entry belongs.
  final EntrySkill? skill;
  final EntryQuestions? questions;
  final EntryAdvice? advice;
  /// What the agent read from the description, the ledger it recommends and why, the debit / credit totals, a warning
  /// for a similar voucher, GST that needs a person's look, and what the person changed from the agent's reading.
  final EntryReading? reading;
  final EntryLedgerSuggestion? suggestion;
  final List<DuplicateMatch> duplicates;
  final GstReview? gst;
  final BalanceTotals? balance;
  final List<EntryEdit> edits;
  const EntryDraftResult(this.voucherType, this.voucherDate, this.amount, this.narration, this.reference, this.lines,
      this.basis, this.unclear, this.saved, this.voucherNumber, this.approvalStatus,
      [this.redirect, this.skill, this.questions, this.advice, this.reading, this.suggestion, this.duplicates = const [],
      this.gst, this.balance, this.edits = const []]);
  factory EntryDraftResult.fromJson(Map<String, dynamic> j) => EntryDraftResult(
        j['voucher_type'] as String? ?? 'payment',
        j['voucher_date'] as String? ?? '',
        double.tryParse('${j['amount']}') ?? 0,
        j['narration'] as String?,
        j['reference'] as String?,
        [
          for (final l in _maps(j['lines']))
            DraftLine(l['account'] as String? ?? '', double.tryParse('${l['debit']}') ?? 0, double.tryParse('${l['credit']}') ?? 0),
        ],
        [for (final b in (j['basis'] as List? ?? const [])) '$b'],
        [for (final u in (j['unclear'] as List? ?? const [])) '$u'],
        j['saved'] as bool? ?? false,
        j['voucher_number'] as String?,
        j['approval_status'] as String?,
        j['redirect'] == null ? null : EntryRedirect.fromJson((j['redirect'] as Map).cast<String, dynamic>()),
        j['skill'] == null ? null : EntrySkill.fromJson((j['skill'] as Map).cast<String, dynamic>()),
        j['questions'] == null ? null : EntryQuestions.fromJson((j['questions'] as Map).cast<String, dynamic>()),
        j['advice'] == null ? null : EntryAdvice.fromJson((j['advice'] as Map).cast<String, dynamic>()),
        j['read'] == null ? null : EntryReading.fromJson((j['read'] as Map).cast<String, dynamic>()),
        j['ledger_suggestion'] == null ? null : EntryLedgerSuggestion.fromJson((j['ledger_suggestion'] as Map).cast<String, dynamic>()),
        _dups(j['duplicates']),
        j['gst'] == null ? null : GstReview.fromJson((j['gst'] as Map).cast<String, dynamic>()),
        j['balance'] == null ? null : BalanceTotals.fromJson((j['balance'] as Map).cast<String, dynamic>()),
        _edits(j['edits']),
      );
}

/// What the entry form sends. `text` is the entry in the user's own words; the other fields override it.
Map<String, dynamic> entryDraftPayload({
  String? text,
  String? voucherType,
  String? amount,
  DateTime? date,
  String? vendorId,
  String? ledgerId,
  String? moneyAccount,
  String? reference,
  String? narration,
  bool notAgainstBill = false,
  String? treatment,
  Map<String, String>? answers,
  required bool save,
}) {
  String? clean(String? s) => (s == null || s.trim().isEmpty) ? null : s.trim();
  final amt = clean(amount)?.replaceAll(',', '');
  if (clean(text) == null && amt == null) {
    throw const FormatException('Describe the entry or give at least the amount');
  }
  if (amt != null && (double.tryParse(amt) == null || double.parse(amt) <= 0)) {
    throw const FormatException('The amount must be a positive number');
  }
  return {
    if (clean(text) != null) 'text': clean(text),
    if (voucherType != null) 'voucher_type': voucherType,
    if (amt != null) 'amount': amt,
    if (date != null)
      'voucher_date': '${date.year.toString().padLeft(4, '0')}-${date.month.toString().padLeft(2, '0')}-${date.day.toString().padLeft(2, '0')}',
    if (vendorId != null) 'vendor_id': vendorId,
    if (ledgerId != null) 'ledger_id': ledgerId,
    if (moneyAccount != null) 'money_account': moneyAccount,
    if (clean(reference) != null) 'reference': clean(reference),
    if (clean(narration) != null) 'narration': clean(narration),
    if (notAgainstBill) 'not_against_bill': true,
    if (clean(treatment) != null) 'treatment': clean(treatment),
    if (answers != null && answers.values.any((v) => v.trim().isNotEmpty))
      'answers': {for (final e in answers.entries) if (e.value.trim().isNotEmpty) e.key: e.value.trim()},
    'save': save,
  };
}

class NoticeDraftResult {
  final String kind;
  final String title;
  final String? content; // meetings
  final List<String> agendaItems;
  final List<Map<String, dynamic>> bylawRefs;
  final List<Map<String, dynamic>> dues; // one reminder per flat (DUES)
  final List<String> savedNoticeIds;
  const NoticeDraftResult(this.kind, this.title, this.content, this.agendaItems, this.bylawRefs, this.dues, this.savedNoticeIds);
  factory NoticeDraftResult.fromJson(Map<String, dynamic> j) => NoticeDraftResult(
        j['kind'] as String? ?? '',
        j['title'] as String? ?? '',
        j['content'] as String?,
        [for (final a in (j['agenda_items'] as List? ?? const [])) '$a'],
        _maps(j['bylaw_refs']),
        _maps(j['drafts']),
        [for (final x in (j['saved_notice_ids'] as List? ?? const [])) '$x'],
      );
}

class AssistApi {
  final Dio _dio;
  AssistApi({Dio? dio}) : _dio = dio ?? ApiClient.instance;
  static const _base = '/accounts-agent';

  Future<BylawAnswer> askBylaws(String question) async => BylawAnswer.fromJson(
      (await _dio.post('$_base/bylaws/ask', data: {'question': question})).data as Map<String, dynamic>);

  Future<EntryDraftResult> draftEntry(Map<String, dynamic> payload) async =>
      EntryDraftResult.fromJson((await _dio.post('$_base/entries/draft', data: payload)).data as Map<String, dynamic>);

  /// For the approver: how the agent read a voucher it drafted, or null for a voucher it did not draft.
  Future<EntryDraftRecord?> draftRecord(String voucherId) async {
    final r = (await _dio.get('$_base/entries/draft-record/$voucherId')).data['record'];
    return r == null ? null : EntryDraftRecord.fromJson((r as Map).cast<String, dynamic>());
  }

  /// Every entry type the agent can sort, to choose one by hand.
  Future<List<EntryTreatment>> entryTreatments() async => [
        for (final t in _maps((await _dio.get('$_base/entries/treatments')).data['items'])) EntryTreatment.fromJson(t),
      ];

  Future<EntryRecorded> recordEntry(Map<String, dynamic> payload) async =>
      EntryRecorded.fromJson((await _dio.post('$_base/entries/record', data: payload)).data as Map<String, dynamic>);

  Future<NoticeDraftResult> draftNotice(Map<String, dynamic> payload) async =>
      NoticeDraftResult.fromJson((await _dio.post('$_base/notices/draft', data: payload)).data as Map<String, dynamic>);
}

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:ar_society_app/features/accounts/data/accounts_api.dart';
import 'package:ar_society_app/features/accounts/data/petty_cash_api.dart';
import 'package:ar_society_app/features/accounts/data/recurring_api.dart';
import 'package:ar_society_app/features/accounts/data/registers_api.dart';

final accountsApiProvider = Provider<AccountsApi>((_) => AccountsApi());

final accountsSummaryProvider = FutureProvider.autoDispose.family<AccountsSummary, String>(
  (ref, societyId) => ref.watch(accountsApiProvider).summary(societyId),
);

final chartOfAccountsProvider = FutureProvider.autoDispose.family<List<AccountGroupRow>, String>(
  (ref, societyId) => ref.watch(accountsApiProvider).chart(societyId),
);

/// Active ledgers — for the pickers on the voucher and vendor-bill forms.
final ledgersProvider = FutureProvider.autoDispose.family<List<LedgerAccount>, String>(
  (ref, societyId) => ref.watch(accountsApiProvider).ledgers(societyId),
);

final membersLedgerProvider = FutureProvider.autoDispose.family<MembersLedger, String>(
  (ref, societyId) => ref.watch(accountsApiProvider).members(societyId),
);

typedef MembersAsOfKey = ({String societyId, DateTime? asOf});

/// Every flat's account as on a day (the end of a financial year); asOf null is today.
final membersLedgerAsOfProvider = FutureProvider.autoDispose.family<MembersLedger, MembersAsOfKey>(
  (ref, k) => ref.watch(accountsApiProvider).members(k.societyId, asOf: k.asOf),
);

typedef StatementKey = ({String accountId, DateTime? from, DateTime? to, String? flatId, String? vendorId});

final ledgerStatementProvider = FutureProvider.autoDispose.family<LedgerStatement, StatementKey>(
  (ref, k) => ref
      .watch(accountsApiProvider)
      .statement(k.accountId, from: k.from, to: k.to, flatId: k.flatId, vendorId: k.vendorId),
);

typedef VouchersKey = ({String societyId, String? type, String? scope, DateTime? from, DateTime? to});

final vouchersProvider = FutureProvider.autoDispose.family<List<Voucher>, VouchersKey>(
  (ref, k) => ref.watch(accountsApiProvider).vouchers(k.societyId, type: k.type, scope: k.scope, from: k.from, to: k.to),
);

final voucherProvider = FutureProvider.autoDispose.family<Voucher, String>(
  (ref, id) => ref.watch(accountsApiProvider).voucher(id),
);

final financialYearsProvider = FutureProvider.autoDispose.family<List<FinancialYear>, String>(
  (ref, societyId) => ref.watch(accountsApiProvider).years(societyId),
);

typedef ExpensePeriodKey = ({String societyId, DateTime from, DateTime to});

final expensesByElementProvider = FutureProvider.autoDispose.family<ExpensesByElement, ExpensePeriodKey>(
  (ref, k) => ref.watch(accountsApiProvider).expensesByElement(k.societyId, k.from, k.to),
);

typedef ElementMonthsKey = ({String societyId, String elementId, DateTime from, DateTime to});

final elementMonthsProvider = FutureProvider.autoDispose.family<ElementMonths, ElementMonthsKey>(
  (ref, k) => ref.watch(accountsApiProvider).elementMonths(k.societyId, k.elementId, k.from, k.to),
);

typedef ReportKey = ({String societyId, String report, String fy, String? scope});

final financialReportProvider = FutureProvider.autoDispose.family<FinancialReport, ReportKey>(
  (ref, k) => ref.watch(accountsApiProvider).report(k.societyId, k.report, k.fy, scope: k.scope),
);

final registersApiProvider = Provider<RegistersApi>((_) => RegistersApi());

typedef BookKey = ({String societyId, DateTime? from, DateTime? to, String? accountId, String? scope});

/// The cash and bank book: every cash and bank account's receipts and payments, with who entered each.
final cashBankBookProvider = FutureProvider.autoDispose.family<CashBankBook, BookKey>(
  (ref, k) => ref.watch(registersApiProvider).cashBankBook(k.societyId, from: k.from, to: k.to, accountId: k.accountId, scope: k.scope),
);

typedef RegisterKey = ({String societyId, DateTime? from, DateTime? to, String? status, String search});

/// Maintenance invoices raised on members.
final invoiceRegisterProvider = FutureProvider.autoDispose.family<Register<InvoiceRow>, RegisterKey>(
  (ref, k) => ref.watch(registersApiProvider).invoices(k.societyId, from: k.from, to: k.to, status: k.status, search: k.search),
);

/// Bills received from vendors.
final billsRegisterProvider = FutureProvider.autoDispose.family<Register<BillRow>, RegisterKey>(
  (ref, k) => ref.watch(registersApiProvider).bills(k.societyId, from: k.from, to: k.to, status: k.status, search: k.search),
);

/// Payments and journals waiting for approval.
final pendingApprovalsProvider = FutureProvider.autoDispose.family<List<Voucher>, String>(
  (ref, societyId) => ref.watch(accountsApiProvider).pendingApprovals(societyId),
);

/// Everything a new or cancelled voucher can change.
void invalidateBooks(WidgetRef ref) {
  ref.invalidate(cashBankBookProvider);
  ref.invalidate(invoiceRegisterProvider);
  ref.invalidate(billsRegisterProvider);
  ref.invalidate(pendingApprovalsProvider);
  ref.invalidate(accountsSummaryProvider);
  ref.invalidate(chartOfAccountsProvider);
  ref.invalidate(membersLedgerProvider);
  ref.invalidate(membersLedgerAsOfProvider);
  ref.invalidate(ledgerStatementProvider);
  ref.invalidate(vouchersProvider);
  ref.invalidate(voucherProvider);
  ref.invalidate(financialYearsProvider);
  ref.invalidate(financialReportProvider);
  ref.invalidate(expensesByElementProvider);
  ref.invalidate(elementMonthsProvider);
  ref.invalidate(ledgersProvider);
  ref.invalidate(recurringListProvider);
  ref.invalidate(recurringDueProvider);
  ref.invalidate(pettyCashProvider);
  ref.invalidate(pettyCashCountsProvider);
  ref.invalidate(nextVoucherNumberProvider);
}

/// The number the next voucher of a type will carry, for forms to show before saving: (society, type, date).
final nextVoucherNumberProvider =
    FutureProvider.autoDispose.family<String, (String, String, DateTime)>(
  (ref, k) => ref.watch(accountsApiProvider).nextVoucherNumber(k.$1, k.$2, k.$3),
);

final pettyCashApiProvider = Provider<PettyCashApi>((_) => PettyCashApi());

/// The petty cash box: balance, what is free to spend, the float and the limit.
final pettyCashProvider = FutureProvider.autoDispose.family<PettyCash, String>(
  (ref, societyId) => ref.watch(pettyCashApiProvider).overview(societyId),
);

/// The cash counts made so far, newest first.
final pettyCashCountsProvider = FutureProvider.autoDispose.family<List<PettyCashCount>, String>(
  (ref, societyId) => ref.watch(pettyCashApiProvider).counts(societyId),
);

final recurringApiProvider = Provider<RecurringApi>((_) => RecurringApi());

/// The society's standing monthly expenses.
final recurringListProvider = FutureProvider.autoDispose.family<List<RecurringExpense>, String>(
  (ref, societyId) => ref.watch(recurringApiProvider).list(societyId),
);

/// The months of them that have come due and nobody has recorded or skipped.
final recurringDueProvider = FutureProvider.autoDispose.family<List<DueExpense>, String>(
  (ref, societyId) => ref.watch(recurringApiProvider).due(societyId),
);


/// What was paid to a vendor straight from an expense or payment voucher: (society, vendor).
final vendorPaymentsProvider = FutureProvider.autoDispose.family<List<Voucher>, (String, String)>(
  (ref, k) async {
    final all = await ref.watch(accountsApiProvider).vouchers(k.$1, type: 'payment', vendorId: k.$2);
    return all.where((v) => !v.isCancelled && v.approvalStatus == 'approved').toList();
  },
);

import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';
import 'package:ar_society_app/core/router/app_router.dart';
import 'package:ar_society_app/core/theme/app_theme.dart';
import 'package:ar_society_app/core/layout/app_sheet.dart';
import 'package:ar_society_app/features/accounts/presentation/widgets/maintenance_report_sheet.dart';
import 'package:ar_society_app/shared/widgets/app_form.dart';

/// One place to open every register the society keeps. Each line says what the register is for.
class RegistersHubScreen extends StatelessWidget {
  const RegistersHubScreen({super.key});

  static const entries = <(String, String, String, IconData, String)>[
    ('invoices', 'Invoice Register', 'Maintenance invoices raised on members: billed, paid and due', Icons.request_quote_rounded,
        AppRoutes.accountsInvoices),
    ('bills', 'Bills Register', 'Bills received from vendors: billed, paid and still to pay', Icons.inventory_2_rounded,
        AppRoutes.accountsBills),
    ('expenses', 'Expenses Register', 'Every expense booked, with its bill or receipt; open one to see the voucher and its documents',
        Icons.shopping_bag_outlined, AppRoutes.accountsRegisterExpenses),
    ('cash', 'Cash & Bank Book', 'Every receipt and payment through each cash and bank account', Icons.menu_book_rounded,
        AppRoutes.accountsCashBook),
    ('receipts', 'Receipts Register', 'Payments received from members, what they settled and any advance',
        Icons.receipt_long_rounded, AppRoutes.accountsRegisterReceipts),
    ('rental', 'Rental Register', 'Flats and shops let out: tenant, agreement, rent, deposit and expiry',
        Icons.key_rounded, AppRoutes.accountsRegisterRental),
    ('attendance', 'Staff Attendance Register', "A month's present, absent, half day and leave for each staff member",
        Icons.event_available_rounded, AppRoutes.accountsRegisterAttendance),
    ('petty_cash', 'Petty Cash Book', 'Day by day: opening cash, money received, expenses by head, closing and the cash counted',
        Icons.payments_outlined, AppRoutes.accountsRegisterPettyCash),
    ('tds', 'TDS Ledger', 'TDS still to deposit with the government and TDS to claim back, by quarter', Icons.account_balance_rounded,
        AppRoutes.accountsTdsLedger),
    ('depreciation', 'Depreciation', "Each asset's depreciation for the year, with the setup it is worked out from",
        Icons.trending_down_rounded, AppRoutes.accountsDepreciation),
  ];

  @override
  Widget build(BuildContext context) => AppPage(
        title: 'Registers',
        subtitle: 'Open, print or download any register',
        body: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            for (final (id, title, text, icon, route) in entries)
              Card(
                margin: const EdgeInsets.only(bottom: 10),
                child: ListTile(
                  key: ValueKey('register-$id'),
                  leading: Icon(icon, color: AppTheme.primary),
                  title: Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text(text),
                  trailing: const Icon(Icons.chevron_right_rounded),
                  onTap: () => context.push(route),
                ),
              ),
            Card(
              margin: const EdgeInsets.only(bottom: 10),
              child: ListTile(
                key: const ValueKey('register-maintenance-report'),
                leading: Icon(Icons.table_chart_outlined, color: AppTheme.primary),
                title: Text(context.tr('Maintenance & Financial Report (Excel)'),
                    style: const TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Text(context.tr('Collection by wing, other receipts and expenses for a period, as an Excel workbook')),
                trailing: const Icon(Icons.download_rounded),
                onTap: () => showAppSheet<void>(context: context, builder: (_) => const MaintenanceReportSheet()),
              ),
            ),
          ],
        ),
      );
}

import 'package:ar_society_app/features/shifting/presentation/screens/shifting_form_screen.dart';
import 'package:ar_society_app/features/shifting/presentation/screens/shifting_list_screen.dart';
import 'package:ar_society_app/features/shifting/presentation/screens/shifting_register_screen.dart';
import 'package:ar_society_app/features/shifting/presentation/screens/shifting_request_screen.dart';
import 'package:ar_society_app/features/shifting/presentation/screens/shifting_settings_screen.dart';
import 'package:ar_society_app/features/approvals/presentation/screens/leave_approvals_screen.dart';
import 'package:ar_society_app/features/approvals/presentation/screens/approvals_hub_screen.dart';
import 'package:ar_society_app/core/config/edition.dart';
import 'package:ar_society_app/core/navigation/menu_hub_screen.dart';
import 'package:flutter/material.dart';
import 'package:ar_society_app/core/router/route_error_screen.dart';
import 'package:ar_society_app/features/visitor/domain/entities/visitor_entities.dart' show VisitorEntity;
import 'package:ar_society_app/features/automation/presentation/screens/automation_screen.dart';
import 'package:ar_society_app/features/certificates/presentation/screens/certificates_screen.dart';
import 'package:ar_society_app/features/gate_extras/presentation/screens/domestic_help_screen.dart';
import 'package:ar_society_app/features/gate_extras/presentation/screens/parcels_screen.dart';
import 'package:ar_society_app/features/governance/presentation/screens/documents_screen.dart';
import 'package:ar_society_app/features/governance/presentation/screens/meetings_screen.dart';
import 'package:ar_society_app/features/governance/presentation/screens/committee_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/element_monthly_screen.dart';
import 'package:ar_society_app/features/manager_checklist/presentation/screens/manager_checklist_screen.dart';
import 'package:ar_society_app/features/governance/presentation/screens/polls_screen.dart';
import 'package:ar_society_app/features/shops/presentation/screens/shops_screen.dart';
import 'package:ar_society_app/features/share_register/presentation/screens/share_register_screen.dart';
import 'package:ar_society_app/features/transfers/presentation/screens/transfers_screen.dart';
import 'package:ar_society_app/features/agm/presentation/screens/agm_screen.dart';
import 'package:ar_society_app/features/payroll/presentation/screens/payroll_screen.dart';
import 'package:ar_society_app/features/structural_audit/presentation/screens/structural_audit_screen.dart';
import 'package:ar_society_app/features/dues_recovery/presentation/screens/dues_recovery_screen.dart';
import 'package:ar_society_app/features/cheque_register/presentation/screens/cheque_register_screen.dart';
import 'package:ar_society_app/features/fd_register/presentation/screens/fd_register_screen.dart';
import 'package:ar_society_app/features/levy/presentation/screens/levy_screen.dart';
import 'package:ar_society_app/features/billing/presentation/screens/advance_import_screen.dart';
import 'package:ar_society_app/features/shops/presentation/screens/shops_import_screen.dart';
import 'package:ar_society_app/features/society_structure/presentation/screens/flat_possession_import_screen.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:ar_society_app/core/layout/app_shell.dart';
import 'package:ar_society_app/features/auth/domain/entities/user_entity.dart';
import 'package:ar_society_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:ar_society_app/features/auth/presentation/screens/login_screen.dart';
import 'package:ar_society_app/features/splash/presentation/screens/splash_screen.dart';
import 'package:ar_society_app/core/navigation/route_access.dart';
import 'package:ar_society_app/features/users/presentation/providers/user_providers.dart' show myFormCodesProvider;
import 'package:ar_society_app/features/dashboard/role_dashboards.dart'
    show AdminDashboardScreen, CommitteeDashboardScreen, ResidentDashboardScreen,
         SecurityDashboardScreen, ManagerDashboardScreen, SupervisorDashboardScreen, OfficeDashboardScreen;
import 'package:ar_society_app/features/staff/presentation/screens/staff_home_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/attendance_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/duties_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/handover_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/approval_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/attendance_location_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/duty_assign_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/duty_overview_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/paper_sheet_entry_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/attendance_correction_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/staff_list_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/staff_add_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/staff_import_screen.dart';
import 'package:ar_society_app/features/auth/presentation/screens/active_devices_screen.dart';
import 'package:ar_society_app/features/parking/presentation/screens/gate_check_screen.dart';
import 'package:ar_society_app/features/parking/presentation/screens/parking_management_screen.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/resident_login_status_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/staff_detail_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/staff_edit_screen.dart';
import 'package:ar_society_app/features/staff/domain/entities/staff_entities.dart';
import 'package:ar_society_app/features/auth/presentation/screens/change_password_screen.dart';
import 'package:ar_society_app/features/auth/presentation/screens/biometric_lock_screen.dart';
import 'package:ar_society_app/features/auth/presentation/providers/biometric_provider.dart';
import 'package:ar_society_app/features/visitor/presentation/screens/visitor_list_screen.dart';
import 'package:ar_society_app/features/visitor/presentation/screens/create_visitor_screen.dart';
import 'package:ar_society_app/features/visitor/presentation/screens/visitor_approvals_screen.dart';
import 'package:ar_society_app/features/complaint/presentation/screens/complaint_list_screen.dart';
import 'package:ar_society_app/features/complaint/presentation/screens/complaint_detail_screen.dart';
import 'package:ar_society_app/features/complaint/presentation/screens/create_complaint_screen.dart';
import 'package:ar_society_app/features/onboarding/presentation/screens/register_society_screen.dart';
import 'package:ar_society_app/features/onboarding/presentation/screens/trial_success_screen.dart';
import 'package:ar_society_app/features/onboarding/presentation/screens/setup_wizard_screen.dart';
import 'package:ar_society_app/features/onboarding/domain/registration_result.dart';
import 'package:ar_society_app/features/users/data/models/user_admin_models.dart';
import 'package:ar_society_app/features/users/presentation/screens/user_list_screen.dart';
import 'package:ar_society_app/features/users/presentation/screens/user_detail_screen.dart';
import 'package:ar_society_app/features/users/presentation/screens/create_user_screen.dart';
import 'package:ar_society_app/features/users/presentation/screens/password_reset_requests_screen.dart';
import 'package:ar_society_app/features/users/presentation/screens/edit_user_screen.dart';
import 'package:ar_society_app/features/users/presentation/screens/role_assignment_screen.dart';
import 'package:ar_society_app/features/users/presentation/screens/roles_screen.dart';
import 'package:ar_society_app/features/duplicates/presentation/duplicate_check_screen.dart';
import 'package:ar_society_app/features/users/presentation/screens/permission_matrix_screen.dart';
import 'package:ar_society_app/features/users/presentation/screens/forms_matrix_screen.dart';
import 'package:ar_society_app/features/staff/presentation/screens/checklist_templates_screen.dart';
import 'package:ar_society_app/features/billing/presentation/screens/online_payments_list_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/bank_reconciliation_statement_screen.dart';
import 'package:ar_society_app/features/vendor/presentation/screens/vendor_bills_screen.dart';
import 'package:ar_society_app/features/vendor/presentation/screens/pay_vendor_bills_screen.dart';
import 'package:ar_society_app/features/vendor/presentation/screens/tds_register_screen.dart';
import 'package:ar_society_app/features/vendor/presentation/screens/tds_rules_screen.dart';
import 'package:ar_society_app/features/vendor/presentation/screens/vendor_master_screen.dart';
import 'package:ar_society_app/features/vendor/presentation/screens/vendor_tds_review_screen.dart';
import 'package:ar_society_app/features/vendor/presentation/screens/vendors_import_screen.dart';
import 'package:ar_society_app/features/vendor/presentation/screens/vendors_work_screen.dart';
import 'package:ar_society_app/features/vendor/presentation/screens/work_order_detail_screen.dart';
import 'package:ar_society_app/features/vendor/presentation/screens/contract_detail_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/accounts_gateway_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/widgets/agent_hud.dart' show AgentHud;
import 'package:ar_society_app/features/accounts_agent/presentation/screens/accounts_agent_dashboard_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_finding_detail_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_findings_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_learning_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_ask_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_chat_list_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_chat_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_entry_draft_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_notice_draft_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/compliance_hub_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/ledger_map_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/legal_library_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/contract_review_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/recovery_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/resolutions_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/rule_revision_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/society_rule_form_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/statutory_calendar_screen.dart';
import 'package:ar_society_app/features/accounts_agent/presentation/screens/agent_proposal_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/accounts_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/chart_of_accounts_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/day_book_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/defaulters_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/advance_report_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/financial_report_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/financial_statements_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/ledger_statement_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/approvals_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/cash_bank_book_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/invoice_bill_registers_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/more_register_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/bill_estimate_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/credit_notes_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/depreciation_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/registers_hub_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/tds_ledger_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/developer_advance_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/outstanding_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/members_ledger_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/expense_form_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/recurring_expenses_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/petty_cash_screen.dart';
import 'package:ar_society_app/features/amenities/presentation/screens/amenities_screen.dart';
import 'package:ar_society_app/features/platform/presentation/screens/platform_console_screen.dart';
import 'package:ar_society_app/features/platform/presentation/screens/platform_society_screen.dart';
import 'package:ar_society_app/features/lights_check/presentation/screens/lights_check_screen.dart';
import 'package:ar_society_app/features/stores/presentation/screens/store_item_screen.dart';
import 'package:ar_society_app/features/stores/presentation/screens/stores_screen.dart';
import 'package:ar_society_app/features/amenities/presentation/screens/amenity_detail_screen.dart';
import 'package:ar_society_app/features/assets/presentation/screens/asset_detail_screen.dart';
import 'package:ar_society_app/features/assets/presentation/screens/assets_import_screen.dart';
import 'package:ar_society_app/features/assets/presentation/screens/assets_screen.dart';
import 'package:ar_society_app/features/assistant/presentation/screens/help_assistant_screen.dart';
import 'package:ar_society_app/features/notices/presentation/screens/notice_detail_screen.dart';
import 'package:ar_society_app/features/notices/presentation/screens/notices_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/expenses_by_element_screen.dart';
import 'package:ar_society_app/features/accounts/presentation/screens/voucher_form_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/maintenance_billing_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/my_bills_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/my_ledger_screen.dart';
import 'package:ar_society_app/features/gym/presentation/screens/gym_check_in_screen.dart';
import 'package:ar_society_app/features/gym/presentation/screens/gym_desk_screen.dart';
import 'package:ar_society_app/features/gym/presentation/screens/gym_report_screen.dart';
import 'package:ar_society_app/features/maintenance_billing/presentation/screens/maintenance_elements_screen.dart';
import 'package:ar_society_app/features/society_settings/presentation/screens/society_settings_screen.dart';
import 'package:ar_society_app/features/society_structure/data/models/structure_models.dart';
import 'package:ar_society_app/features/society_structure/presentation/screens/wing_list_screen.dart';
import 'package:ar_society_app/features/society_structure/presentation/screens/wing_form_screen.dart';
import 'package:ar_society_app/features/society_structure/presentation/screens/floor_list_screen.dart';
import 'package:ar_society_app/features/society_structure/presentation/screens/floor_form_screen.dart';
import 'package:ar_society_app/features/society_structure/presentation/screens/flat_list_screen.dart';
import 'package:ar_society_app/features/society_structure/presentation/screens/flat_form_screen.dart';
import 'package:ar_society_app/features/society_structure/presentation/screens/flat_detail_screen.dart';
import 'package:ar_society_app/features/society_structure/presentation/screens/setup_wizard_screen.dart' as structure_wizard;
import 'package:ar_society_app/features/resident_master/data/models/resident_master_models.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/resident_list_screen.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/resident_detail_screen.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/resident_form_screen.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/resident_import_screen.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/flat_people_import_screen.dart';
import 'package:ar_society_app/features/resident_master/data/flat_people_import.dart' show familyImportSpec, vehiclesImportSpec;
import 'package:ar_society_app/features/resident_master/presentation/screens/edit_my_profile_screen.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/my_home_screen.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/pending_resident_changes_screen.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/tenant_list_screen.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/tenant_import_screen.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/tenant_detail_screen.dart';
import 'package:ar_society_app/features/resident_master/presentation/screens/tenant_form_screen.dart';

class AppRoutes {
  static const splash             = '/';
  static const login              = '/login';
  static const changePassword     = '/change-password';
  static const activeDevices      = '/devices';
  static const biometricLock      = '/biometric-lock';
  static const home               = '/home';
  static const adminHome          = '/admin';
  static const committeeHome      = '/committee';
  static const residentHome       = '/resident';
  /// The home of a person who works for the society but has no flat and no dashboard of their own (an accountant).
  static const officeHome         = '/office';
  static const securityHome       = '/security';
  static const staffHome          = '/staff';
  static const staffAttendance    = '/staff/attendance/:staffId';
  static const staffDuties        = '/staff/duties/:staffId';
  static const staffHandover      = '/staff/handover/:staffId';
  static const staffApprovals     = '/staff/approvals';
  static const leaveApprovals     = '/staff/leave-approvals';
  static const approvals          = '/approvals';
  static const staffAttendanceLocation = '/staff/attendance-location';
  static const staffAssignDuty    = '/staff/assign-duty';
  static const staffDutyOverview  = '/staff/duties/overview';
  static const staffPaperSheet    = '/staff/paper-sheet';
  static const staffAttendanceCorrections = '/staff/attendance-corrections';
  static const staffList          = '/staff/list';
  static const staffAdd           = '/staff/add';
  static const staffImport        = '/staff/import';
  static const parkingGateCheck   = '/parking/gate-check';
  static const parkingManagement  = '/parking/management';
  static const staffDetail        = '/staff/:staffId/detail';
  static const staffEdit          = '/staff/:staffId/edit';
  static const managerHome        = '/manager';
  static const supervisorHome     = '/supervisor';
  // Visitor routes
  static const visitorsCreate     = '/visitors/create';
  static const visitorsMy         = '/visitors/my';
  static const visitorsPending    = '/visitors/pending';
  static const visitorsSociety    = '/visitors/society/:societyId';
  // Onboarding routes
  static const registerSociety    = '/register';
  static const trialSuccess       = '/trial-success';
  static const setupWizard        = '/setup-wizard';
  // Complaint routes
  static const complaints         = '/complaints';
  static const helpAssistant      = '/help-assistant';
  /// A manager's Operations / Finance / People tab (see MenuHub).
  static const hub                = '/hub/:section';
  static const notices            = '/notices';
  static const noticeDetail       = '/notices/:id';
  static const complaintsCreate   = '/complaints/create';
  static const complaintsAssigned = '/complaints/assigned';
  static const complaintsDetail   = '/complaints/:complaintId';
  static const complaintsSociety  = '/complaints/society/:societyId';
  // Users & Roles
  static const usersList          = '/users';
  static const usersCreate        = '/users/create';
  static const passwordResetRequests = '/users/password-requests';
  static const usersDetail        = '/users/:userId';
  static const usersEdit          = '/users/:userId/edit';
  static const usersRoles         = '/users/:userId/roles';
  static const roles              = '/roles';
  static const permissionMatrix   = '/permission-matrix';
  static const formsMatrix        = '/forms-matrix';
  static const checklistTemplates = '/staff/checklist-templates';
  static const onlinePayments     = '/billing/online-payments';
  static const advanceImport      = '/billing/advance-import';
  /// The old address of Bank Reconciliation (the Billing screen that matched bank credits to online payments only).
  /// It now opens the one Bank Reconciliation, under Accounts; kept so old links and bookmarks still work.
  static const bankReconciliation = '/billing/bank-reconciliation';
  static const vendorBills        = '/vendors/bills';
  static const payVendorBills     = '/vendors/bills/pay';
  static const vendorsWork        = '/vendors/work';
  static const vendorMaster       = '/vendors/master';
  static const vendorsImport      = '/vendors/import';
  static const vendorTdsReview    = '/vendors/tds-review';
  static const vendorTdsRules     = '/vendors/tds-rules';
  static const vendorTdsRegister  = '/vendors/tds-register';
  static const platformHome       = '/platform';
  static const platformSociety    = '/platform/societies/:id';
  static const lightsCheck        = '/lights-check';
  static const stores             = '/stores';
  static const storeItem          = '/stores/:id';
  static const amenities          = '/amenities';
  static const amenityDetail      = '/amenities/:id';
  static const assets             = '/assets';
  static const assetsImport       = '/assets/import';
  static const assetDetail        = '/assets/:id';
  static const workOrderDetail    = '/vendors/work-orders/:id';
  static const contractDetail     = '/vendors/contracts/:id';
  static const maintenanceBilling = '/billing/maintenance';
  static const billEstimate = '/billing/maintenance/estimate';
  static const creditNotes = '/billing/maintenance/credit-notes';
  static const myBills            = '/billing/my-bills';
  static const shifting           = '/shifting';
  static const shiftingMine       = '/shifting/mine';
  static const shiftingNew        = '/shifting/new';
  static const shiftingRegister   = '/shifting/register';
  static const shiftingSettings   = '/shifting/settings';
  static const shiftingRequest    = '/shifting/requests/:id';
  static String shiftingRequestPath(String id) => '/shifting/requests/$id';
  static const myLedger           = '/billing/my-bills/ledger';
  static const gym                = '/gym';
  static const gymCheckIn         = '/gym/check-in';
  static const gymReport          = '/gym/report';
  static const maintenanceElements = '/billing/maintenance-elements';
  static const accounts           = '/accounts';
  static const accountsGateway    = '/accounts/gateway';
  static const accountsChart      = '/accounts/chart';
  static const accountsDayBook    = '/accounts/day-book';
  static const accountsExpenseNew = '/accounts/expense/new';
  static const accountsExpenses   = '/accounts/expenses';
  static const accountsExpensesMonthly = '/accounts/expenses/monthly';
  static const accountsRecurring  = '/accounts/recurring';
  static const accountsMembers    = '/accounts/members';
  static const accountsCashBook   = '/accounts/registers/cash-bank';
  static const accountsBankRecon  = '/accounts/bank-reconciliation';
  static const accountsInvoices   = '/accounts/registers/invoices';
  static const accountsBills      = '/accounts/registers/bills';
  static const accountsRegisters  = '/accounts/registers';
  static const accountsRegisterRental     = '/accounts/registers/rental';
  static const accountsRegisterReceipts   = '/accounts/registers/receipts';
  static const accountsRegisterAttendance = '/accounts/registers/attendance';
  static const accountsRegisterPettyCash  = '/accounts/registers/petty-cash';
  static const accountsRegisterExpenses   = '/accounts/registers/expenses';
  static const accountsTdsLedger  = '/accounts/registers/tds-ledger';
  static const accountsDeveloperAdvance = '/accounts/developer-advance';
  static const accountsDepreciation = '/accounts/depreciation';
  static const accountsPettyCash          = '/accounts/petty-cash';
  static const accountsReceivable = '/accounts/outstanding/receivable';
  static const accountsPayable    = '/accounts/outstanding/payable';
  static const accountsApprovals  = '/accounts/approvals';
  static const duplicateCheck         = '/duplicate-check';
  static const accountsAgent          = '/accounts-agent';
  static const accountsAgentFindings  = '/accounts-agent/findings';
  static const accountsAgentFinding   = '/accounts-agent/findings/:id';
  static const accountsAgentApprovals = '/accounts-agent/proposals';
  static const accountsAgentProposal  = '/accounts-agent/proposals/:id';
  static const accountsAgentLearning  = '/accounts-agent/learning';
  static const accountsAgentCompliance   = '/accounts-agent/compliance';
  static const accountsAgentLegalLibrary = '/accounts-agent/legal-library';
  static const accountsAgentContractReview = '/accounts-agent/contract-review';
  static const accountsAgentSocietyRuleNew = '/accounts-agent/legal-library/rules/new';
  static const accountsAgentLedgerMap = '/accounts-agent/ledger-map';
  static const accountsAgentRuleRevise = '/accounts-agent/legal-library/rules/:id/revise';
  static const accountsAgentResolutions  = '/accounts-agent/resolutions';
  static const accountsAgentStatutory    = '/accounts-agent/statutory';
  static const accountsAgentRecovery     = '/accounts-agent/recovery';
  static const accountsAgentAsk          = '/accounts-agent/ask';
  static const accountsAgentChat         = '/accounts-agent/chat';
  static const accountsAgentChatOne      = '/accounts-agent/chat/:id';
  static const accountsAgentEntryDraft   = '/accounts-agent/draft-entry';
  static const accountsAgentNotices      = '/accounts-agent/notices';
  static const accountsVoucherNew = '/accounts/vouchers/new';
  static const accountsVoucherEdit = '/accounts/vouchers/:voucherId/edit';
  static const accountsLedger     = '/accounts/ledger/:accountId';
  static const accountsStatements = '/accounts/statements';
  static const defaulters         = '/billing/defaulters';
  static const advanceReport      = '/billing/advance-report';
  static const accountsReport     = '/accounts/statements/:report';
  // Society Settings
  static const societySettings    = '/society-settings';
  // Society Structure
  static const wingsList          = '/wings';
  static const wingForm           = '/wings/form';
  static const floorsByWing       = '/wings/:wingId/floors';
  static const floorForm          = '/wings/:wingId/floors/form';
  static const flatsList          = '/flats';
  static const flatsByWing        = '/wings/:wingId/flats';
  static const flatDetail         = '/flats/detail';
  static const flatForm           = '/flats/form';
  static const flatPossessionImport = '/flats/possession-import';
  static const structureWizard    = '/structure-wizard';
  // Resident Master (Phase M1.4)
  static const residentsList      = '/residents';
  static const residentDetail     = '/residents/detail';
  static const residentForm       = '/residents/form';
  static const residentImport     = '/residents/import';
  static const familyImport       = '/residents/import-family';
  static const vehiclesImport     = '/vehicles/import';
  static const residentLoginStatus = '/residents/login-status';
  static const myHome                  = '/residents/me';
  static const editMyProfile           = '/residents/me/edit';
  static const pendingResidentChanges  = '/residents/edit-requests/pending';
  static const shops              = '/shops';
  static const shareRegister      = '/share-register';
  static const transfers          = '/transfers';
  static const agm                = '/agm';
  static const payroll            = '/payroll';
  static const structuralAudit    = '/structural-audit';
  static const specialLevy        = '/special-levy';
  static const duesRecovery       = '/dues-recovery';
  static const fdRegister         = '/fd-register';
  static const chequeRegister     = '/cheque-register';
  static const shopsImport        = '/shops/import';
  static const automation         = '/automation';
  static const meetings           = '/meetings';
  static const committee          = '/managing-committee';
  static const managerChecklist   = '/manager-checklist';
  static const polls              = '/polls';
  static const documents          = '/documents';
  static const certificates       = '/certificates';
  static const parcels            = '/parcels';
  static const domesticHelp       = '/domestic-help';
  static const tenantsList        = '/tenants';
  static const tenantsImport      = '/tenants/import';
  static const tenantDetail       = '/tenants/detail';
  static const tenantForm         = '/tenants/form';
}

// ── Router provider ───────────────────────────────────────────────────────────
//
// The router is built once. Auth and biometric-lock state are copied into
// local variables by ref.listen, and `refreshListenable` makes GoRouter re-run
// its redirects when they change. GoRouter callbacks read those variables —
// never ref.read() (it runs outside Riverpod's build context and fails in
// dart2js release builds with "Instance of 'minified:...'").
//
// It used to ref.watch(authProvider), which built a brand-new GoRouter on
// every auth transition — recreating the screen on show. On the login screen
// that meant a wrong password (loading → error) wiped the email and password
// the user had typed.

// Remembers a deep-linked location (bookmark, shared link, browser refresh)
// requested while auth state was still AuthInitial, so it can be restored
// once the session check resolves — instead of being lost to the forced
// splash hop below.
String? _pendingDeepLink;

/// A page whose record travels in `extra`. The browser (or phone) Back and Forward buttons bring a pushed page back
/// without it, so [fallback] (its list) is shown instead of failing on the missing record with a grey screen.
Widget pageWithRecord<T extends Object>(Object? extra, Widget Function(T) page, Widget Function() fallback) =>
    extra is T ? page(extra) : fallback();

final appRouterProvider = Provider<GoRouter>((ref) {
  var authState = ref.read(authProvider);
  var isBiometricLocked = ref.read(biometricLockProvider);
  final refresh = ValueNotifier(0);   // bumped to make GoRouter re-run redirects

  // The signed-in person's server-granted form codes (the ones the menu is built from), as a snapshot the redirect
  // can read. It is null - "unknown", which blocks nothing - until they have loaded for THIS user: while a new
  // user's codes are loading the provider still holds the previous value, so that must not be used.
  String? grantsUserId;
  Set<String>? grantedForms;
  void takeGrants() {
    // Always read the provider afresh: when the signed-in user has just changed it is already reloading, and a copy
    // taken earlier would still hold the previous user's codes.
    final forms = ref.read(myFormCodesProvider);
    final auth = authState;
    final ready = auth is AuthAuthenticated && forms.hasValue && !forms.isLoading;
    grantsUserId = ready ? auth.user.id : null;
    grantedForms = ready ? forms.requireValue.toSet() : null;
  }
  takeGrants();

  ref.listen<AuthState>(authProvider, (_, next) {
    authState = next;
    takeGrants();
    refresh.value++;
  });
  ref.listen<bool>(biometricLockProvider, (_, next) {
    isBiometricLocked = next;
    refresh.value++;
  });
  ref.listen<AsyncValue<List<String>>>(myFormCodesProvider, (_, __) {
    takeGrants();
    refresh.value++;                      // re-check the screen the person is on against the codes just loaded
  });

  // Screens scoped to a society normally get its id from the screen that
  // opened them (`extra`). On the web a page can also be opened by URL or
  // reloaded, which loses `extra`; fall back to the signed-in user's society.
  String sessionSocietyId() {
    final auth = authState;
    return auth is AuthAuthenticated ? auth.user.societyId ?? '' : '';
  }

  // Detail/edit pages receive their record through `extra`. Opened by URL or
  // after a reload there is no record to show, so go back to its list. The
  // browser's Back/Forward skip this for a pushed page: see [pageWithRecord].
  String? backToListWithoutRecord(GoRouterState state, String list) =>
      state.extra == null ? list : null;

  final router = GoRouter(
    initialLocation: AppRoutes.splash,
    debugLogDiagnostics: false,
    refreshListenable: refresh,

    redirect: (context, state) {
      final path = state.matchedLocation;

      final isAuthenticated     = authState is AuthAuthenticated;
      final isOnSplash          = path == AppRoutes.splash;
      final isOnLogin           = path == AppRoutes.login;
      final isOnChangePassword  = path == AppRoutes.changePassword;
      final isOnBiometricLock   = path == AppRoutes.biometricLock;
      final isOnSetupWizard     = path == AppRoutes.setupWizard;
      final isPublicRoute       = path == AppRoutes.registerSociety ||
                                  path == AppRoutes.trialSuccess;

      debugPrint('[ROUTE_REDIRECT] path=$path '
          'state=${authState.runtimeType} '
          'isAuth=$isAuthenticated');

      // Very first state before checkSession runs — hold on splash.
      // AuthLoading during login should NOT redirect away from login screen.
      if (authState is AuthInitial) {
        if (!isOnSplash) _pendingDeepLink = path;
        debugPrint('[ROUTE_REDIRECT] → AuthInitial: '
            '${isOnSplash ? "stay on splash" : "→ splash"}');
        return isOnSplash ? null : AppRoutes.splash;
      }

      // Mid-flight (session check or login in progress): stay wherever we are.
      if (authState is AuthLoading) {
        debugPrint('[ROUTE_REDIRECT] → AuthLoading: no redirect (stay on current screen)');
        return null;
      }

      // A saved login that could not be checked: wait on the splash screen, which offers to try again.
      if (authState is AuthUnreachable) return isOnSplash ? null : AppRoutes.splash;

      // Not authenticated and not on a public page → login
      if (!isAuthenticated && !isOnLogin && !isPublicRoute) {
        debugPrint('[ROUTE_REDIRECT] → unauthenticated, → login');
        return AppRoutes.login;
      }

      if (isAuthenticated) {
        final user = (authState as AuthAuthenticated).user;
        debugPrint('[AUTH_STATE_UPDATED] user=${user.email} '
            'roles=${user.roles} primaryRole=${user.primaryRole} '
            'mustChangePassword=${user.mustChangePassword}');

        // 0. Biometric re-confirmation for a restored session gates
        // everything else — set only by checkSession(), never by an
        // interactive login().
        // While locked nothing else may redirect: any rule below that moved the person off the lock screen would be
        // sent straight back, a redirect loop the app shows as "Route not found".
        if (isBiometricLocked) {
          debugPrint('[ROUTE_REDIRECT] → biometric lock');
          return isOnBiometricLock ? null : AppRoutes.biometricLock;
        }

        // 1. Force password change before anything else.
        if (user.mustChangePassword && !isOnChangePassword) {
          debugPrint('[ROUTE_REDIRECT] → must change password');
          return AppRoutes.changePassword;
        }

        // 2. After password change, require terms acceptance via setup wizard.
        if (!user.mustChangePassword && !user.termsAccepted && !isOnSetupWizard) {
          debugPrint('[ROUTE_REDIRECT] → terms not accepted, → setup wizard');
          return AppRoutes.setupWizard;
        }

        // 3a. A management screen this person has no grant for (typed address, bookmark, refresh) or another
        // role's dashboard goes to their own home. See core/navigation/route_access.dart.
        if (!user.mustChangePassword && user.termsAccepted && !isOnLogin && !isOnSplash &&
            !isOnChangePassword && !isOnSetupWizard && !isOnBiometricLock) {
          final denial = routeDenial(
            path: path,
            home: userRoleHome(user),
            platformAdmin: user.isPlatformAdmin,
            granted: grantsUserId == user.id ? grantedForms : null,
            officerReports: AppEdition.isOfficer(user),
            approver: AppEdition.isApprover(user),
          );
          if (denial != null) {
            debugPrint('[ROUTE_REDIRECT] → no grant for $path, → ${denial.location}');
            if (denial.notify) routeDeniedSignal.value++;
            return denial.location;
          }
        }

        // 3. Once setup is complete, redirect away from auth/setup screens —
        // restoring a pending deep link (see _pendingDeepLink) if one was
        // captured, instead of always landing on the generic role home.
        if (!user.mustChangePassword && user.termsAccepted &&
            (isOnLogin || isOnSplash || isOnChangePassword || isOnSetupWizard ||
                isOnBiometricLock)) {
          final deepLink = _pendingDeepLink;
          _pendingDeepLink = null;
          final isDeepLinkUsable = deepLink != null &&
              deepLink != AppRoutes.login &&
              deepLink != AppRoutes.splash &&
              deepLink != AppRoutes.changePassword &&
              deepLink != AppRoutes.setupWizard &&
              deepLink != AppRoutes.biometricLock &&
              deepLink != AppRoutes.registerSociety &&
              deepLink != AppRoutes.trialSuccess;
          final home = isDeepLinkUsable ? deepLink : userRoleHome(user);
          debugPrint('[ROUTE_REDIRECT] → '
              '${isDeepLinkUsable ? "restored deep link" : "role home"}: $home');
          return home;
        }
      }

      debugPrint('[ROUTE_REDIRECT] → null (no redirect)');
      return null;
    },

    routes: [
      GoRoute(path: AppRoutes.splash, builder: (_, __) => const SplashScreen()),
      GoRoute(path: AppRoutes.login,  builder: (_, __) => const LoginScreen()),
      GoRoute(path: AppRoutes.changePassword,
          builder: (_, __) => const ChangePasswordScreen()),
      GoRoute(path: AppRoutes.biometricLock,
          builder: (_, __) => const BiometricLockScreen()),
      // Onboarding wizard (auth-gated; redirect target for new users)
      GoRoute(
        path: AppRoutes.setupWizard,
        builder: (_, __) => const SetupWizardScreen(),
      ),
      GoRoute(
        path: AppRoutes.registerSociety,
        builder: (_, __) => const RegisterSocietyScreen(),
      ),
      GoRoute(
        path: AppRoutes.trialSuccess,
        builder: (_, state) => pageWithRecord<RegistrationResult>(
            state.extra, (result) => TrialSuccessScreen(result: result), () => const LoginScreen()),
      ),
      // Every signed-in page renders inside AppShell, which adds the
      // desktop sidebar and top bar on wide screens (web ERP layout) and is
      // a pass-through on phones.
      ShellRoute(
        builder: (_, state, child) => RouteDeniedListener(child: AppShell(location: state.uri.path, child: child)),
        routes: [
          GoRoute(path: AppRoutes.home, redirect: (_, __) {
            if (authState is AuthAuthenticated) {
              return userRoleHome((authState as AuthAuthenticated).user);
            }
            return AppRoutes.login;
          }),
          GoRoute(path: AppRoutes.hub,
              builder: (_, state) => MenuHubScreen(slug: state.pathParameters['section'] ?? '')),
          GoRoute(path: AppRoutes.adminHome,
              builder: (_, __) => const AdminDashboardScreen()),
          GoRoute(path: AppRoutes.committeeHome,
              builder: (_, __) => const CommitteeDashboardScreen()),
          GoRoute(path: AppRoutes.residentHome,
              builder: (_, __) => const ResidentDashboardScreen()),
          GoRoute(path: AppRoutes.officeHome,
              builder: (_, __) => const OfficeDashboardScreen()),
          GoRoute(path: AppRoutes.securityHome,
              builder: (_, __) => const SecurityDashboardScreen()),
          GoRoute(path: AppRoutes.managerHome,
              builder: (_, __) => const ManagerDashboardScreen()),
          GoRoute(path: AppRoutes.supervisorHome,
              builder: (_, __) => const SupervisorDashboardScreen()),
          GoRoute(path: AppRoutes.staffHome,
              builder: (_, __) => const StaffHomeScreen()),
          GoRoute(
            path: AppRoutes.staffApprovals,
            builder: (_, state) {
              final extra = state.extra;
              final String societyId;
              final String? department;
              if (extra is Map<String, dynamic>) {
                societyId  = extra['societyId'] as String? ?? sessionSocietyId();
                department = extra['department'] as String?;
              } else {
                societyId  = extra as String? ?? sessionSocietyId();
                department = null;
              }
              return AttendanceApprovalScreen(societyId: societyId, department: department);
            },
          ),
          GoRoute(
            path: AppRoutes.activeDevices,
            builder: (_, __) => const ActiveDevicesScreen(),
          ),
          GoRoute(
            path: AppRoutes.parkingGateCheck,
            builder: (_, __) => const GateCheckScreen(),
          ),
          GoRoute(
            path: AppRoutes.parkingManagement,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!user.isAdmin && !user.isCommittee) return AppRoutes.staffHome;
              }
              return null;
            },
            builder: (_, __) => const ParkingManagementScreen(),
          ),
          GoRoute(
            path: AppRoutes.staffAssignDuty,
            builder: (_, state) {
              final extra = state.extra as Map<String, dynamic>? ?? {};
              return DutyAssignScreen(
                societyId: extra['societyId'] as String? ?? '',
                preSelectedStaffId: extra['staffId'] as String?,
              );
            },
          ),
          GoRoute(
            path: AppRoutes.staffPaperSheet,
            builder: (_, state) {
              final extra = state.extra as Map<String, dynamic>? ?? {};
              return PaperSheetEntryScreen(
                societyId: extra['societyId'] as String? ?? sessionSocietyId(),
                staffId: extra['staffId'] as String? ?? '',
                staffName: extra['staffName'] as String? ?? 'Staff',
                date: DateTime.tryParse(extra['date'] as String? ?? '') ?? DateTime.now(),
              );
            },
          ),
          GoRoute(
            path: AppRoutes.staffDutyOverview,
            builder: (_, state) => DutyOverviewScreen(
              societyId: state.extra as String? ?? sessionSocietyId(),
            ),
          ),
          GoRoute(path: AppRoutes.staffAttendanceLocation,
              builder: (_, __) => const AttendanceLocationScreen()),
          GoRoute(
            path: AppRoutes.staffAttendanceCorrections,
            builder: (_, state) => AttendanceCorrectionScreen(
              societyId: state.extra as String? ?? sessionSocietyId(),
            ),
          ),
          GoRoute(
            path: AppRoutes.staffList,
            builder: (_, state) {
              final dept = state.uri.queryParameters['department'];
              return StaffListScreen(filterDepartment: dept);
            },
          ),
          // Staff Master CRUD — literal /add before parameterised /:staffId/*
          GoRoute(
            path: AppRoutes.staffAdd,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!user.isAdmin && !user.isCommittee && !user.isManager) return AppRoutes.staffHome;
              }
              return null;
            },
            builder: (_, __) => const StaffAddScreen(),
          ),
          GoRoute(
            path: AppRoutes.staffImport,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!user.isAdmin && !user.isCommittee && !user.isManager) return AppRoutes.staffHome;
              }
              return null;
            },
            builder: (_, __) => const StaffImportScreen(),
          ),
          GoRoute(
            path: AppRoutes.staffDetail,
            redirect: (_, state) => backToListWithoutRecord(state, AppRoutes.staffList),
            builder: (_, state) => pageWithRecord<StaffEntity>(
                state.extra, (staff) => StaffDetailScreen(staff: staff), () => const StaffListScreen()),
          ),
          GoRoute(
            path: AppRoutes.staffEdit,
            redirect: (_, state) {
              if (state.extra == null) return AppRoutes.staffList;
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!user.isAdmin && !user.isCommittee && !user.isManager) return AppRoutes.staffHome;
              }
              return null;
            },
            builder: (_, state) => pageWithRecord<StaffEntity>(
                state.extra, (staff) => StaffEditScreen(staff: staff), () => const StaffListScreen()),
          ),
          GoRoute(
            path: AppRoutes.staffAttendance,
            builder: (_, state) => AttendanceScreen(
              staffId: state.pathParameters['staffId']!,
            ),
          ),
          GoRoute(
            path: AppRoutes.staffDuties,
            builder: (_, state) => DutiesScreen(
                staffId: state.pathParameters['staffId']!),
          ),
          GoRoute(
            path: AppRoutes.staffHandover,
            builder: (_, state) => HandoverScreen(
              staffId: state.pathParameters['staffId']!,
              societyId: state.extra as String? ?? sessionSocietyId(),
            ),
          ),
          // Visitor routes (specific paths before parameterised)
          GoRoute(
            path: AppRoutes.visitorsCreate,
            builder: (_, state) {
              // The extra is the society id, or a past visitor being invited again.
              final extra = state.extra;
              return CreateVisitorScreen(
                societyId: (extra is String ? extra : null) ??
                    (extra is VisitorEntity ? extra.societyId : null) ??
                    state.uri.queryParameters['societyId'] ?? sessionSocietyId(),
                repeatFrom: extra is VisitorEntity ? extra : null,
              );
            },
          ),
          GoRoute(
            path: AppRoutes.visitorsMy,
            builder: (_, __) => const VisitorListScreen(isMy: true),
          ),
          GoRoute(
            path: AppRoutes.visitorsPending,
            builder: (_, __) => const VisitorApprovalsScreen(),
          ),
          GoRoute(
            path: AppRoutes.visitorsSociety,
            builder: (_, state) => VisitorListScreen(
              isMy: false,
              societyId: state.pathParameters['societyId']!,
              initialTab: state.uri.queryParameters['tab'] == 'inside' ? 1 : 0,
              verifyOnOpen: state.uri.queryParameters['verify'] == '1',
            ),
          ),
          // Notice board (everyone) and one notice
          GoRoute(path: AppRoutes.helpAssistant, builder: (_, __) => const HelpAssistantScreen()),
          GoRoute(path: AppRoutes.notices, builder: (_, __) => const NoticesScreen()),
          // Platform console: only for platform admins (the API refuses everyone else anyway)
          for (final (path, builder) in <(String, Widget Function(GoRouterState))>[
            (AppRoutes.platformHome, (_) => const PlatformConsoleScreen()),
            (AppRoutes.platformSociety, (s) => PlatformSocietyScreen(key: ValueKey(s.pathParameters['id']), societyId: s.pathParameters['id']!)),
          ])
            GoRoute(
              path: path,
              redirect: (_, __) {
                if (authState is AuthAuthenticated) {
                  final user = (authState as AuthAuthenticated).user;
                  if (!user.isPlatformAdmin) return userRoleHome(user);
                }
                return null;
              },
              builder: (_, s) => builder(s),
            ),
          // Stores: consumables, stock in, issue to staff, returns
          GoRoute(path: AppRoutes.shops, builder: (_, __) => const ShopsScreen()),
          GoRoute(path: AppRoutes.shareRegister, builder: (_, __) => const ShareRegisterScreen()),
          GoRoute(path: AppRoutes.transfers, builder: (_, __) => const TransfersScreen()),
          GoRoute(path: AppRoutes.agm, builder: (_, __) => const AgmScreen()),
          GoRoute(path: AppRoutes.payroll, builder: (_, __) => const PayrollScreen()),
          GoRoute(path: AppRoutes.structuralAudit, builder: (_, __) => const StructuralAuditScreen()),
          GoRoute(path: AppRoutes.specialLevy, builder: (_, __) => const LevyScreen()),
          GoRoute(path: AppRoutes.duesRecovery, builder: (_, __) => const DuesRecoveryScreen()),
          GoRoute(path: AppRoutes.fdRegister, builder: (_, __) => const FdRegisterScreen()),
          GoRoute(path: AppRoutes.chequeRegister, builder: (_, __) => const ChequeRegisterScreen()),
          GoRoute(path: AppRoutes.automation, builder: (_, __) => const AutomationScreen()),
          GoRoute(path: AppRoutes.meetings, builder: (_, __) => const MeetingsScreen()),
          GoRoute(path: AppRoutes.committee, builder: (_, __) => const CommitteeScreen()),
          GoRoute(path: AppRoutes.managerChecklist, builder: (_, __) => const ManagerChecklistScreen()),
          GoRoute(path: AppRoutes.polls, builder: (_, __) => const PollsScreen()),
          GoRoute(path: AppRoutes.documents, builder: (_, __) => const DocumentsScreen()),
          GoRoute(path: AppRoutes.approvals, builder: (_, __) => const ApprovalsHubScreen()),
          GoRoute(path: AppRoutes.leaveApprovals, builder: (_, __) => const LeaveApprovalsScreen()),
          GoRoute(path: AppRoutes.certificates, builder: (_, __) => const CertificatesScreen()),
          GoRoute(path: AppRoutes.parcels, builder: (_, __) => const ParcelsScreen()),
          GoRoute(path: AppRoutes.domesticHelp, builder: (_, __) => const DomesticHelpScreen()),
          GoRoute(path: AppRoutes.shopsImport, builder: (_, __) => const ShopsImportScreen()),
          GoRoute(path: AppRoutes.advanceImport, builder: (_, __) => const AdvanceImportScreen()),
          GoRoute(path: AppRoutes.flatPossessionImport, builder: (_, __) => const FlatPossessionImportScreen()),
          GoRoute(path: AppRoutes.lightsCheck, builder: (_, __) => const LightsCheckScreen()),
          GoRoute(
              path: AppRoutes.shifting,
              builder: (_, state) => ShiftingListScreen(initialTab: state.uri.queryParameters['tab'])),
          GoRoute(path: AppRoutes.shiftingMine, builder: (_, __) => const ShiftingListScreen(mine: true)),
          GoRoute(path: AppRoutes.shiftingNew, builder: (_, __) => const ShiftingFormScreen()),
          GoRoute(path: AppRoutes.shiftingRegister, builder: (_, __) => const ShiftingRegisterScreen()),
          GoRoute(path: AppRoutes.shiftingSettings, builder: (_, __) => const ShiftingSettingsScreen()),
          GoRoute(
              path: AppRoutes.shiftingRequest,
              builder: (_, state) => ShiftingRequestScreen(
                  key: ValueKey(state.pathParameters['id']), requestId: state.pathParameters['id']!)),
          GoRoute(path: AppRoutes.stores, builder: (_, __) => const StoresScreen()),
          GoRoute(
            path: AppRoutes.storeItem,
            builder: (_, state) => StoreItemScreen(key: ValueKey(state.pathParameters['id']), itemId: state.pathParameters['id']!),
          ),
          // Amenities: book a time (everyone); the committee sets them up on the amenity's own page
          GoRoute(
            path: AppRoutes.amenities,
            builder: (_, state) => AmenitiesScreen(openRequests: state.uri.queryParameters['tab'] == 'requests'),
          ),
          GoRoute(
            path: AppRoutes.amenityDetail,
            builder: (_, state) => AmenityDetailScreen(key: ValueKey(state.pathParameters['id']), amenityId: state.pathParameters['id']!),
          ),
          GoRoute(
            path: AppRoutes.noticeDetail,
            builder: (_, state) => NoticeDetailScreen(key: ValueKey(state.pathParameters['id']), noticeId: state.pathParameters['id']!),
          ),
          // Complaint routes (literal 'create' and 'society' before :complaintId)
          GoRoute(
            path: AppRoutes.complaints,
            builder: (_, __) => const ComplaintListScreen(isMy: true),
          ),
          GoRoute(
            path: AppRoutes.complaintsCreate,
            builder: (_, state) => CreateComplaintScreen(
              societyId: state.uri.queryParameters['societyId'] ?? '',
            ),
          ),
          GoRoute(
            path: AppRoutes.complaintsAssigned,
            builder: (_, __) =>
                const ComplaintListScreen(isMy: false, assignedToMe: true),
          ),
          GoRoute(
            path: AppRoutes.complaintsSociety,
            builder: (_, state) => ComplaintListScreen(
              isMy: false,
              societyId: state.pathParameters['societyId']!,
            ),
          ),
          GoRoute(
            path: AppRoutes.complaintsDetail,
            builder: (_, state) => ComplaintDetailScreen(
              complaintId: state.pathParameters['complaintId']!,
            ),
          ),
          // Users & Roles (literal 'create' before :userId)
          GoRoute(
            path: AppRoutes.usersList,
            builder: (_, __) => const UserListScreen(),
          ),
          GoRoute(
            path: AppRoutes.usersCreate,
            builder: (_, __) => const CreateUserScreen(),
          ),
          GoRoute(
            path: AppRoutes.passwordResetRequests,
            builder: (_, __) => const PasswordResetRequestsScreen(),
          ),
          GoRoute(
            path: AppRoutes.usersEdit,
            redirect: (_, state) => backToListWithoutRecord(
                state, AppRoutes.usersDetail.replaceFirst(':userId', state.pathParameters['userId']!)),
            builder: (_, state) => pageWithRecord<AdminUserModel>(state.extra, (user) => EditUserScreen(user: user),
                () => UserDetailScreen(userId: state.pathParameters['userId']!)),
          ),
          GoRoute(
            path: AppRoutes.usersRoles,
            redirect: (_, state) => backToListWithoutRecord(
                state, AppRoutes.usersDetail.replaceFirst(':userId', state.pathParameters['userId']!)),
            builder: (_, state) => pageWithRecord<AdminUserModel>(state.extra, (user) => RoleAssignmentScreen(user: user),
                () => UserDetailScreen(userId: state.pathParameters['userId']!)),
          ),
          GoRoute(
            path: AppRoutes.usersDetail,
            builder: (_, state) =>
                UserDetailScreen(userId: state.pathParameters['userId']!),
          ),
          GoRoute(
            path: AppRoutes.roles,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!user.isAdmin) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const RolesScreen(),
          ),
          GoRoute(
            // Society Admin only: it reverses entries. Everyone else is sent home.
            path: AppRoutes.duplicateCheck,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!user.isAdmin) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const DuplicateCheckScreen(),
          ),
          GoRoute(
            path: AppRoutes.permissionMatrix,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!user.isAdmin) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const PermissionMatrixScreen(),
          ),
          GoRoute(
            path: AppRoutes.formsMatrix,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!user.isAdmin) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const FormsMatrixScreen(),
          ),
          GoRoute(
            path: AppRoutes.checklistTemplates,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!(user.isAdminOrCommittee || user.isManager)) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const ChecklistTemplatesScreen(),
          ),
          GoRoute(
            path: AppRoutes.onlinePayments,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!(user.isAdminOrCommittee || user.isManager)) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const OnlinePaymentsListScreen(),
          ),
          // One Bank Reconciliation: the books against the bank statement, under Accounts. The old Billing address opens it.
          GoRoute(path: AppRoutes.bankReconciliation, redirect: (_, __) => AppRoutes.accountsBankRecon),
          GoRoute(
            path: AppRoutes.vendorBills,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!(user.isAdminOrCommittee || user.isManager)) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const VendorBillsScreen(),
          ),
          GoRoute(
            path: AppRoutes.payVendorBills,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!(user.isAdminOrCommittee || user.isManager)) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, s) => PayVendorBillsScreen(
                key: ValueKey(s.uri.queryParameters['vendor']), initialVendorId: s.uri.queryParameters['vendor']),
          ),
          for (final (path, builder) in <(String, Widget Function(GoRouterState))>[
            (AppRoutes.assets, (_) => const AssetsScreen()),
            (AppRoutes.assetsImport, (_) => const AssetsImportScreen()),
            (AppRoutes.assetDetail, (s) => AssetDetailScreen(key: ValueKey(s.pathParameters['id']), assetId: s.pathParameters['id']!)),
            (AppRoutes.vendorsWork, (_) => const VendorsWorkScreen()),
            (AppRoutes.vendorMaster, (_) => const VendorMasterScreen()),
            (AppRoutes.vendorsImport, (_) => const VendorsImportScreen()),
            (AppRoutes.vendorTdsReview, (_) => const VendorTdsReviewScreen()),
            (AppRoutes.vendorTdsRules, (_) => const TdsRulesScreen()),
            (AppRoutes.vendorTdsRegister, (_) => const TdsRegisterScreen()),
            (AppRoutes.workOrderDetail, (s) => WorkOrderDetailScreen(workOrderId: s.pathParameters['id']!)),
            (AppRoutes.contractDetail, (s) => ContractDetailScreen(contractId: s.pathParameters['id']!)),
          ])
            GoRoute(
              path: path,
              redirect: (_, __) {
                if (authState is AuthAuthenticated) {
                  final user = (authState as AuthAuthenticated).user;
                  if (!(user.isAdminOrCommittee || user.isManager)) return userRoleHome(user);
                }
                return null;
              },
              builder: (_, s) => builder(s),
            ),
          // The society's books — Admin, committee and Manager.
          for (final (path, builder) in <(String, Widget Function(GoRouterState))>[
            (AppRoutes.accounts, (_) => const AccountsScreen()),
            (AppRoutes.accountsChart, (_) => const ChartOfAccountsScreen()),
            (AppRoutes.accountsDayBook, (_) => const DayBookScreen()),
            (AppRoutes.accountsExpenseNew, (s) {
              // A caller (a logged service, say) can hand over an amount and note to start from.
              final given = s.extra is Map ? s.extra as Map : const {};
              return ExpenseFormScreen(
                  initialAmount: (given['amount'] as num?)?.toDouble(), initialNote: given['note'] as String?);
            }),
            (AppRoutes.accountsGateway, (_) => const AccountsGatewayScreen()),
            (AppRoutes.accountsExpenses, (_) => const ExpensesByElementScreen()),
            (AppRoutes.accountsExpensesMonthly, (_) => const ElementMonthlyScreen()),
            (AppRoutes.accountsRecurring, (_) => const RecurringExpensesScreen()),
            (AppRoutes.accountsMembers, (_) => const MembersLedgerScreen()),
            (AppRoutes.accountsCashBook, (_) => const CashBankBookScreen()),
            (AppRoutes.accountsBankRecon, (_) => const BankReconciliationStatementScreen()),
            (AppRoutes.accountsInvoices, (_) => const InvoiceRegisterScreen()),
            (AppRoutes.accountsBills, (_) => const BillsRegisterScreen()),
            (AppRoutes.accountsRegisters, (_) => const RegistersHubScreen()),
            (AppRoutes.accountsRegisterRental, (_) => const MoreRegisterScreen(kind: 'rental')),
            (AppRoutes.accountsRegisterReceipts, (_) => const MoreRegisterScreen(kind: 'receipts')),
            (AppRoutes.accountsRegisterAttendance, (_) => const MoreRegisterScreen(kind: 'attendance')),
            (AppRoutes.accountsRegisterPettyCash, (_) => const MoreRegisterScreen(kind: 'petty_cash')),
            (AppRoutes.accountsRegisterExpenses, (_) => const MoreRegisterScreen(kind: 'expenses')),
            (AppRoutes.accountsTdsLedger, (_) => const TdsLedgerScreen()),
            (AppRoutes.accountsDeveloperAdvance, (_) => const DeveloperAdvanceScreen()),
            (AppRoutes.accountsDepreciation, (_) => const DepreciationScreen()),
            (AppRoutes.accountsPettyCash, (_) => const PettyCashScreen()),
            (AppRoutes.accountsReceivable, (_) => const OutstandingScreen(initialKind: 'receivable')),
            (AppRoutes.accountsPayable, (_) => const OutstandingScreen(initialKind: 'payable')),
            (AppRoutes.accountsApprovals, (_) => const ApprovalsScreen()),
            (AppRoutes.accountsAgent, (_) => const AccountsAgentDashboardScreen()),
            (AppRoutes.accountsAgentFindings, (s) => AgentFindingsScreen(
                initialSeverity: s.uri.queryParameters['severity'], initialStatus: s.uri.queryParameters['status'],
                initialSection: s.uri.queryParameters['section'], title: s.uri.queryParameters['title'])),
            (AppRoutes.accountsAgentFinding, (s) => AgentFindingDetailScreen(findingId: s.pathParameters['id']!)),
            (AppRoutes.accountsAgentApprovals, (_) => const AgentApprovalsScreen()),
            (AppRoutes.accountsAgentProposal, (s) => AgentProposalScreen(proposalId: s.pathParameters['id']!)),
            (AppRoutes.accountsAgentLearning, (_) => const AgentLearningScreen()),
            (AppRoutes.accountsAgentCompliance, (_) => const ComplianceHubScreen()),
            (AppRoutes.accountsAgentLegalLibrary, (_) => const LegalLibraryScreen()),
            (AppRoutes.accountsAgentContractReview, (_) => const ContractReviewScreen()),
            (AppRoutes.accountsAgentSocietyRuleNew, (_) => const SocietyRuleFormScreen()),
            (AppRoutes.accountsAgentLedgerMap, (_) => const LedgerMapScreen()),
            (AppRoutes.accountsAgentRuleRevise, (s) => RuleRevisionScreen(ruleId: s.pathParameters['id']!)),
            (AppRoutes.accountsAgentResolutions, (_) => const ResolutionsScreen()),
            (AppRoutes.accountsAgentStatutory, (_) => const StatutoryCalendarScreen()),
            (AppRoutes.accountsAgentRecovery, (_) => const RecoveryScreen()),
            (AppRoutes.accountsAgentAsk, (_) => const AgentAskScreen()),
            (AppRoutes.accountsAgentChat, (_) => const AgentChatListScreen()),
            (AppRoutes.accountsAgentChatOne, (s) => AgentChatScreen(key: ValueKey('chat/${s.pathParameters['id']}'), conversationId: s.pathParameters['id']!)),
            (AppRoutes.accountsAgentEntryDraft, (_) => const AgentEntryDraftScreen()),
            (AppRoutes.accountsAgentNotices, (_) => const AgentNoticeDraftScreen()),
            (AppRoutes.accountsVoucherNew, (s) {
              final type = s.uri.queryParameters['type'] ?? 'receipt';
              return VoucherFormScreen(key: ValueKey(type), type: type);
            }),
            (
              AppRoutes.accountsVoucherEdit,
              (s) => VoucherFormScreen(
                  key: ValueKey('edit/${s.pathParameters['voucherId']}'),
                  type: 'receipt',
                  voucherId: s.pathParameters['voucherId']),
            ),
            (
              AppRoutes.accountsLedger,
              (s) => LedgerStatementScreen(
                    accountId: s.pathParameters['accountId']!,
                    flatId: s.uri.queryParameters['flat'],
                    vendorId: s.uri.queryParameters['vendor'],
                    title: s.uri.queryParameters['title'],
                    from: DateTime.tryParse(s.uri.queryParameters['from'] ?? ''),
                    to: DateTime.tryParse(s.uri.queryParameters['to'] ?? ''),
                  ),
            ),
            (AppRoutes.accountsStatements, (_) => const FinancialStatementsScreen()),
            (AppRoutes.defaulters, (_) => const DefaultersScreen()),
            (AppRoutes.advanceReport, (_) => const AdvanceReportScreen()),
            (
              AppRoutes.accountsReport,
              (s) {
                final report = s.pathParameters['report']!;
                final fy = s.uri.queryParameters['fy'] ?? '';
                return FinancialReportScreen(key: ValueKey('$report/$fy'), report: report, fy: fy);
              },
            ),
          ])
            GoRoute(
              path: path,
              redirect: (_, __) {
                if (authState is AuthAuthenticated) {
                  final user = (authState as AuthAuthenticated).user;
                  if (!(user.isAdminOrCommittee || user.isManager)) return userRoleHome(user);
                }
                return null;
              },
              // The Accounts Agent screens wear their own dark command-deck theme.
              builder: (_, state) => path.startsWith(AppRoutes.accountsAgent) ? AgentHud(child: builder(state)) : builder(state),
            ),
          GoRoute(
            path: AppRoutes.maintenanceBilling,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!(user.isAdminOrCommittee || user.isManager)) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const MaintenanceBillingScreen(),
          ),
          GoRoute(
            path: AppRoutes.billEstimate,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!(user.isAdminOrCommittee || user.isManager)) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const BillEstimateScreen(),
          ),
          GoRoute(
            path: AppRoutes.creditNotes,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!(user.isAdminOrCommittee || user.isManager)) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const CreditNotesScreen(),
          ),
          GoRoute(
            path: AppRoutes.maintenanceElements,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!(user.isAdminOrCommittee || user.isManager)) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const MaintenanceElementsScreen(),
          ),
          GoRoute(
            path: AppRoutes.myBills,
            builder: (_, __) => const MyBillsScreen(),
          ),
          GoRoute(
            path: AppRoutes.myLedger,
            builder: (_, __) => const MyLedgerScreen(),
          ),
          GoRoute(path: AppRoutes.gym, builder: (_, __) => const GymDeskScreen()),
          GoRoute(path: AppRoutes.gymCheckIn, builder: (_, __) => const GymCheckInScreen()),
          GoRoute(path: AppRoutes.gymReport, builder: (_, __) => const GymReportScreen()),
          // Society Settings
          GoRoute(
            path: AppRoutes.societySettings,
            redirect: (_, __) {
              if (authState is AuthAuthenticated) {
                final user = (authState as AuthAuthenticated).user;
                if (!user.isAdminOrCommittee) return userRoleHome(user);
              }
              return null;
            },
            builder: (_, __) => const SocietySettingsScreen(),
          ),
          // Society Structure — Wings
          GoRoute(
            path: AppRoutes.wingsList,
            builder: (_, __) => const WingListScreen(),
          ),
          GoRoute(
            path: AppRoutes.wingForm,
            builder: (_, state) =>
                WingFormScreen(wing: state.extra as WingModel?),
          ),
          // Society Structure — Floors (nested under wing)
          GoRoute(
            path: AppRoutes.floorsByWing,
            redirect: (_, state) => backToListWithoutRecord(state, AppRoutes.wingsList),
            builder: (_, state) => pageWithRecord<WingModel>(
                state.extra, (wing) => FloorListScreen(wing: wing), () => const WingListScreen()),
          ),
          GoRoute(
            path: AppRoutes.floorForm,
            redirect: (_, state) => backToListWithoutRecord(state, AppRoutes.wingsList),
            builder: (_, state) => pageWithRecord<Map<String, dynamic>>(
                state.extra,
                (extra) => FloorFormScreen(wing: extra['wing'] as WingModel, floor: extra['floor'] as FloorModel?),
                () => const WingListScreen()),
          ),
          // Society Structure — Flats
          GoRoute(
            path: AppRoutes.flatsList,
            builder: (_, __) => const FlatListScreen(),
          ),
          GoRoute(
            path: AppRoutes.flatsByWing,
            builder: (_, state) {
              final extra = state.extra as Map<String, dynamic>?;
              return FlatListScreen(
                filterWing:  extra?['wing'] as WingModel?,
                filterFloor: extra?['floor'] as FloorModel?,
              );
            },
          ),
          GoRoute(
            path: AppRoutes.flatDetail,
            redirect: (_, state) => backToListWithoutRecord(state, AppRoutes.flatsList),
            builder: (_, state) => pageWithRecord<FlatModel>(
                state.extra, (flat) => FlatDetailScreen(flat: flat), () => const FlatListScreen()),
          ),
          GoRoute(
            path: AppRoutes.flatForm,
            builder: (_, state) {
              final extra = state.extra as Map<String, dynamic>?;
              return FlatFormScreen(
                flat:         extra?['flat'] as FlatModel?,
                defaultWing:  extra?['wing'] as WingModel?,
                defaultFloor: extra?['floor'] as FloorModel?,
              );
            },
          ),
          // Society Structure wizard (wings/floors/flats setup)
          GoRoute(
            path: AppRoutes.structureWizard,
            builder: (_, __) => const structure_wizard.SetupWizardScreen(),
          ),
          // Resident Master (Phase M1.4) — literal paths before /form and /detail
          // carry all state via `extra` (mirrors the Flat routes above), so no
          // path-parameter ordering conflicts.
          GoRoute(
            path: AppRoutes.residentsList,
            builder: (_, state) {
              final extra = state.extra as Map<String, dynamic>?;
              return ResidentListScreen(filterFlat: extra?['flat'] as FlatModel?);
            },
          ),
          GoRoute(
            path: AppRoutes.residentDetail,
            redirect: (_, state) => backToListWithoutRecord(state, AppRoutes.residentsList),
            builder: (_, state) => pageWithRecord<ResidentModel>(state.extra,
                (resident) => ResidentDetailScreen(resident: resident), () => const ResidentListScreen()),
          ),
          GoRoute(
            path: AppRoutes.residentForm,
            builder: (_, state) {
              final extra = state.extra as Map<String, dynamic>?;
              return ResidentFormScreen(
                resident: extra?['resident'] as ResidentModel?,
                defaultFlat: extra?['flat'] as FlatModel?,
              );
            },
          ),
          GoRoute(
            path: AppRoutes.residentLoginStatus,
            builder: (_, __) => const ResidentLoginStatusScreen(),
          ),
          GoRoute(
            path: AppRoutes.residentImport,
            builder: (_, __) => const ResidentImportScreen(),
          ),
          GoRoute(
            path: AppRoutes.familyImport,
            builder: (_, __) => const FlatPeopleImportScreen(spec: familyImportSpec),
          ),
          GoRoute(
            path: AppRoutes.vehiclesImport,
            builder: (_, __) => const FlatPeopleImportScreen(spec: vehiclesImportSpec),
          ),
          GoRoute(
            path: AppRoutes.myHome,
            builder: (_, __) => const MyHomeScreen(),
          ),
          GoRoute(
            path: AppRoutes.editMyProfile,
            builder: (_, __) => const EditMyProfileScreen(),
          ),
          GoRoute(
            path: AppRoutes.pendingResidentChanges,
            builder: (_, __) => const PendingResidentChangesScreen(),
          ),
          GoRoute(
            path: AppRoutes.tenantsList,
            builder: (_, state) {
              final extra = state.extra as Map<String, dynamic>?;
              return TenantListScreen(filterFlat: extra?['flat'] as FlatModel?);
            },
          ),
          GoRoute(
            path: AppRoutes.tenantsImport,
            builder: (_, __) => const TenantImportScreen(),
          ),
          GoRoute(
            path: AppRoutes.tenantDetail,
            redirect: (_, state) => backToListWithoutRecord(state, AppRoutes.tenantsList),
            builder: (_, state) => pageWithRecord<TenantModel>(
                state.extra, (tenant) => TenantDetailScreen(tenant: tenant), () => const TenantListScreen()),
          ),
          GoRoute(
            path: AppRoutes.tenantForm,
            builder: (_, state) {
              final extra = state.extra as Map<String, dynamic>?;
              return TenantFormScreen(
                tenant: extra?['tenant'] as TenantModel?,
                defaultFlat: extra?['flat'] as FlatModel?,
              );
            },
          ),
        ],
      ),
    ],
    errorBuilder: (context, state) {
      final auth = authState;
      return RouteErrorScreen(
        location: state.uri.toString(),
        error: state.error,
        home: auth is AuthAuthenticated ? userRoleHome(auth.user) : AppRoutes.login,
        onSignInAgain: () => ref.read(authProvider.notifier).logout(),
      );
    },
  );

  ref.onDispose(() {
    router.dispose();
    refresh.dispose();
  });
  return router;
});

/// Public (not library-private) so setup_wizard_screen.dart's post-onboarding
/// redirect can reuse the exact same priority order instead of maintaining a
/// second switch on `primaryRole` — that duplicate previously routed a
/// freshly-provisioned "Security Staff" user (which matches `isSecurity` in
/// `primaryRole`, checked there before `isStaff`) to the Security dashboard
/// instead of Staff Home on first login, with no way to reach Attendance
/// until the app was restarted and this router's redirect re-fired.
String userRoleHome(UserEntity user, {bool? fieldEdition}) {
  if (user.isPlatformAdmin) return AppRoutes.platformHome;
  // In the phone build the office dashboards are web screens: an approver lands on Approvals, or on their own flat's
  // dashboard (with an Approvals tab) if they also live in the society.
  if ((fieldEdition ?? AppEdition.isField) && AppEdition.isApprover(user)) {
    return user.hasFlat ? AppRoutes.residentHome : AppRoutes.approvals;
  }
  if (user.isAdmin) return AppRoutes.adminHome;
  if (user.isCommittee) return AppRoutes.committeeHome;
  final roles = user.roles;
  // Specific staff hierarchy roles — checked before generic contains() guards
  if (roles.any((r) => r == 'Manager')) return AppRoutes.managerHome;
  // The Security Supervisor runs the gate, so lands on the Security dashboard (which also carries the team shortcuts).
  // This must come before the generic Supervisor check: every canonical security role contains "Supervisor" or
  // "Staff", so the isSecurity fallback below is only ever reached by a custom role named like "Security".
  if (roles.any((r) => r.contains('Security') && r.contains('Supervisor'))) return AppRoutes.securityHome;
  if (roles.any((r) => r.contains('Supervisor'))) return AppRoutes.supervisorHome;
  if (roles.any((r) => r.contains('Staff') || r == 'Gym Trainer' || r.contains('Trainer'))) {
    return AppRoutes.staffHome;
  }
  if (user.isSecurity) return AppRoutes.securityHome;
  // The flat's dashboard is for the people who live in a flat. Any other role (an accountant, an "Accounts Entry" login, a
  // role the society made up) works for the society and gets the plain home, not a dashboard of flat buttons.
  if (user.hasFlat) return AppRoutes.residentHome;
  return AppRoutes.officeHome;
}

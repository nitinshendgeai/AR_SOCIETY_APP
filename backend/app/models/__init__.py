from app.models.society      import Society, AccountStatus, ACCOUNT_STATUS_TRANSITIONS
from app.models.wing         import Wing
from app.models.floor        import Floor
from app.models.flat         import Flat, FlatType, OccupancyStatus, MaintenanceStatus
# R11 remediation (Revision 18): role templates, provenance ledger and emergency-override tables. Imported before
# role/permission/form because those now carry FKs into this package (source_template_id, originating_grant_event_id).
from app.models.rbac import (
    RoleTemplate, RoleTemplatePermission, RoleTemplateForm,
    PermissionTier, MandatoryApplicabilityRule, UserMandatoryException,
    RoleTemplatePermissionSlot, RolePermissionObligationSlot,
    GrantEvent, GrantEventType,
    EmergencyOverrideActivation, ClearanceState,
    RestorationObligation, RestorationObligationActivation,
)
from app.models.role         import Role
from app.models.permission   import Permission, RolePermission
from app.models.form         import Form, RoleForm
from app.models.society_service import SocietyService
import app.core.rbac_seed  # noqa — registers the Role after_insert auto-grant listeners
from app.models.user         import User, UserRole, UserStatus
from app.models.resident     import Resident, ResidentType, CommunicationPreference
from app.models.resident_edit_request import ResidentEditRequest, ResidentEditRequestStatus
from app.models.resident_family_request import ResidentFamilyRequest
from app.models.tenant       import Tenant, PoliceVerificationStatus
from app.models.tenant_family import TenantFamilyMember
from app.models.vehicle      import Vehicle, VehicleType
from app.models.audit_log    import AuditLog, AuditAction
from app.models.notification import Notification, NotificationChannel, NotificationStatus, NotificationType
from app.models.device_token import DeviceToken
from app.models.password_reset_request import PasswordResetRequest, PasswordResetStatus

# Bill email (a society's mail account and what was sent)
from app.modules.billing.models.email import SocietyEmailSettings, BillEmailLog

# Visitor module
from app.modules.visitor.models.visitor import Gate, Visitor, VisitorVehicle, VisitorLog, VisitorType, VisitorStatus, GateType

# Complaint module
from app.modules.complaint.models.complaint import (
    Complaint, ComplaintComment, ComplaintAttachment,
    ComplaintStatusHistory, ComplaintCategory, ComplaintPriority, ComplaintStatus,
)

# Amenity module
from app.modules.amenity.models.amenity import (
    Amenity, AmenityRule, AmenitySlot, AmenityPricing,
    AmenityBlackoutDate, AmenityBooking, AmenityUsageLog,
    AmenityType, BookingStatus, RuleType,
)

# Shops module
from app.modules.shops.models.shop import Shop

# Share register (certificates, nominees)
from app.modules.shares.models.shares import ShareCertificate, ShareNominee

# Transfer applications (transfer, NOC and share move)
from app.modules.transfers.models.transfers import (
    TransferSettings, TransferApplication, TransferChecklistItem, TransferEvent,
)
from app.modules.agm.models.agm import (
    MeetingRules, MeetingNotice, NoticeDispatch, MeetingProxy, FlatAttendance,
)
from app.modules.payroll.models.payroll import (
    PayrollSettings, StaffAdvance, PayrollRun, Payslip, PayslipAdvanceLine,
)
from app.modules.structural_audit.models.structural_audit import StructuralAudit, StructuralAuditAction
from app.modules.levy.models.levy import LevyPlan, LevyExemption, LevyShare
from app.modules.fd_register.models.fd import FixedDeposit, FdInterest
from app.modules.cheque_register.models.cheque import Cheque, ChequeBook
from app.modules.developer_advance.models.developer_advance import (  # noqa: F401
    Developer, DeveloperAdvanceAdjustment, DeveloperAdvanceBatch, DeveloperAdvanceDocument, DeveloperAdvanceEvent,
    DeveloperAdvanceMovement, DeveloperAdvanceRecord, DeveloperRecovery, DeveloperRecoveryAllocation,
)
from app.modules.dues_recovery.models.dues_recovery import DuesNotice, PaymentPlan, PaymentPlanBill, PaymentPlanInstalment

# Automatic tasks
from app.modules.automation.models.automation import SocietyAutomation, ScheduledJobRun

# Manager checklist
from app.modules.checklist.models.checklist import ChecklistItem, ChecklistLog, ChecklistSignoff

# Governance
from app.modules.governance.models.governance import (
    Meeting, MeetingAttendee, MeetingResolution, Poll, PollOption, PollVote, SocietyDocument,
)

# Certificates
from app.modules.certificates.models.certificates import CertificateRequest
# Shifting charges
from app.modules.shifting.models.shifting import (  # noqa: F401
    ShiftingBillReview, ShiftingDocument, ShiftingPayment, ShiftingRequest, ShiftingSettings,
)

# Gate extras
from app.modules.gate.models.gate import Parcel, DomesticHelp, DomesticHelpFlat, DomesticHelpEntry

# Staff module
from app.modules.staff.models.staff import (
    Staff, StaffDesignation, StaffShift, DutyAssignment,
    StaffAttendance, StaffTask, StaffLeave, StaffWorkLog,
    StaffRoster, StaffLeaveBalance,
    ChecklistTemplate, ChecklistTemplateItem, DutyChecklistItem,
    StaffDepartment, StaffStatus, AttendanceStatus,
    TaskStatus, LeaveType, LeaveStatus, ShiftType, RosterStatus,
)

from app.modules.staff.models.checklist_forms import ChecklistSubmission, ChecklistSubmissionItem
from app.modules.staff.models.daily_checklist import ChecklistTemplateRole, ChecklistTemplateUser, DailyChecklistTick

# Inventory module
from app.modules.inventory.models.inventory import (
    InventoryCategory, InventoryItem, InventoryStock,
    InventoryTransaction, InventoryIssue, InventoryReturn,
    Asset, AssetMaintenance, AssetAMC, AssetUsageLog,
    ItemCategory, UnitType, TransactionType, IssueStatus,
    AssetCategory, AssetStatus, MaintenanceType, MaintenanceStatus,
)

# Light checks
from app.modules.lights.models.lights import LightPoint, LightCheckEntry, CommonArea, CommonAreaItem
from app.modules.gym.models.gym import GymVisit

# Operational models
from app.models.occupancy_log     import OccupancyLog, OccupancyEventType
from app.models.agreement_tracker import AgreementTracker, AgreementStatus

# Payroll readiness models
from app.modules.staff.models.payroll_readiness import (
    StaffSalaryStructure, AttendanceCorrection, MonthlyAttendanceSummary,
    SalaryComponent, PayrollCycle, AttendanceCorrectionStatus,
)

# Parking module models
from app.modules.parking.models.parking import (
    ParkingZone, ParkingFloor, ParkingSlot, ParkingAllocation,
    VisitorParking, ParkingViolation, ParkingAccessLog, ParkingRent,
    SlotType, SlotStatus, AllocationStatus, VisitorParkingStatus,
    ViolationType, AccessType, AccessMethod,
)

# Notice module models
from app.modules.notice.models.notice import (
    Notice, NoticeAcknowledgement, Announcement,
    CommunicationLog, EmergencyAlert,
    NoticeCategory, NoticePriority, NoticeStatus,
    AudienceType, AlertType, AlertStatus,
)

# Billing module models
from app.modules.billing.models.billing import (
    FinancialPeriod, MaintenanceChargeConfig, BillingCycle, MaintenanceCategory,
    MaintenanceBill, InvoiceLineItem, PaymentReceipt,
    DueTracker, PenaltyRule, OnlinePaymentSubmission,
    ChargeType, BillStatus, PaymentMode, PenaltyCalculationType, CycleFrequency,
    ReconciliationStatus, CreditNote, CreditNoteAdjustment,
)

# Vendor module models
from app.modules.vendor.models.vendor import (
    Vendor, VendorService, AMCContract, AMCServiceSchedule,
    ServiceRequest, ServiceVisitLog, VendorInvoice,
    VendorCategory, VendorStatus, ContractStatus, ServiceFrequency,
    ServiceRequestStatus, ServiceRequestPriority, ScheduleStatus,
    ProcurementSettings, WorkOrder, WorkOrderStatus, Quotation,
)

# Accounts module models
from app.modules.accounts.models.entities import Entity, EntityAccount
from app.modules.accounts.models.accounts import (
    Account, AccountGroup, FinancialYearClosing, Voucher, VoucherDocument, VoucherEntry, RecurringExpense,
    RecurringExpenseRun,
)

# Handover models
from app.modules.staff.models.attendance_geo import AttendanceGeoEvent, AttendanceGeoSettings, AttendanceGeoSpot
from app.modules.staff.models.handover import (
    StaffHandover, HandoverItem,
    HandoverStatus, HandoverItemType, HANDOVER_TRANSITIONS,
)

# Signed-in devices
from app.models.user_session import UserSession  # noqa: F401

from app.modules.accounts.models.posting_errors import AccountingPostingError
from app.modules.accounts.models.depreciation import AssetDepreciation, DepreciationRule

# Accounts Agent (audit & monitoring of the books)
import app.modules.accounts_agent.models.agent  # noqa: F401
import app.modules.accounts_agent.models.chat  # noqa: F401  (assistant conversations)
import app.modules.duplicates.models.duplicates  # noqa: F401
import app.modules.accounts_agent.legal.models  # noqa: F401  (legal & bye-law registry)
from app.modules.accounts_agent.services.outbox import install_outbox_listener  # noqa: E402
install_outbox_listener()

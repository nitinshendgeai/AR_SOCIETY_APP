from fastapi import APIRouter
from app.api.routes import auth, society, wing, flat, user, notifications
from app.api.routes.role  import router as role_router
from app.api.routes.emergency_override import router as emergency_override_router
from app.api.routes.floor import router as floor_router
from app.api.routes.resident import router as resident_router
from app.api.routes.tenant import router as tenant_router
from app.api.routes.vehicle           import router as vehicle_router
from app.api.routes.workload          import router as workload_router
from app.api.routes.occupancy         import router as occupancy_router
from app.api.routes.payroll_readiness import router as payroll_router
from app.modules.visitor.routes.visitor     import router as visitor_router
from app.modules.complaint.routes.complaint import router as complaint_router
from app.modules.amenity.routes.amenity     import router as amenity_router
from app.modules.shops.routes.shop          import router as shops_router
from app.modules.shares.routes.shares       import router as shares_router
from app.modules.transfers.routes.transfers import router as transfers_router
from app.modules.agm.routes.agm import router as agm_router
from app.modules.payroll.routes.payroll import router as payroll_runs_router
from app.modules.structural_audit.routes.structural_audit import router as structural_audit_router
from app.modules.levy.routes.levy import router as levy_router
from app.modules.fd_register.routes.fd import router as fd_register_router
from app.modules.cheque_register.routes.cheque import router as cheque_register_router
from app.modules.developer_advance.routes.developer_advance import router as developer_advance_router
from app.modules.dues_recovery.routes.dues_recovery import router as dues_recovery_router
from app.modules.dashboard.routes.dashboard import router as dashboard_router
from app.modules.duplicates.routes.duplicates import router as duplicates_router
from app.modules.automation.routes.automation import router as automation_router
from app.modules.governance.routes.governance import router as governance_router
from app.modules.checklist.routes.checklist import router as manager_checklist_router
from app.modules.certificates.routes.certificates import router as certificates_router
from app.modules.shifting.routes.shifting import router as shifting_router
from app.modules.gate.routes.gate import router as gate_router
from app.modules.staff.routes.staff         import router as staff_router
from app.modules.staff.routes.handover      import router as handover_router
from app.modules.inventory.routes.inventory import router as inventory_router
from app.modules.parking.routes.parking     import router as parking_router
from app.modules.lights.routes.lights       import router as lights_router
from app.modules.staff.routes.checklist_forms import router as checklist_forms_router
from app.modules.staff.routes.daily_checklists import router as daily_checklists_router
from app.modules.gym.routes.gym             import router as gym_router
from app.modules.notice.routes.notice       import router as notice_router
from app.modules.billing.routes.billing     import router as billing_router
from app.modules.billing.routes.bill_email  import router as bill_email_router
from app.modules.vendor.routes.vendor               import router as vendor_router
from app.modules.accounts.routes.accounts           import router as accounts_router
from app.modules.accounts.routes.depreciation       import router as depreciation_router
from app.modules.onboarding.routes.onboarding       import router as onboarding_router
from app.modules.platform_admin.routes.platform_admin import router as platform_admin_router
from app.modules.assistant.routes.assistant         import router as assistant_router
from app.modules.accounts_agent.routes.accounts_agent import router as accounts_agent_router
from app.modules.accounts_agent.routes.legal import router as accounts_agent_legal_router
from app.modules.accounts_agent.routes.assist import router as accounts_agent_assist_router
from app.modules.accounts_agent.routes.contracts import router as accounts_agent_contracts_router
from app.modules.accounts_agent.routes.chat import router as accounts_agent_chat_router

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(society.router)
api_router.include_router(wing.router)
api_router.include_router(flat.router)
api_router.include_router(user.router)
api_router.include_router(role_router)
api_router.include_router(emergency_override_router)
api_router.include_router(floor_router)
api_router.include_router(resident_router)
api_router.include_router(tenant_router)
api_router.include_router(notifications.router)
api_router.include_router(vehicle_router)
api_router.include_router(workload_router)
api_router.include_router(occupancy_router)
api_router.include_router(payroll_router)
api_router.include_router(visitor_router)
api_router.include_router(complaint_router)
api_router.include_router(amenity_router)
api_router.include_router(shops_router)
api_router.include_router(shares_router)
api_router.include_router(transfers_router)
api_router.include_router(agm_router)
api_router.include_router(payroll_runs_router)
api_router.include_router(structural_audit_router)
api_router.include_router(levy_router)
api_router.include_router(fd_register_router)
api_router.include_router(cheque_register_router)
api_router.include_router(developer_advance_router)
api_router.include_router(dues_recovery_router)
api_router.include_router(dashboard_router)
api_router.include_router(duplicates_router)
api_router.include_router(automation_router)
api_router.include_router(governance_router)
api_router.include_router(manager_checklist_router)
api_router.include_router(certificates_router)
api_router.include_router(shifting_router)
api_router.include_router(gate_router)
api_router.include_router(staff_router)
api_router.include_router(handover_router)
api_router.include_router(inventory_router)
api_router.include_router(parking_router)
api_router.include_router(lights_router)
api_router.include_router(checklist_forms_router)
api_router.include_router(daily_checklists_router)
api_router.include_router(gym_router)
api_router.include_router(notice_router)
api_router.include_router(billing_router)
api_router.include_router(bill_email_router)
api_router.include_router(vendor_router)
api_router.include_router(accounts_router)
api_router.include_router(depreciation_router)
api_router.include_router(onboarding_router)
api_router.include_router(platform_admin_router)
api_router.include_router(assistant_router)
api_router.include_router(accounts_agent_router)
api_router.include_router(accounts_agent_legal_router)
api_router.include_router(accounts_agent_assist_router)
api_router.include_router(accounts_agent_contracts_router)
api_router.include_router(accounts_agent_chat_router)

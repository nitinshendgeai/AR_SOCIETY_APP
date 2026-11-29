# Parking Management — Workflow

## Hierarchy
```
Society → ParkingZone → ParkingFloor → ParkingSlot
```

> Full guide (registering, allotting, the gate check, who can do what): `GUIDES/PARKING_AND_GATE_GUIDE.md`.

## Slot Allocation
```
Create Slot (available) → Allocate to flat/vehicle → slot.status=occupied
                        → Release allocation → slot.status=available
```

## Visitor Parking
```
Security assigns VisitorParking → check_in_time set, temp_access_code generated
→ Visitor parks → slot.status=occupied
→ Checkout → check_out_time set, slot.status=available
```

## RFID/ANPR Readiness
Each ParkingSlot has: `rfid_reader_id`, `camera_id`, `barrier_id`
ParkingAccessLog records: `access_method` (manual/rfid/anpr/app), `rfid_tag`

## Violation Types
unauthorized · expired_permit · wrong_slot · double_parking · blocked_access · restricted_zone

## Gate check
`GET /parking/gate/validate/{society}/{plate}` → `status`: `allowed` · `no_parking` · `unregistered`.
Allowed = resident/tenant vehicle with parking in force today, active visitor parking, or a resident-approved visitor's
vehicle. Parking ends on move-out, deregistration or the allocation's end date.

## Access Log
Every entry/exit → ParkingAccessLog with method, time, authorization status

## Parking billing (one form)
Billed to the flats that own a four-wheeler slot in the chosen zone (the Tower). Maintenance Billing → Charge heads →
**Parking billing** sets everything in one form:

- **Parking zone** - the four-wheeler zone; owners are the flats the slots are allotted to (Parking → Slots → Allot).
- **Fixed car parking charge** per slot per month (the zone's rate) and the **bike charge** per flat per month.
- **Shared costs**, each on or off: *Tower parking AMC*, *Parking meter bill*, *Wallet salary*, *Tower parking fire AMC*.
  Pick how each is billed: **actual expenses of each cycle** (the approved expenses on the ledgers linked to it),
  a **fixed monthly total** shared over all slots in the zone (a salary), or a **fixed amount per slot**.

Saving writes ordinary charge heads, so every monthly cycle adds the parking lines to the maintenance bill - nothing
more to set up. A flat with two tower slots pays two shares of each shared cost; flats without a tower slot get none of
them. Check the result before generating bills: cycle preview → **Tower parking bill preview**.

**One bike per flat.** A flat may have only one motorcycle or scooter registered; registering, editing or importing a
second one is refused. Parking billing charges the bike rate once per flat.

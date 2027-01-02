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
them.

**A fixed shared cost is divided over every slot of the zone, allotted or not** (₹11,79,996 a year of Tower AMC over 71
slots, not over however many are allotted so far), so a flat's share never jumps because few slots are allotted. The
share of slots nobody holds yet is billed to no one: the preview warns "N of its M slots are allotted". Costs billed from
*actual expenses* are recovered in full, so they are shared over the slots held. **Do not also set a zone rate (the car
charge per slot) when the shared costs are on**: that rate usually already includes them, and the preview warns when
both are set. In the bill, a parking line says the rate it really used (slot's own charge, zone rate, or the head's). Check the result before generating bills: cycle preview → **Tower parking bill preview**.

**Primary vehicles.** A flat may register several two-wheelers and cars. One of each kind is **primary**: the one chosen
(by the office, or by the flat's own resident or tenant), else one with a parking slot, else the first registered. At the
gate a two-wheeler is let in only if it is the primary one, with or without a slot. Cars still need an allotted slot of
their own, so a second car is let in only when the flat has parking for it.

## Is a vehicle compulsory for parking? (no)
A slot is allotted to a **flat**; the vehicle is optional (`vehicle_id` may be empty, and Allocate Parking → *Vehicle
(optional)* → *No vehicle*). An owner who has no vehicle is still allotted the slot and **pays the four-wheeler parking
charge**: billing treats a slot with no vehicle on it as a car's (the zone rate, the head's rate, or the slot's own
charge), and the zone's shared costs (Tower AMC, meter, wallet…) per slot as for any slot. What is required is the
**flat** the slot is billed to: a resident / tenant allotment with neither a flat nor a vehicle is refused, and an
allotment made from a vehicle takes that vehicle's flat.

## One bike is charged per flat
**A let-out flat (occupancy: tenant occupied) pays no bike charge.** Its car parking slots are charged as usual.

Only the primary two-wheeler is let into the premises, and billing charges **one bike per flat**, however many bike
slots or registered bikes the flat has: the first allotted bike's slot (its own charge, else
the two-wheeler rate) is charged and the others are not. Cars, and slots with no vehicle, are charged per slot.

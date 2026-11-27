# FactoryFlow ERP — Demo Execution Guide (NIT Trichy Section 5 Benchmark)

> **Purpose:** Step-by-step evaluator walkthrough to verify the complete Order-to-Audit workflow from login through monthly reports.

---

## 1. Reset to Clean Benchmark Opening State

Before starting the demo walkthrough, reset transactions and seed Step 1 opening stock:

```powershell
cd e:\FactoryFlow\backend
python scripts/seed_benchmark.py --reset
```

This seeds:
- **Flour (`RM-FLOUR`)**: 100 kg @ ₹42/kg (FIFO layer 1)
- **Cooking Oil (`RM-OIL`)**: 30 L @ ₹140/L
- **Spice Mix (`RM-SPICE`)**: 5 kg @ ₹200/kg
- **200g Pouches (`PKG-POUCH-200`)**: 500 pcs @ ₹2.50/pc
- **Master Cartons (`PKG-CARTON`)**: 30 pcs @ ₹15.00/pc
- **Murukku 200g (`FG-MURUKKU-200`)**: 50 pkts @ ₹30.00/pkt
- **Customers**: Retailer A (Tamil Nadu — `TN`, intra-state), Distributor B (Karnataka — `KA`, inter-state)
- **Supplier**: TN Agro Mills (`TN`)

---

## 2. Start Backend & Frontend

```powershell
# Terminal 1 (Backend API on port 8000)
cd e:\FactoryFlow\backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 2 (Frontend Vite dev server on port 5173)
cd e:\FactoryFlow\frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

Open **http://127.0.0.1:5173**.

---

## 3. End-to-End Walkthrough Steps

### Step A — Authentication & RBAC
1. Sign in via **Firebase Email/Password** (with an `@` email) OR (in local evaluation mode with `VITE_ENABLE_DEMO=true`) sign in with operator credentials (`production` / `FactoryFlow@123`).
2. Verify signing out clears the session and returns to the Login screen.

### Step B — Raw Material Purchase & Production Batch (`PRODUCTION` Role)
1. Switch/log in as **Production** (`production@factoryflow.in` / `FactoryFlow@123`).
2. **Inward Purchase**:
   - Supplier: `TN Agro Mills (TN)`
   - Item: `Flour (RM-FLOUR) - kg`
   - Qty: `60`, Rate: `45.00` → Click **Record Purchase Inward**.
   - Flour stock becomes `160 kg` (`100 kg @ ₹42` + `60 kg @ ₹45` FIFO layers).
3. **Production Run** (`Murukku 200g`):
   - Planned Packets: `200`, Good Output: `188`, Damaged Pouches: `6`, Cartons: `9`
   - Actual Consumption: Flour `40 kg`, Oil `10.5 L`, Spice `1.2 kg`
   - Labour: `₹1,200.00`, Overhead: `₹600.00`
   - Click **Complete Production Batch**.
   - **Expected Results**:
     - Batch code `BAT-FG-MURUKKU-...` generated.
     - Yield variance `-6%` (`Variance Flagged`), Oil variance `+5%` (`Variance Flagged`), Pouches `+3.19%` (`Variance Flagged`).
     - FIFO cost/good packet: **`₹30.90`** (`FG` stock rises from `50` to `238 pkts`).

### Step C — Sales Order Capture, Offline Queue & Tamil UI (`SALESMAN` Role)
1. Switch/log in as **Salesman**.
2. Toggle **தமிழ்** in the sidebar and verify labels switch to Tamil; switch back to **English**.
3. Toggle **Mobile** preview (`375px` frame) and **Simulate Offline**.
4. Select **Retailer A (TN)** → Add `150` pkts of `Murukku 200g` @ `₹50.00`.
   - Live GST Preview: Taxable `₹7,500.00`, CGST 2.5% `₹187.50`, SGST 2.5% `₹187.50`, **Grand Total `₹7,875.00`**.
5. Submit order offline → Verify it enters the **Offline Outbox** queue with UUID idempotency.
6. Toggle **Sync now** (back online) → Verify outbox auto-syncs `POST /api/orders`.
7. Book a second order for **Distributor B (KA)**: `120` pkts of `Murukku 200g`.

### Step D — Order Approval, Invoice PDF, FEFO Dispatch & Payment (`ADMIN` Role)
1. Switch/log in as **Admin**.
2. On **Retailer A's order (`150 pkts`)**: Click **Approve & Invoice**.
   - Invoice `INV-2026-27-0001` generated (`₹7,875.00`).
3. Download Invoice PDF → Verify PDF opens (`200 OK`).
4. Click **Dispatch (FEFO)** → Enter vehicle (`TN-45-A-1234`) & driver (`Ravi Kumar`) → Dispatch deducts `150 pkts` leaving **`88 pkts`** `Murukku 200g`.
5. Look up the production batch code in **Batch Traceability** → Verify upstream consumed RM batches and downstream customer (`Retailer A`).
6. Check **Distributor B's order (`120 pkts`)**: Verify **`Shortage`** flag (`32 pkts` deficit against `88 pkts` available) and inter-state **`IGST 5% = ₹300.00`**.
7. Record payment **`₹4,000.00`** against `INV-2026-27-0001` → Verify balance due becomes **`₹3,875.00`**.

### Step E — 18 Statutory Reports & Exports (`AUDITOR` Role)
1. Switch/log in as **Auditor**.
2. Verify all **18 report tabs** load cleanly (`200 OK`) and **CSV / XLSX / PDF** downloads work.
3. Verify closing stocks in Stock Summary:
   - Flour: `120 kg`, Oil: `19.5 L`, Spice: `3.8 kg`, 200g Pouches: `306 pcs`, Master Cartons: `21 pcs`, Murukku 200g: `88 pkts`.

### Step F — Executive Dashboard (`OWNER` Role)
1. Switch/log in as **Owner**.
2. Verify KPI cards, live SKU balances, FIFO inventory valuations, and batch profitability (`₹30.90/pkt`, `38.20%` gross margin).

---

## 4. Automated CLI Benchmark Verification

To execute the entire Section 5 benchmark programmatically against the service layer in ~1 second:

```powershell
cd e:\FactoryFlow\backend
python scripts/seed_benchmark.py --verify
```

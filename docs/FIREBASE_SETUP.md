c# Firebase Authentication Setup Guide

> Complete guide to activating real Firebase Authentication for FactoryFlow ERP.

## Firebase Project

**Project ID:** `factoryflowerp-8ef45`  
**Console URL:** https://console.firebase.google.com/project/factoryflowerp-8ef45

---

## Step 1 — Enable Email/Password Authentication

1. Go to [Firebase Console](https://console.firebase.google.com/project/factoryflowerp-8ef45/authentication/providers)
2. Click **Authentication** in the left nav → **Sign-in method** tab
3. Click **Email/Password** → Toggle **Enable** → **Save**

> Without this step, all sign-in attempts will return `auth/operation-not-allowed`.

---

## Step 2 — Add Authorized Domains

1. Authentication → **Settings** tab → **Authorized domains**
2. Add your Vercel deployment domain: `your-app.vercel.app`
3. `localhost` is already in the list (for local development)

---

## Step 3 — Get Service Account Key (Backend)

For production backend (Render), the service account key enables faster token verification:

1. Firebase Console → ⚙️ **Project Settings** → **Service accounts** tab
2. Click **Generate new private key** → Download JSON
3. Copy the entire JSON contents
4. In Render dashboard: add environment variable:
   ```
   FIREBASE_SERVICE_ACCOUNT_JSON=<paste entire JSON here>
   ```

> Without this, the backend falls back to public-key-only verification via `google.oauth2.id_token`. This works but may be slightly slower.

---

## Step 4 — Get Web App Credentials (Frontend)

Your credentials are **already set** in `frontend/.env`:

```
VITE_FIREBASE_API_KEY=AIzaSyDjTPxr9o9M5O66b8CwuhssC_psIWyG8Xo
VITE_FIREBASE_AUTH_DOMAIN=factoryflowerp-8ef45.firebaseapp.com
VITE_FIREBASE_PROJECT_ID=factoryflowerp-8ef45
VITE_FIREBASE_STORAGE_BUCKET=factoryflowerp-8ef45.firebasestorage.app
VITE_FIREBASE_MESSAGING_SENDER_ID=616533763238
VITE_FIREBASE_APP_ID=1:616533763238:web:a14609fbefa70020270067
```

For Vercel: add these same values in **Project Settings → Environment Variables**.

---

## Step 5 — Create First Admin User

After enabling Email/Password:

1. Sign in to `http://localhost:5173` using the evaluator **Admin** button (local mode)
2. Go to Admin workspace → **Master Data, Stock & Users** → User Accounts
3. Click **Add User** → create `admin@factoryflow.in` with password
4. Set role to `ADMIN`

Alternatively, sign up with a Firebase email from the login screen → new user gets `SALESMAN` role → admin upgrades it.

---

## Step 6 — Disable Evaluator Buttons in Production

In Vercel environment variables:
```
VITE_ENABLE_DEMO=false
```

This hides the 1-click evaluator buttons and forces real Firebase or username/password login.

---

## Authentication Flow (Technical)

```
User enters email (contains "@") + password
  → frontend calls signInWithEmailAndPassword(auth, email, pass)
  → Firebase returns RS256 ID token (1-hour expiry)
  → frontend sends GET /api/auth/me with Authorization: Bearer <token>
  → backend: jwt.get_unverified_header → alg = RS256
  → backend calls verify_firebase_id_token(token)
  → google.oauth2.id_token.verify_firebase_token(token, request, audience=FIREBASE_PROJECT_ID)
  → claims returned: uid, email, name
  → backend looks up User by firebase_uid → creates if new (role: SALESMAN)
  → returns UserRecord with role, full_name, email
  → frontend stores token in localStorage("ff_token")
  → AuthContext sets erpUser, role
  → App renders correct workspace
```

---

## Troubleshooting

| Error | Cause | Fix |
|---|---|---|
| `auth/operation-not-allowed` | Email/Password not enabled | Step 1 above |
| `auth/invalid-credential` | Wrong email or password | Verify credentials |
| `auth/unauthorized-domain` | Domain not authorized | Step 2 above |
| Backend 401 on valid token | Service account mismatch | Check `FIREBASE_PROJECT_ID` |
| "Firebase Active" but login fails | Wrong API key | Re-check `VITE_FIREBASE_API_KEY` |

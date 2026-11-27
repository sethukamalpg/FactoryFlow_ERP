// frontend/src/lib/firebase.ts
import { initializeApp, getApps, getApp, type FirebaseApp } from "firebase/app";
import {
  getAuth,
  GoogleAuthProvider,
  getRedirectResult,
  signInWithEmailAndPassword,
  signInWithPopup,
  signInWithRedirect,
  createUserWithEmailAndPassword,
  signOut as firebaseSignOut,
  sendPasswordResetEmail,
  onAuthStateChanged,
  type Auth,
  type User as FirebaseUser,
} from "firebase/auth";

const firebaseConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY || "",
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN || "",
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID || "",
  storageBucket: import.meta.env.VITE_FIREBASE_STORAGE_BUCKET || "",
  messagingSenderId: import.meta.env.VITE_FIREBASE_MESSAGING_SENDER_ID || "",
  appId: import.meta.env.VITE_FIREBASE_APP_ID || "",
};

// Check if Firebase credentials are provided
export const isFirebaseConfigured = Boolean(
  firebaseConfig.apiKey &&
  firebaseConfig.authDomain &&
  firebaseConfig.projectId &&
  firebaseConfig.appId &&
  firebaseConfig.apiKey !== "your_api_key_here"
);

// Prevent duplicate Firebase app instances
export const firebaseApp: FirebaseApp =
  getApps().length > 0 ? getApp() : initializeApp(firebaseConfig);

export const auth: Auth = getAuth(firebaseApp);

/**
 * Sign in with email and password using Firebase Authentication.
 */
export async function signIn(email: string, pass: string): Promise<{ user: FirebaseUser; token: string }> {
  const credential = await signInWithEmailAndPassword(auth, email.trim(), pass);
  const token = await credential.user.getIdToken();
  return { user: credential.user, token };
}

/**
 * Sign in with Google popup (falls back to redirect if popup is blocked).
 */
export async function signInWithGoogle(): Promise<{ user: FirebaseUser; token: string } | null> {
  const provider = new GoogleAuthProvider();
  provider.setCustomParameters({ prompt: "select_account" });
  try {
    const credential = await signInWithPopup(auth, provider);
    const token = await credential.user.getIdToken();
    return { user: credential.user, token };
  } catch (err: unknown) {
    const code = (err as { code?: string })?.code || "";
    if (code === "auth/popup-blocked") {
      await signInWithRedirect(auth, provider);
      return null;
    }
    throw err;
  }
}

export async function consumeGoogleRedirect(): Promise<{ user: FirebaseUser; token: string } | null> {
  const credential = await getRedirectResult(auth);
  if (!credential?.user) return null;
  const token = await credential.user.getIdToken();
  return { user: credential.user, token };
}

/**
 * Register a new user with email and password using Firebase Authentication.
 */
export async function signUp(email: string, pass: string): Promise<{ user: FirebaseUser; token: string }> {
  const credential = await createUserWithEmailAndPassword(auth, email.trim(), pass);
  const token = await credential.user.getIdToken();
  return { user: credential.user, token };
}

/**
 * Send password reset email.
 */
export async function resetPassword(email: string): Promise<void> {
  await sendPasswordResetEmail(auth, email.trim());
}

/**
 * Sign out of Firebase.
 */
export async function signOut(): Promise<void> {
  await firebaseSignOut(auth);
}

/**
 * Retrieve the current active Firebase ID token (refreshed if needed).
 */
export async function getIdToken(forceRefresh = false): Promise<string | null> {
  const user = auth.currentUser;
  if (!user) return null;
  return user.getIdToken(forceRefresh);
}

/**
 * Subscribe to Firebase auth state changes.
 */
export function onAuthChange(callback: (user: FirebaseUser | null) => void) {
  return onAuthStateChanged(auth, callback);
}

export type { FirebaseUser };

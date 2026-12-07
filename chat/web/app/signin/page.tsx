"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";

function SignInInner() {
  const params = useSearchParams();
  const err = params.get("error");
  return (
    <div className="signin-wrap">
      <div className="signin-card">
        <h1>Portfolio Advisor</h1>
        <p className="muted">Private personal investment workspace. Access is restricted to authorized account owners.</p>
        {err === "not_authorized" && (
          <div className="alert-banner alert-danger">
            Access denied — this Google account is not in the authorized owner allowlist.
          </div>
        )}
        {err && err !== "not_authorized" && (
          <div className="alert-banner alert-warn">Sign-in could not be completed ({err}). Please try again.</div>
        )}
        <a href="/api/auth/login" className="btn btn-primary btn-full">
          Sign in with Google
        </a>
      </div>
    </div>
  );
}

export default function SignInPage() {
  return (
    <Suspense fallback={<div className="signin-wrap">Loading…</div>}>
      <SignInInner />
    </Suspense>
  );
}

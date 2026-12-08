const ERRORS: Record<string, string> = {
  not_authorized: "Access denied: this Google account is not in the authorized owner allowlist.",
};

export default async function SignInPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  const { error } = await searchParams;
  return (
    <div className="signin-wrap">
      <div className="signin-card">
        <h1>Portfolio Advisor</h1>
        <p className="muted">Private investment workspace. Access is restricted to the account owner.</p>
        {error && (
          <div className={`alert-banner ${ERRORS[error] ? "alert-danger" : "alert-warn"}`}>
            {ERRORS[error] ?? `Sign-in could not be completed (${error}). Please try again.`}
          </div>
        )}
        <a href="/api/auth/login" className="btn btn-primary btn-full">
          Sign in with Google
        </a>
      </div>
    </div>
  );
}

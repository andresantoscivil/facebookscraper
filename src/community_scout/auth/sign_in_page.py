"""HTML shown when the API needs a verified Grok Build viewer."""

from __future__ import annotations

_SIGN_IN_HTML = """<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Facebook Community Scout</title>
    <style>
      body { font-family: system-ui, sans-serif; background: #0f1419; color: #e2e8f0;
             display: flex; min-height: 100vh; align-items: center; justify-content: center;
             margin: 0; padding: 1.5rem; }
      main { max-width: 28rem; text-align: center; }
      h1 { font-size: 1.5rem; margin-bottom: 0.75rem; }
      p { color: #94a3b8; line-height: 1.5; }
      a.btn { display: inline-block; margin-top: 1.25rem; padding: 0.65rem 1.25rem;
              background: #2563eb; color: #fff !important; text-decoration: none;
              border-radius: 8px; font-weight: 600; }
      a.btn:hover { background: #1d4ed8; }
      .muted { font-size: 0.875rem; margin-top: 1rem; }
      .muted a { color: #60a5fa; }
    </style>
  </head>
  <body>
    <main>
      <h1>Facebook Community Scout</h1>
      <p>Open this private app from Grok Build while signed in with the account that owns it.</p>
      <a class="btn" href="/__cursor/sign-in?return_to=%2F">Sign in and open app</a>
      <p class="muted">Or use <a href="https://cursor.com/t/24891405/dashboard/apps"
         >Apps in Grok Build</a> and open <strong>facebook-community-scout</strong>.</p>
    </main>
  </body>
</html>
"""


def sign_in_html() -> str:
    return _SIGN_IN_HTML

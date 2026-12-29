# Google sign-in

1. Open the [Google Cloud console](https://console.cloud.google.com/auth/clients), choose or create a project, and complete the consent screen (app name, support email, audience **External**).
2. Create a client of type **Web application**.
3. Under **Authorized redirect URIs**, add your public address followed by `/api/auth/google/callback`, for example `http://localhost:8000/api/auth/google/callback`.
4. Put the values in `.env` and restart:

```bash
NEXUS_PUBLIC_URL=http://localhost:8000
NEXUS_GOOGLE_CLIENT_ID=...
NEXUS_GOOGLE_CLIENT_SECRET=...
```

The button appears once all three are set. While the consent screen is in **Testing**, only the test users you list there can sign in; publish it to let anyone in.

## Accounts

A first Google sign-in creates an operator account. If a password account already uses that email, NEXUS does not join them by itself, because it never verified who registered the address. Sign in with the password and choose **Connect Google** in Settings.

The shared demo account cannot be connected.

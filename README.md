# Mobile Web Bot

A simple mobile-friendly web control panel plus a safe Telegram bot.

## Features

- Password-protected dashboard
- User list
- Add or remove points
- Ban or unban users
- Create gift cards
- Save channel details
- Maintenance setting
- Telegram commands: `/start`, `/stats`, `/bonus`, `/redeem CODE`

The third-party account-registration/referral automation is not included.

## Simplest deployment from Android

1. Extract this ZIP.
2. Create a new GitHub repository.
3. Upload `app.py`, `requirements.txt`, and `render.yaml`.
4. On Render, choose **New → Blueprint** and select the repository.
5. Add:
   - `BOT_TOKEN`
   - `WEB_ADMIN_PASSWORD`
6. Deploy.
7. Open the generated `onrender.com` address.

## Important free-hosting limitation

A free Render web service uses an ephemeral filesystem. A local SQLite database
can be reset when the service restarts, redeploys, or spins down. Use this version
for testing. For permanent data, use a paid persistent disk or change the app to
PostgreSQL.

## Local start

```bash
pip install -r requirements.txt
export BOT_TOKEN="your-token"
export WEB_ADMIN_PASSWORD="your-password"
uvicorn app:app --host 0.0.0.0 --port 8000
```

# StudyBullet → Udemy automation (GitHub Actions)

Every 5 hours this workflow:

1. Opens https://studybullet.com/ and collects every course on the front page.
2. For each course: opens it, scrolls down, clicks the red **Enroll for Free** button.
   If there is no Udemy redirect, it waits for the green **Enroll for Free** button and clicks that.
3. Captures the final Udemy URL.
4. Sends `N. Course name` + URL to your Telegram chat, one message per course.
5. Saves the results as a JSON artifact (kept for 30 days) under the run's **Artifacts** section.

## Setup (one time)

### 1. Create the repository
Create a new **private** GitHub repository (for example `studybullet-udemy-action`), then upload the contents of this folder to it:
- Upload all files including the `.github` folder, **or**
- run these commands in this folder:
  ```bash
  git init
  git add .
  git commit -m "StudyBullet workflow"
  git branch -M main
  git remote add origin https://github.com/<your-user>/studybullet-udemy-action.git
  git push -u origin main
  ```

### 2. Add the secrets
Go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Name | Value |
|---|---|
| `TG_TOKEN` | your Telegram bot token |
| `TG_CHAT_ID` | `6417593165` (the chat the bot sends to; this account has already pressed Start on the bot) |

Secrets are encrypted and are never written into the code or the logs.

### 3. Enable Actions
Open the **Actions** tab. If GitHub asks, click **I understand… enable workflows**.

## Running it

- **Automatic:** runs at 00:00, 05:00, 10:00, 15:00, 20:00 UTC (06:00, 11:00, 16:00, 21:00, 02:00 Dhaka time).
- **Manual:** Actions → *StudyBullet to Udemy (every 5 hours)* → **Run workflow**.

> GitHub's cron can't express an exact 5-hour interval across midnight, so it runs at 5-hour marks of the UTC clock. That gives five runs a day. The gap from 20:00 to 00:00 UTC is 4 hours.

Scheduled runs can be delayed by a few minutes during busy periods. GitHub also disables scheduled workflows in a public repository after 60 days of no repository activity. A private repo is not affected in the same way, but pushing any commit resets the timer.

## Local test (optional)

```bash
pip install -r requirements.txt
python -m playwright install chromium
DRY_RUN=1 MAX_COURSES=2 python run_workflow.py   # no Telegram messages, first 2 courses only
```

Set `TG_TOKEN` and `TG_CHAT_ID` and drop `DRY_RUN` to send real messages.
